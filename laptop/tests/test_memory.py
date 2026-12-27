"""Conversations: every follow-up must land on what was really meant."""

import json

import httpx
import pytest
from test_runner import PEOPLE, Meta, last, meta, munchi  # noqa: F401

from munchi import screen
from munchi.actions import web
from munchi.actions.core import Failed
from munchi.desktop import Window
from munchi.profiles import Profile
from munchi.recent import Recent
from munchi.rules import read

NAMES = [c.name for c in PEOPLE]

FOLLOW_UPS = [
    ("pause it", ("media", {"what": "pause"})), ("pause that", ("media", {"what": "pause"})), ("pause the lofi music", ("media", {"what": "pause"})),
    ("stop the music", ("media", {"what": "pause"})), ("play it", ("media", {"what": "play"})), ("resume", ("media", {"what": "play"})),
    ("continue playing", ("media", {"what": "play"})), ("unpause it", ("media", {"what": "play"})),
    ("play it again", ("play_more", {"which": "same"})), ("play that song one more time", ("play_more", {"which": "same"})),
    ("replay", ("play_more", {"which": "same"})), ("play another one", ("play_more", {"which": "another"})),
    ("another song", ("play_more", {"which": "another"})), ("play something else", ("play_more", {"which": "another"})),
    ("I don't like this song", ("play_more", {"which": "another"})), ("change the song", ("play_more", {"which": "another"})),
    ("close it", ("window", {"move": "close", "name": "it"})), ("close that", ("window", {"move": "close", "name": "that"})),
    ("close the music", ("window", {"move": "close", "name": "music"})), ("close this window", ("window", {"move": "close"})),
    ("close this", ("window", {"move": "close"})), ("put it on the left", ("window", {"move": "left", "name": "it"})),
    ("move the video to the right side", ("window", {"move": "right", "name": "video"})), ("bring it back", ("window", {"move": "focus", "name": "it"})),
    ("make it full screen", ("window", {"move": "maximise", "name": "it"})), ("minimize it", ("window", {"move": "minimise", "name": "it"})),
    ("open it again", ("open_again", {})), ("open that again", ("open_again", {})), ("reopen the website", ("open_again", {"what": "website"})),
    ("open it in my Varun profile", ("open_again", {"profile": "Varun"})), ("play that in my work profile", ("open_again", {"profile": "work"})),
    ("tell him that I am outside", ("send_whatsapp", {"to": "him", "message": "I am outside"})),
    ("tell her I will call later", ("send_whatsapp", {"to": "her", "message": "I will call later"})),
    ("send the same message to Sara", ("send_whatsapp", {"to": "Sara", "message": "{same message}"})),
    ("send it to Sara too", ("send_whatsapp", {"to": "Sara", "message": "{same message}"})),
    ("always use my Varun profile", ("use_profile", {"profile": "Varun"})), ("use my work profile from now on", ("use_profile", {"profile": "work"})),
    ("use your own chrome", ("use_profile", {"profile": "munchi"})),
]


@pytest.mark.parametrize("said,wanted", FOLLOW_UPS, ids=[s for s, _ in FOLLOW_UPS])
def test_follow_up(said, wanted):
    assert read(said, NAMES) == [wanted]


@pytest.mark.parametrize("said", ["tell me about it", "make it shorter", "is it raining", "what is the same as that"])
def test_unclear_follow_ups_go_to_the_brain(said):
    assert read(said, NAMES) is None


# The memory itself

def test_it_means_the_newest_thing_that_is_still_open():
    recent = Recent()
    recent.add("site", "wikipedia", 1)
    recent.add("video", "Relaxing Piano Music: Romantic", 2, query="piano music")
    recent.add("app", "Calculator", 3)
    assert recent.window_for("it", {1, 2, 3}).name == "Calculator"
    assert recent.window_for("it", {1, 2}).window == 2
    assert recent.window_for("the music", {1, 2, 3}).window == 2
    assert recent.window_for("the piano one", {1, 2, 3}).window == 2
    assert recent.window_for("wikipedia", {1, 2, 3}).window == 1
    assert recent.window_for("the website", {1, 2, 3}).window == 1
    assert recent.window_for("the music", {1, 3}) is None and recent.window_for("firefox", {1, 2, 3}) is None


def test_old_things_are_forgotten():
    recent = Recent()
    recent.add("person", "Sara").at -= 60 * 60
    assert recent.last("person") is None


def test_the_brain_only_sees_message_texts_when_the_user_points_back():
    recent = Recent()
    recent.said("send a message to Sara saying my PIN is 1234", "Sent to Sara", True)
    recent.said("play lofi music", "Playing lofi", True)
    assert "1234" not in recent.for_brain("what is the capital of France") and "lofi" in recent.for_brain("what is the capital of France")
    assert "1234" in recent.for_brain("send the same in Urdu to Ali")


# Whole conversations

class Desk:
    """A pretend screen that remembers which windows are open and where they were put."""

    def __init__(self):
        self.open, self.moves, self.front, self.next = {}, [], 0, 100

    def add(self, title, app="munchi-chrome", pid=7):
        self.next += 1
        self.open[self.next] = Window(self.next, title, app, pid)
        self.front = self.next
        return self.open[self.next]

    def windows(self):
        return list(self.open.values())

    def active(self):
        return self.open.get(self.front)

    def close(self, wid):
        self.open.pop(wid, None)

    def __getattr__(self, name):
        return lambda *a: self.moves.append((name, *a))


async def nothing(*_):
    """This pretend Chrome only knows windows. Tabs have their own tests."""


@pytest.fixture
def talk(munchi, monkeypatch):  # noqa: F811
    """Munchi with a pretend YouTube, Chrome and screen. Returns a function that speaks and gives the answer."""
    desk = munchi.desktop = Desk()
    munchi.profiles_used = []

    class Browser:
        refused = set()

        async def show(self, ctx, url, fresh=False):
            return desk.add(url)

    monkeypatch.setattr(screen, "tabs", lambda pid, title: (1, title))  # each page has a window of its own
    monkeypatch.setattr(screen, "tab_names", lambda pid, title: ([title], 0))
    monkeypatch.setattr(web, "_new_tab", nothing)

    async def in_profile(ctx, profile, url=""):
        munchi.profiles_used.append(profile.label)
        return desk.add(url, "google-chrome", 9)

    async def videos(query):
        return [(f"{query[:4]}{n:07d}", f"{query} number {n}") for n in range(1, 4)]

    async def playing(ctx, title, pid):
        ctx.player_used(title)

    munchi.browser = Browser()
    monkeypatch.setattr(web, "open_in_profile", in_profile)
    monkeypatch.setattr(web, "find_videos", videos)
    monkeypatch.setattr(web, "really_playing", playing)
    monkeypatch.setattr(web, "save_value", lambda *_: None)
    monkeypatch.setattr(web, "profiles", lambda: [
        Profile("Default", "Nadia Example", "Nadia", "Nadia Example"), Profile("P1", "campus.edu", "Nadia", "campus.edu (Nadia)"),
        Profile("P2", "campus.edu", "Bilal", "campus.edu (Bilal)"), Profile("P14", "Work", "Office", "Work")])

    async def speak(words):
        await munchi.begin(words)
        result = last(munchi, "result")
        return result["text"] if result["ok"] else f"NO: {result['text']}"

    speak.desk, speak.munchi = desk, munchi
    return speak


async def test_music_conversation(talk):
    assert await talk("play lofi music") == "Playing lofi music number 1"
    first = talk.desk.front
    assert await talk("play another one") == "Playing lofi music number 2"
    assert first not in talk.desk.open and len(talk.desk.open) == 1, "the first video is closed, so two songs never play at once"
    assert await talk("I don't like this song") == "Playing lofi music number 3"
    assert "played everything" in await talk("another one")
    assert await talk("play it again") == "Playing lofi music number 3"
    await talk("put it on the left")
    assert talk.desk.moves[-1] == ("tile", talk.desk.front, "left")
    assert "closed" in await talk("close the music") and not talk.desk.open
    assert await talk("open it again") == "Playing lofi music number 3"


async def test_close_both(talk):
    await talk("play lofi music")
    await talk("open wikipedia")
    mine = talk.desk.add("My own work", "editor")
    assert await talk("close both of them") == "Closed 2 tabs" and list(talk.desk.open) == [mine.id]


async def test_it_moves_on_with_the_conversation(talk):
    await talk("play lofi music")
    music = talk.desk.front
    await talk("open wikipedia")
    wiki = talk.desk.front
    await talk("close it")
    assert wiki not in talk.desk.open and music in talk.desk.open
    await talk("close it")
    assert not talk.desk.open
    assert "NO: I'm not sure which window" in await talk("close it")


async def test_profile_conversation(talk):
    await talk("open youtube")
    assert await talk("open it in my nadia profile") == "youtube is open in your Nadia Example profile", "a name fits before a person does"
    assert await talk("open it again") == "youtube is in front again", "it was never closed"
    await talk("close it")
    assert await talk("reopen it") == "youtube is open in your Nadia Example profile", "it comes back where it was"
    assert "From now on" in await talk("always use my work profile")
    assert await talk("play lofi music") == "Playing lofi music number 1"
    assert "number 2" in await talk("play another one")
    await talk("use your own chrome")
    assert await talk("open wikipedia") == "wikipedia is open"
    assert talk.munchi.profiles_used == ["Nadia Example", "Nadia Example", "Work", "Work"]


async def test_people_conversation(talk, meta):  # noqa: F811
    assert "Who do you mean" in await talk("tell him I am outside")
    await talk("send a message to Zohaib Ahmed saying we are late")
    await talk("tell him that I am outside")
    await talk("send the same message to Sara")
    await talk("tell her to hurry")
    assert [(m["to"], m["text"]["body"].removeprefix("Varun: ")) for m in meta.sent] == [
        ("923002222222", "we are late"), ("923002222222", "I am outside"), ("923003333333", "I am outside"), ("923003333333", "to hurry")]


async def test_the_brain_is_told_what_happened_and_may_use_him(talk, meta):  # noqa: F811
    seen = []

    def answer(request: httpx.Request):
        seen.append(json.loads(request.content)["input"][0]["text"])
        return httpx.Response(200, json={"steps": [{"type": "function_call", "name": "send_whatsapp", "arguments": {"to": "Zohaib Ahmed", "message": "is he coming"}}]})

    await talk("play lofi music")
    await talk("send a message to Zohaib Ahmed saying hi")
    talk.munchi.settings.values |= {"GEMINI_API_KEY": "a"}
    talk.munchi.brain.client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    await talk("ask him if he is coming tonight")
    assert "play lofi music" in seen[0] and "lofi music number 1" in seen[0]
    assert [m["to"] for m in meta.sent] == ["923002222222"] * 2, "him was already clear, so there is no question"


async def test_stop_means_the_music_when_nothing_else_runs(talk, monkeypatch):
    from munchi.actions import system

    state = {"on": True}
    monkeypatch.setattr(system, "players", lambda: [system.Player("a", state["on"], "a")])
    monkeypatch.setattr(system, "tell_player", lambda player, method: state.update(on=method == "Play"))
    assert await talk("stop") == "Paused" and state == {"on": False}


def test_same_message_needs_a_message(munchi):  # noqa: F811
    with pytest.raises(Failed):
        munchi._fill_in({"to": "Sara", "message": "{same message}"})
