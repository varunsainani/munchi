"""The listening ear, against a pretend service that speaks the same language."""

import asyncio
import json

import numpy as np
import pytest
import websockets

from munchi.config import Settings
from munchi.live import Gate, LiveEar


def tone(level, pieces=1):
    wave = (np.sin(np.arange(1600) * 0.3) * level * 1.414 * 32767).astype("<i2").tobytes()
    return [wave] * pieces


class Service:
    """Answers the setup, notes what it gets and says what the test wants."""

    def __init__(self):
        self.got, self.sockets, self.refuse = [], [], False

    async def __call__(self, socket):
        self.sockets.append(socket)
        if self.refuse:
            return await socket.close(1011, "quota")
        async for message in socket:
            data = json.loads(message)
            self.got.append(data)
            if "setup" in data:
                await self.say({"setupComplete": {}})

    async def say(self, message):
        await self.sockets[-1].send(json.dumps(message))

    def of(self, kind):
        return [m[kind] for m in self.got if kind in m]


@pytest.fixture
async def live():
    service, acted, heard, lost = Service(), [], [], []

    async def act(words, calls):
        acted.append((words, [(name, args) for _, name, args in calls]))

    async with websockets.serve(service, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        ear = LiveEar(Settings({"GEMINI_API_KEY": "secret-key"}, []), ["Zohaib"], act, heard.append, lost.append, address=f"ws://127.0.0.1:{port}")
        ear.service, ear.acted, ear.words_heard, ear.reasons = service, acted, heard, lost
        ear.start()
        yield ear
        await ear.stop()


async def until(check, seconds=3):
    async with asyncio.timeout(seconds):
        while not check():
            await asyncio.sleep(0.01)


def call(name, number="1", **args):
    return {"toolCall": {"functionCalls": [{"id": number, "name": name, "args": args}]}}


async def test_one_sentence_becomes_one_request(live):
    await until(lambda: live.ready)
    await live.service.say(call("window", move="left"))
    await live.service.say(call("search", "2", query="lofi"))
    await live.service.say({"serverContent": {"inputTranscription": {"text": "Move it left and "}}})
    await live.service.say({"serverContent": {"inputTranscription": {"text": "search lofi"}, "turnComplete": True}})
    await until(lambda: live.acted)
    await asyncio.sleep(0.4)
    assert live.acted == [("Move it left and search lofi", [("window", {"move": "left"}), ("search", {"query": "lofi"})])]


async def test_goes_on_listening_for_the_next_sentence(live):
    await until(lambda: live.ready)
    for n, words in enumerate(("Open YouTube", "Pause it")):
        await live.service.say({"serverContent": {"inputTranscription": {"text": words}}})
        await live.service.say(call("media", str(n), what="pause"))
        await until(lambda: len(live.acted) == n + 1)
    assert [words for words, _ in live.acted] == ["Open YouTube", "Pause it"] and live.running


async def test_leaves_chatting_alone(live):
    await until(lambda: live.ready)
    await live.service.say({"serverContent": {"inputTranscription": {"text": "yaar the exam was hard"}}})
    await live.service.say({"serverContent": {"turnComplete": True}})
    await until(lambda: live.words_heard[-1:] == [""])
    assert not live.acted


async def test_sound_spoken_before_it_was_ready_is_not_lost(live):
    for piece in tone(0.05, 10):
        live.feed(piece)
    await until(lambda: live.service.of("realtimeInput"))
    await asyncio.sleep(0.1)
    import base64
    assert sum(len(base64.b64decode(m["audio"]["data"])) for m in live.service.of("realtimeInput")) == 32000


async def test_results_go_back_without_starting_a_speech(live):
    await until(lambda: live.ready)
    await live.reply("7", "search", {"result": "found"})
    await until(lambda: live.service.of("toolResponse"))
    answer = live.service.of("toolResponse")[0]["functionResponses"][0]
    assert answer == {"id": "7", "name": "search", "response": {"result": "found"}, "scheduling": "SILENT"}


async def test_moves_to_a_new_connection_and_keeps_the_conversation(live):
    await until(lambda: live.ready)
    await live.service.say({"sessionResumptionUpdate": {"newHandle": "h1", "resumable": True}})
    await live.service.say({"goAway": {"timeLeft": "5s"}})
    await until(lambda: len(live.service.of("setup")) == 2 and live.ready)
    assert live.service.of("setup")[1]["sessionResumption"] == {"handle": "h1"} and not live.reasons


async def test_says_when_it_is_not_available_and_never_shows_the_key():
    service, lost = Service(), []
    service.refuse = True
    async with websockets.serve(service, "127.0.0.1", 0) as server:
        ear = LiveEar(Settings({"GEMINI_API_KEY": "secret-key"}, []), [], None, print, lost.append, address=f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}")
        ear.start()
        await until(lambda: lost)
    assert "secret-key" not in lost[0] and not ear.wanted


@pytest.mark.parametrize("extra,wanted", [({}, True), ({"HEAR_ONLINE": "no"}, False), ({"LIVE": "no"}, False), ({"GEMINI_API_KEY": ""}, False)])
def test_only_when_allowed(extra, wanted):
    assert LiveEar(Settings({"GEMINI_API_KEY": "k", **extra}, []), [], None, print, print).wanted is wanted


def loud(pieces):
    return [bool(np.frombuffer(p, "<i2").any()) for p in pieces]


def test_the_gate_lets_a_near_voice_through_with_its_beginning():
    gate = Gate()
    quiet = [out for p in tone(0.0005, 20) for out in gate.take(p)]
    first = gate.take(tone(0.03)[0])
    assert not any(loud(quiet)) and len(first) == 4 and gate.open


def test_the_gate_closes_after_the_voice():
    gate = Gate()
    for p in [*tone(0.0005, 20), *tone(0.03, 10)]:
        gate.take(p)
    after = [gate.take(p) for p in tone(0.0005, 12)]
    assert not gate.open and not loud(after[-1])[0]


def test_a_song_in_the_room_becomes_the_background_and_a_voice_stands_out():
    gate = Gate()
    song = [gate.take(p) for p in tone(0.012, 60)]
    assert not any(loud(song[-1])), "after a few seconds the song no longer counts as speech"
    assert loud(gate.take(tone(0.04)[0]))[-1]


async def test_the_beginning_and_end_of_a_sentence_are_told(live):
    await until(lambda: live.ready)
    live.begin()
    for piece in tone(0.03, 4):
        live.feed(piece)
    live.end()
    await until(lambda: any("activityEnd" in m for m in live.service.of("realtimeInput")))
    kinds = [next(iter(m)) for m in live.service.of("realtimeInput")]
    assert kinds[0] == "activityStart" and kinds[-1] == "activityEnd" and set(kinds[1:-1]) == {"audio"}


async def test_a_quick_second_sentence_waits_for_the_first_answer(live):
    """The service drops a sentence that begins before it has answered the last one."""
    await until(lambda: live.ready)
    for _ in range(2):
        live.begin()
        live.feed(tone(0.03)[0])
        live.end()
    kinds = lambda: [next(iter(m)) for m in live.service.of("realtimeInput")]  # noqa: E731
    await until(lambda: "activityEnd" in kinds())
    await asyncio.sleep(0.15)
    assert kinds().count("activityStart") == 1
    await live.service.say({"serverContent": {"inputTranscription": {"text": "Open YouTube"}, "turnComplete": True}})
    await until(lambda: kinds().count("activityEnd") == 2)


async def test_no_answer_does_not_block_forever(live, monkeypatch):
    from munchi import live as module

    monkeypatch.setattr(module, "ANSWER_SECONDS", 0.2)
    await until(lambda: live.ready)
    for _ in range(2):
        live.begin()
        live.end()
    await until(lambda: [next(iter(m)) for m in live.service.of("realtimeInput")].count("activityEnd") == 2)


async def test_the_service_is_told_the_names_said_here(live):
    await until(lambda: live.ready)
    assert live.service.of("setup")[0]["inputAudioTranscription"] == {"customVocabulary": ["Zohaib"]}
