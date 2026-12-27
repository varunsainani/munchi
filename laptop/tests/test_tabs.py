"""Munchi shares Chrome with the user, so it may only ever close what it opened itself."""

import asyncio

import pytest

from munchi import screen
from munchi.actions import pages, web
from munchi.actions.core import Failed
from munchi.desktop import Window
from munchi.profiles import Profile
from munchi.rules import read
from munchi.runner import in_short
from munchi.words import first_sentence
from test_memory import Desk
from test_runner import last, munchi, until  # noqa: F401

CHROME = "google-chrome google-chrome"
WORK = Profile("Profile 5", "Work", "Nadia", "Work")


@pytest.fixture
def chrome(munchi, monkeypatch):  # noqa: F811
    """A pretend Chrome. Each window has a list of tabs, and the last one is in front."""
    desk = munchi.desktop = Desk()
    tabs, pressed = {}, []

    def add(*addresses):
        window = desk.add(addresses[-1].split("/")[0].title(), CHROME, 7)
        tabs[window.id] = list(addresses)
        desk.activate(window.id)
        return window

    def look(pid, title):
        found = next((i for i, w in desk.open.items() if w.title == title and i in tabs), None)
        return (len(tabs[found]), tabs[found][-1]) if found else (0, "")

    def keys(which):
        pressed.append(which)
        active = desk.active()
        if which == "ctrl+w" and active:
            tabs[active.id].pop()

    desk.keys = keys
    desk.activate = lambda wid: setattr(desk, "front", wid)
    monkeypatch.setattr(screen, "tabs", look)
    munchi.add, munchi.tabs, munchi.pressed = add, tabs, pressed
    return munchi


async def test_the_users_tabs_survive_close_everything(chrome):
    window = chrome.add("mail.google.com/mail", "dash.cloudflare.com", "github.com")
    chrome.recent.add("site", "github", window.id, url="https://github.com/", profile="Work")
    await chrome.begin("close everything you opened")
    assert last(chrome, "result")["ok"]
    assert window.id in chrome.desktop.open and chrome.tabs[window.id] == ["mail.google.com/mail", "dash.cloudflare.com"]


async def test_never_closes_a_tab_the_user_moved_to(chrome):
    window = chrome.add("github.com", "mail.google.com/mail")
    chrome.recent.add("site", "github", window.id, url="https://github.com/", profile="Work")
    await chrome.begin("close everything you opened")
    result = last(chrome, "result")
    assert not result["ok"] and "your own tabs" in result["text"] and not chrome.pressed and window.id in chrome.desktop.open


async def test_leaves_a_window_it_cannot_see_into(chrome, monkeypatch):
    window = chrome.add("github.com")
    monkeypatch.setattr(screen, "tabs", lambda pid, title: (0, ""))
    chrome.recent.add("site", "github", window.id, url="https://github.com/", profile="Work")
    job = chrome.begin("close it")
    await until(lambda: chrome.asking)
    assert last(chrome, "ask")["options"] == ["Only this tab", "The whole window", "Leave it"]
    chrome.begin("leave it open")
    await job
    assert not last(chrome, "result")["ok"] and window.id in chrome.desktop.open


async def test_a_window_of_its_own_is_closed(chrome):
    window = chrome.add("github.com")
    chrome.recent.add("site", "github", window.id, url="https://github.com/", profile="Work")
    await chrome.begin("close it")
    assert last(chrome, "result")["ok"] and window.id not in chrome.desktop.open


async def test_a_profile_that_brings_old_tabs_back_gets_a_second_window(chrome, monkeypatch):
    starts = []

    def launch(*command):
        starts.append(command)
        chrome.add(*(["mail.google.com/mail", "github.com"] if len(starts) == 1 else ["github.com"]))

    monkeypatch.setattr(web, "launch", launch)
    monkeypatch.setattr(web, "loaded", lambda *_: asyncio.sleep(0))
    ctx = type("Ctx", (), {"desktop": chrome.desktop, "recent": chrome.recent, "sleep": staticmethod(lambda _: asyncio.sleep(0)), "wait_until": staticmethod(lambda check, *_: asyncio.sleep(0, check()))})()
    window = await web.open_in_profile(ctx, WORK, "https://github.com/")
    old = next(i for i in chrome.tabs if i != window.id)
    assert len(starts) == 2 and chrome.tabs[window.id] == ["github.com"] and chrome.tabs[old] == ["mail.google.com/mail"]


@pytest.mark.parametrize("title,arrived", [
    ("Loading… - Google Chrome", False), ("github.com - Google Chrome", False), ("Untitled - Google Chrome", False), ("New Tab - Google Chrome", False), ("GitHub - Google Chrome", True),
    ("Loading docks of Karachi - Google Chrome", True),
])
async def test_says_open_only_when_the_page_is_there(title, arrived, monkeypatch):
    monkeypatch.setattr(screen, "look", lambda *_: ([], ""))

    class Ctx:
        desktop = type("D", (), {"windows": staticmethod(lambda: [Window(1, title, CHROME, 7)]), "size": staticmethod(lambda: (1920, 1080))})

        async def wait_until(self, check, *_):
            if not check():
                raise Failed("too slow")

    if arrived:
        await pages.loaded(Ctx(), 1, "https://github.com/", "github")
    else:
        with pytest.raises(Failed):
            await pages.loaded(Ctx(), 1, "https://github.com/", "github")


@pytest.mark.parametrize("words,robot", [("Our systems have detected unusual traffic from your computer network.", True), ("A long page without any title. " * 20, False)])
async def test_a_page_without_a_title(words, robot, monkeypatch):
    monkeypatch.setattr(screen, "look", lambda *_: ([], words))

    class Ctx:
        desktop = type("D", (), {"windows": staticmethod(lambda: [Window(1, "https://www.google.com/search?q=x - Google Chrome", CHROME, 7)]), "size": staticmethod(lambda: (1920, 1080))})

        async def wait_until(self, check, *_):
            raise Failed("too slow")

    if robot:
        with pytest.raises(pages.NeedsHuman):
            await pages.loaded(Ctx(), 1, "https://www.google.com/search?q=x", "google.com")
    else:
        await pages.loaded(Ctx(), 1, "https://www.google.com/search?q=x", "google.com")


@pytest.mark.parametrize("address,url,same", [
    ("github.com", "https://github.com/", True), ("daraz.pk/catalog?q=x", "https://www.daraz.pk/catalog/?q=x", True), ("mail.google.com/mail", "https://www.google.com/", False), ("", "https://github.com", False),
    ("github.com.evil.io", "https://github.com", False),
])
def test_same_site(address, url, same):
    assert pages.same_site(address, url) is same


@pytest.mark.parametrize("answer,short", [("It costs Rs. 679. Another is cheaper.", "It costs Rs. 679."), ("Dr. Khan wrote it. In 1990.", "Dr. Khan wrote it."), ("Yes", "Yes"), ("It is No. 1 in the list. Good.", "It is No. 1 in the list.")])
def test_first_sentence(answer, short):
    assert first_sentence(answer) == short


def test_says_things_once():
    assert in_short(["Files is open", "Files is on the left", "Calculator is open"]) == "Files is on the left. Calculator is open"


@pytest.mark.parametrize("allowed,opens", [("Work | Home", "Work"), ("", None)])
async def test_google_asks_a_new_chrome_if_it_is_a_robot(chrome, monkeypatch, allowed, opens):
    shown = []

    class Browser:
        refused = set()

        async def show(self, ctx, url, fresh=False):
            shown.append("own")
            raise pages.NeedsHuman

        window_of = staticmethod(lambda ctx, site: None)

    async def in_profile(ctx, profile, url=""):
        shown.append(profile.label)
        return chrome.add("google.com")

    chrome.browser = Browser()
    chrome.settings.values |= {"HANDS_PROFILES": allowed, "CHROME_PROFILE": "munchi"}
    monkeypatch.setattr(web, "open_in_profile", in_profile)
    monkeypatch.setattr(web, "profiles", lambda: [WORK])
    await chrome.begin("search google for robots")
    await chrome.begin("search google for kites")
    assert last(chrome, "result")["ok"] is bool(opens) and shown == (["own", "Work", "Work"] if opens else ["own", "own"])


async def test_of_several_alike_the_allowed_profile_is_meant(chrome, monkeypatch):
    alike = [Profile(f"P{n}", "campus.edu", who, f"campus.edu ({who})") for n, who in enumerate(("Bilal", "Nadia", "Omar"))]
    monkeypatch.setattr(web, "profiles", lambda: alike)
    chrome.settings.values["HANDS_PROFILES"] = "campus.edu (Nadia)"
    ctx = type("Ctx", (), {"settings": chrome.settings})()
    assert (await web.pick_profile(ctx, "campus")).person == "Nadia"


def test_a_reminder_and_a_task():
    both = read("remind me in one minute to drink water and make the screen a little brighter", [])
    assert both and both[0] == ("set_alarm", {"kind": "reminder", "time": "in 1 minute", "label": "drink water"}) and len(both) == 2 and both[1][0] != "set_alarm"
    assert read("remind me in 10 minutes to call Ali and open the door", []) is None  # the brain decides
    assert len(read("remind me in 10 minutes to call Ali", [])) == 1


# What really went wrong with the first commands from a real phone


@pytest.fixture
def desk(chrome, monkeypatch):
    """The user has a window with their own tabs open. Pages Munchi opens get a window of their own."""
    chrome.settings.values["HANDS_PROFILES"] = "Work"
    monkeypatch.setattr(web, "profiles", lambda: [WORK])
    chrome.theirs = chrome.add("mail.google.com/mail", "youtube.com/watch")
    chrome.placed = []
    chrome.desktop.tile = lambda wid, side: chrome.placed.append((wid, side))

    async def in_profile(ctx, profile, url=""):
        return chrome.add(url.split("//")[-1] or "newtab")

    monkeypatch.setattr(web, "open_in_profile", in_profile)
    return chrome


def mine(desk):
    return [i for i in desk.desktop.open if i != desk.theirs.id]


def test_open_chrome_and_search_is_one_thing():
    assert read("Hey Munchi, open the Chrome and search for the Karachi weather.", []) == [("search", {"query": "Karachi weather", "where": "google"})]


async def test_chrome_opens_a_window_of_its_own(desk):
    await desk.begin("open chrome")
    assert last(desk, "result")["ok"] and len(mine(desk)) == 1 and desk.tabs[desk.theirs.id] == ["mail.google.com/mail", "youtube.com/watch"]


async def test_the_next_page_takes_the_empty_window_and_its_side(desk):
    await desk.begin_calls("on the right side open another tab and search for tea", [
        ("shortcut", {"what": "new_tab"}), ("window", {"move": "right"}), ("search", {"query": "tea"})]).task
    assert len(mine(desk)) == 1 and desk.placed[-1] == (mine(desk)[0], "right")
    assert desk.theirs.id not in [wid for wid, _ in desk.placed]


async def test_another_tab_keeps_the_first_one(desk):
    await desk.begin_calls("search tea", [("search", {"query": "tea"})]).task
    await desk.begin_calls("search milk in another tab", [("search", {"query": "milk", "another": "yes"})]).task
    assert len(mine(desk)) == 2
    await desk.begin_calls("search sugar", [("search", {"query": "sugar"})]).task
    assert len(mine(desk)) == 2, "without 'another' the page is replaced"


@pytest.mark.parametrize("name", ["", "it", "Google Chrome", "that chrome tab", "chrome tab", "tab", "that chrome tape"])
async def test_that_chrome_tab_is_munchis_own(desk, name):
    await desk.begin_calls("search tea", [("search", {"query": "tea"})]).task
    desk.desktop.activate(desk.theirs.id)
    await desk.begin_calls("shift it to the left side", [("window", {"move": "left", **({"name": name} if name else {})})]).task
    assert desk.placed == [(mine(desk)[0], "left")]


async def test_close_all_the_profiles_you_opened_leaves_none(desk):
    await desk.begin("open chrome")
    await desk.begin_calls("search tea", [("search", {"query": "tea"})]).task
    await desk.begin_calls("another", [("open_website", {"site": "github", "another": "yes"})]).task
    await desk.begin("close all the profiles you opened")
    assert not mine(desk) and desk.theirs.id in desk.desktop.open and "left" not in last(desk, "result")["text"]


async def test_closing_the_users_own_window_is_their_choice(desk):
    job = desk.begin_calls("close that chrome tab too", [("window", {"move": "close", "name": "chrome"})])
    await until(lambda: desk.asking)
    assert "2 tabs" in last(desk, "ask")["q"]
    desk.begin("only this tab")
    await job.task
    assert desk.tabs[desk.theirs.id] == ["mail.google.com/mail"] and desk.theirs.id in desk.desktop.open


async def test_an_app_that_was_open_before_is_not_closed(desk, monkeypatch):
    from munchi.actions import apps

    editor = desk.desktop.add("Notes", "editor")

    async def found(ctx, name):
        return type("App", (), {"get_name": lambda self: "Notes", "get_id": lambda self: "notes.desktop"})()

    async def up(ctx, app):
        return editor.id

    monkeypatch.setattr(apps, "find_app", found)
    monkeypatch.setattr(apps, "bring_up", up)
    await desk.begin_calls("open notes", [("open_app", {"name": "notes"})]).task
    await desk.begin("close everything you opened")
    assert editor.id in desk.desktop.open


async def test_the_new_page_goes_to_the_side_not_the_old_one(desk):
    await desk.begin_calls("search tea", [("search", {"query": "tea"})]).task
    old = mine(desk)[0]
    await desk.begin_calls("On the right side, open another tab and search milk", [
        ("window", {"move": "right"}), ("shortcut", {"what": "new_tab"}), ("search", {"query": "milk", "another": "yes"})]).task
    new = next(i for i in mine(desk) if i != old)
    assert (new, "right") in desk.placed and old not in [wid for wid, _ in desk.placed]


async def test_put_it_left_and_open_mail_keeps_its_order(desk):
    await desk.begin_calls("search tea", [("search", {"query": "tea"})]).task
    old = mine(desk)[0]
    await desk.begin_calls("put it on the left and open github", [("window", {"move": "left"}), ("open_website", {"site": "github"})]).task
    assert desk.placed == [(old, "left")]


@pytest.mark.parametrize("name,title,same", [
    ("Only King Moves - YouTube - Audio playing - Google Chrome", "Only King Moves - YouTube - Google Chrome", True),
    ("(1) Hits - YouTube - Audio playing - Google Chrome", "Hits - YouTube - Google Chrome", True), ("Hits - YouTube - Google Chrome - Nadia", "(3) Hits - YouTube - Google Chrome", True),
    ("Mail - Google Chrome", "Hits - Google Chrome", False), ("", "Hits", False), ("Hits", "", False),
])
def test_chrome_adds_words_to_its_name(name, title, same):
    from munchi.eyes import same_title

    assert same_title(name, title) is same


@pytest.fixture
def tube(desk, monkeypatch):
    async def videos(query):
        return [(f"{query[:3]}{n:08d}", f"{query} number {n}") for n in range(1, 4)]

    async def playing(*_):
        pass

    monkeypatch.setattr(web, "find_videos", videos)
    monkeypatch.setattr(web, "really_playing", playing)
    return desk


@pytest.mark.parametrize("call", [("click", {"name": "the second video"}), ("operate", {"goal": "Play the second video"})])
async def test_the_second_video_of_the_search_plays_in_the_same_window(tube, call):
    await tube.begin_calls("search youtube for coke studio", [("search", {"query": "coke studio", "where": "youtube"})]).task
    await tube.begin_calls("play the second video", [call]).task
    assert last(tube, "result")["text"] == "Playing coke studio number 2" and len(mine(tube)) == 1


async def test_the_first_video_may_be_playing_already(tube):
    await tube.begin("play lofi")
    await tube.begin("play the first video")
    assert "already on" in last(tube, "result")["text"] and len(mine(tube)) == 1


async def test_opening_youtube_and_clicking_for_a_song_becomes_playing_it(tube):
    await tube.begin_calls("on the right side open another tab and play a YouTube song", [
        ("open_website", {"site": "youtube", "another": "yes"}), ("window", {"move": "right"}), ("operate", {"goal": "Play a YouTube song"})]).task
    assert last(tube, "result")["ok"] and "coke studio" in last(tube, "result")["text"] and tube.placed[-1] == (mine(tube)[0], "right")
