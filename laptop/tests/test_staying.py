"""Listening until the user ends it: several requests, questions and results in one go."""

import asyncio
from types import SimpleNamespace

import numpy as np
import pytest
from test_live import tone, until
from test_runner import last, munchi  # noqa: F401

from munchi.app import Munchi
from munchi.hear import Heard


class Live:
    wanted = True

    def __init__(self):
        self.running, self.replies, self.sound = False, [], []

    def start(self):
        self.running = True

    async def stop(self):
        self.running = False

    def begin(self):
        self.sound.append("begin")

    def end(self):
        self.sound.append("end")

    def feed(self, pcm):
        self.sound.append(pcm)

    async def reply(self, number, name, result):
        self.replies.append((number, name, result))


class Ear:
    """Hears whatever the test puts in `says`."""

    can_read = True

    def __init__(self):
        self.says, self.reads, self.pieces = [], [], 0

    def start(self, live_words=True):
        self.pieces = 0

    async def so_far(self):
        return self.reads.pop(0) if self.reads else "open the calculator"

    def cancel(self):
        self.pieces = 0

    def feed(self, pcm):
        self.pieces += 1

    async def finish(self):
        await asyncio.sleep(0.01)
        return Heard(self.says.pop(0) if self.says else "", np.zeros(1))


@pytest.fixture
def app(munchi):  # noqa: F811
    made = Munchi.__new__(Munchi)
    made.settings, made.runner, made.ear, made.live = munchi.settings, munchi, Ear(), Live()
    made.listening = made.staying = False
    made._turns, made._speech, made._stopped_at = None, 0, -60.0
    made._jobs, made._sound, made._loud = set(), asyncio.Lock(), None
    made.link, made.show = SimpleNamespace(connected=True, via="USB"), lambda event: None
    made.emit = munchi.emit
    made.events = munchi.events
    made._hush = made._unhush = lambda: asyncio.sleep(0)
    return made


async def test_several_requests_without_a_new_tap(app):
    await app.on_message({"t": "listen", "mode": "stay"})
    for n, sum_ in enumerate(("2 + 2", "3 * 3", "10 - 1")):
        await app.on_request(f"what is {sum_}", [(str(n), "calculate", {"expression": sum_})])
    await until(lambda: len(app.live.replies) == 3)
    results = [e["text"] for e in app.events if e["t"] == "result"]
    assert results == ["2 + 2 = 4", "3 × 3 = 9", "10 - 1 = 9"] and app.staying and app.live.running
    assert app.live.replies[0] == ("0", "calculate", {"result": "2 + 2 = 4", "windows": ""})


async def test_a_question_is_answered_by_the_next_words(app):
    await app.on_message({"t": "listen", "mode": "stay"})
    app.runner.settings.contacts  # two people share a first name in the test contacts
    await app.on_request("note something for Zohaib", [("1", "send_whatsapp", {"to": "Zohaib", "message": "hi"})])
    await until(lambda: app.runner.asking)
    await until(lambda: app.live.replies)
    assert app.live.replies[0][2]["options"] == ["Zohaib Khan", "Zohaib Ahmed"]
    job = next(iter(app.runner.jobs.values()))
    await app.on_request("the second one", [("2", "choose", {"option": "Zohaib Ahmed"})])
    await until(lambda: not app.runner.asking)
    job.task.cancel()


async def test_the_same_action_twice_in_one_sentence_runs_once(app):
    await app.on_message({"t": "listen", "mode": "stay"})
    await app.on_request("note milk", [("1", "note", {"words": "milk"}), ("2", "note", {"words": "milk"})])
    await until(lambda: last(app, "result"))
    assert len(app.runner.store.notes()) == 1


async def test_a_wrong_call_is_told_to_the_service_and_does_nothing(app):
    await app.on_message({"t": "listen", "mode": "stay"})
    await app.on_request("fly to the moon", [("1", "fly", {"to": "moon"})])
    assert "error" in app.live.replies[0][2] and not app.runner.jobs


async def test_it_still_never_deletes(app):
    await app.on_message({"t": "listen", "mode": "stay"})
    await app.on_request("delete all my photos", [("1", "operate", {"goal": "delete all photos"})])
    await until(lambda: last(app, "result"))
    assert not last(app, "result")["ok"] and "I don't delete" in last(app, "result")["text"]


async def speak(app, *pieces):
    for piece in pieces:
        await app.on_audio(piece)
        await asyncio.sleep(0)


def sentences(app):
    """How many pieces of sound each sentence had."""
    text = "".join("[" if p == "begin" else "]" if p == "end" else "." for p in app.live.sound)
    return [len(part.strip("[")) for part in text.split("]")[:-1]]


async def test_only_the_near_voice_is_sent_on(app):
    await app.on_message({"t": "listen", "mode": "stay"})
    await speak(app, *tone(0.0005, 15))
    assert not app.live.sound
    await speak(app, *tone(0.03, 5), *tone(0.0005, 20))
    assert app.live.sound[0] == "begin" and app.live.sound[-1] == "end" and sentences(app) == [3 + 5 + 15]


QUIET, VOICE = tone(0.0005, 1), tone(0.03, 1)


async def test_a_pause_to_think_does_not_cut_the_sentence(app):
    await app.on_message({"t": "listen", "mode": "stay"})
    app.ear.reads = ["close the", "close the Wikipedia tab"]
    await speak(app, *QUIET * 12, *VOICE * 6, *QUIET * 25, *VOICE * 8, *QUIET * 16)
    assert len(sentences(app)) == 1, "2.5 seconds of silence inside, and still one sentence"


async def test_a_second_part_after_a_complete_one_belongs_to_it(app):
    await app.on_message({"t": "listen", "mode": "stay"})
    app.ear.reads = ["open Chrome", "open Chrome and open two tabs"]
    await speak(app, *QUIET * 12, *VOICE * 6, *QUIET * 13, *VOICE * 8)
    assert not sentences(app), "nothing is done while the user goes on"
    await speak(app, *QUIET * 16)
    assert len(sentences(app)) == 1


@pytest.mark.parametrize("words,quiet", [("open the calculator", 15), ("stop", 6), ("pause the music", 6), ("close the", 30)])
async def test_how_long_it_listens_before_it_acts(app, words, quiet):
    await app.on_message({"t": "listen", "mode": "stay"})
    app.ear.reads = [words]
    await speak(app, *QUIET * 12, *VOICE * 6, *QUIET * (quiet - 1))
    assert not sentences(app)
    await speak(app, *QUIET)
    assert len(sentences(app)) == 1


async def test_the_patience_can_be_chosen(app):
    app.settings.values["LISTEN_PATIENCE"] = "2.5"
    await app.on_message({"t": "listen", "mode": "stay"})
    await speak(app, *QUIET * 12, *VOICE * 6, *QUIET * 24)
    assert not sentences(app)
    await speak(app, *QUIET)
    assert len(sentences(app)) == 1


async def test_the_backup_hears_one_sentence_after_the_other(app):
    app.live.wanted = False
    app.ear.says = ["what is 6 times 7", "what is 9 plus 9"]
    await app.on_message({"t": "listen", "mode": "stay"})
    for _ in range(2):
        await speak(app, *tone(0.0005, 12), *tone(0.03, 6), *tone(0.0005, 16))
        await asyncio.sleep(0.05)
    await until(lambda: len([e for e in app.events if e["t"] == "result"]) == 2)
    assert [e["text"] for e in app.events if e["t"] == "result"] == ["6 × 7 = 42", "9 + 9 = 18"] and app.staying


async def test_only_the_user_ends_it(app):
    await app.on_message({"t": "listen", "mode": "stay"})
    await app.on_message({"t": "stop"})
    assert app.staying, "stop is for the task, not for the listening"
    await app.on_message({"t": "rest"})
    await until(lambda: not app.live.running)
    assert not app.staying and not app.listening


@pytest.mark.parametrize("words,calls", [("Stop listening.", []), ("that's all for now", []), ("okay Munchi you can take a break", [("1", "rest", {})])])
async def test_words_can_end_it_too(app, words, calls):
    await app.on_message({"t": "listen", "mode": "stay"})
    await app.on_request(words, calls)
    assert not app.staying and app.events[-1] == {"t": "state", "s": "idle"}


@pytest.mark.parametrize("words,done", [("Wasta", False), ("Hmm.", False), ("", False), ("Pause.", True), ("Screenshot", True)])
async def test_a_lone_unclear_word_does_nothing(app, words, done):
    await app.on_message({"t": "listen", "mode": "stay"})
    await app.on_request(words, [("1", "answer", {"words": "hello"})])
    await asyncio.sleep(0.05)
    assert bool(last(app, "result")) is done


@pytest.mark.parametrize("words", ["Stop.", "no, don't send it", "wait wait", "Cancel that", "Stop stop stop"])
async def test_stop_is_understood_on_the_laptop_itself(app, words):
    """The live voice service once took "Stop" for chatting, and the message went out."""
    await app.on_message({"t": "listen", "mode": "stay"})
    gate = asyncio.Event()
    job = app.runner.begin_calls("something long", [("answer", {"words": "x"})])
    job.task.cancel()
    app.runner.jobs[job.id] = job
    job.task = asyncio.create_task(gate.wait())
    app.ear.reads = [words]
    await speak(app, *QUIET * 12, *VOICE * 5, *QUIET * 5)
    await until(lambda: job.task.done())
    assert job.task.cancelled() and not sentences(app), "stopped before the sentence was even sent on"


async def test_the_count_stands_still_while_somebody_speaks(app):
    await app.on_message({"t": "listen", "mode": "stay"})
    assert not app.runner.somebody_speaks
    await speak(app, *QUIET * 12, *VOICE * 3)
    assert app.runner.somebody_speaks


async def test_stop_that_was_taken_for_chatting_still_stops(app):
    await app.on_message({"t": "listen", "mode": "stay"})
    job = app.runner.begin_calls("something long", [("answer", {"words": "x"})])
    app.on_unasked("Stop.")
    await until(lambda: job.task.done())
    app.on_unasked("yes the exam was hard")


async def test_works_while_the_speech_model_is_still_on_its_way(app):
    app.ear.can_read = False
    app.ear.reads = [""]
    await app.on_message({"t": "listen", "mode": "stay"})
    await speak(app, *QUIET * 12, *VOICE * 6, *QUIET * 15)
    assert len(sentences(app)) == 1


async def test_fetching_goes_on_where_it_broke_off(tmp_path, monkeypatch):
    import io
    import tarfile

    import httpx

    from munchi import hear

    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:bz2") as tar:
        for name in hear.MODEL_FILES:
            info = tarfile.TarInfo(f"{hear.SPEECH}/{name}")
            info.size = 4
            tar.addfile(info, io.BytesIO(b"data"))
    whole, asked = packed.getvalue(), []

    def answer(request):
        at = request.headers.get("range")
        asked.append(at)
        start = int(at[6:-1]) if at else 0
        return httpx.Response(206 if at else 200, content=whole[start:])

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **_: client(transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(hear, "MODELS_DIR", tmp_path)
    (tmp_path / f"{hear.SPEECH}.part").write_bytes(whole[:50])
    parts = []
    hear.fetch_model(parts.append)
    assert asked == ["bytes=50-"] and hear.model_is_here() and parts[-1] == 1.0
