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
from test_runner import last, munchi  # noqa: F401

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
    await chrome.begin("close it")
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
    chrome.settings.values["HANDS_PROFILES"] = allowed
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
