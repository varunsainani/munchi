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
    """A pretend Chrome. Each window has tabs from left to right, and one of them is showing."""
    desk = munchi.desktop = Desk()
    tabs, showing, pressed = {}, {}, []

    def titled(wid):
        address = tabs[wid][showing[wid]]
        desk.open[wid] = Window(wid, f"{name_of(address)} - Google Chrome", CHROME, 7)
        return desk.open[wid]

    def add(*addresses):
        window = desk.add("new", CHROME, 7)
        tabs[window.id], showing[window.id] = list(addresses), len(addresses) - 1
        desk.activate(window.id)
        return titled(window.id)

    def find(title):
        return next((i for i, w in desk.open.items() if w.title == title and i in tabs), None)

    def close(wid, index):
        tabs[wid].pop(index)
        if not tabs[wid]:
            return desk.close(wid)
        showing[wid] = min(showing[wid] - (index < showing[wid]), len(tabs[wid]) - 1)
        titled(wid)

    def tab_do(pid, title, index, what):
        wid = find(title)
        if wid is None or index >= len(tabs[wid]):
            return False
        if what == "close":
            close(wid, index)
        else:
            showing[wid] = index
            titled(wid)
        return True

    def keys(which):
        pressed.append(which)
        active = desk.active()
        if which == "ctrl+w" and active:
            close(active.id, showing[active.id])
        if which == "ctrl+t" and active:
            tabs[active.id].append("newtab")
            showing[active.id] = len(tabs[active.id]) - 1
            titled(active.id)

    def launch(*command):
        """What Chrome does with an address: a new window, or a tab in the window that was used last."""
        address = next((c.split("//")[-1] for c in command[1:] if not c.startswith("--")), "newtab")
        if "--new-window" in command or not desk.active() or desk.active().id not in tabs:
            return add(address)
        wid = desk.active().id
        tabs[wid].append(address)
        showing[wid] = len(tabs[wid]) - 1
        titled(wid)

    desk.keys = keys
    desk.activate = lambda wid: setattr(desk, "front", wid)
    monkeypatch.setattr(web, "launch", launch)
    monkeypatch.setattr(web, "loaded", lambda *_: asyncio.sleep(0))
    monkeypatch.setattr(screen, "tabs", lambda pid, title: (len(tabs[i]), tabs[i][showing[i]]) if (i := find(title)) else (0, ""))
    monkeypatch.setattr(screen, "tab_names", lambda pid, title: ([name_of(t) for t in tabs[i]], showing[i]) if (i := find(title)) else ([], -1))
    monkeypatch.setattr(screen, "tab_do", tab_do)
    munchi.add, munchi.tabs, munchi.pressed, munchi.showing = add, tabs, pressed, showing
    return munchi


def name_of(address):
    """'google.com/search?q=tea' has the title 'Tea Google.Com', as search pages have the question in their title."""
    site, _, rest = address.removeprefix("www.").partition("/")
    return f"{rest.split('=')[-1].replace('+', ' ')} {site}".strip().title()


async def test_the_users_tabs_survive_close_everything(chrome):
    window = chrome.add("mail.google.com/mail", "dash.cloudflare.com", "github.com")
    chrome.recent.add("site", "github", window.id, url="https://github.com/", profile="Work")
    await chrome.begin("close everything you opened")
    assert window.id in chrome.desktop.open and chrome.tabs[window.id] == ["mail.google.com/mail", "dash.cloudflare.com"]
    assert last(chrome, "result")["text"] == "Closed 1 tab. Your own tabs are still open"


async def test_closes_its_own_tab_even_if_the_user_is_on_another_one(chrome):
    window = chrome.add("github.com", "mail.google.com/mail")
    chrome.recent.add("site", "github", window.id, url="https://github.com/", profile="Work")
    await chrome.begin("close everything you opened")
    assert chrome.tabs[window.id] == ["mail.google.com/mail"]


async def test_never_closes_a_window_where_only_the_users_tab_is_left(chrome):
    window = chrome.add("mail.google.com/mail")
    chrome.recent.add("site", "github", window.id, url="https://github.com/", profile="Work")
    await chrome.begin("close everything you opened")
    assert chrome.tabs[window.id] == ["mail.google.com/mail"] and not last(chrome, "result")["ok"]


async def test_leaves_a_window_it_cannot_see_into(chrome, monkeypatch):
    window = chrome.add("github.com")
    monkeypatch.setattr(screen, "tabs", lambda pid, title: (0, ""))
    monkeypatch.setattr(screen, "tab_names", lambda pid, title: ([], -1))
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
    ctx = type("Ctx", (), {"desktop": chrome.desktop, "recent": chrome.recent, "sleep": staticmethod(lambda _: asyncio.sleep(0)), "wait_until": staticmethod(lambda check, *_: asyncio.sleep(0, check()))})()
    window = await web.open_in_profile(ctx, WORK, "https://github.com")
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
def desk(chrome, monkeypatch, request):
    """The user has a window with their own tabs open, and at the end it must be as it was."""
    chrome.settings.values["HANDS_PROFILES"] = "Work"
    monkeypatch.setattr(web, "profiles", lambda: [WORK])
    chrome.theirs = chrome.add("mail.google.com/mail", "youtube.com/watch")
    chrome.placed = []
    chrome.desktop.tile = lambda wid, side: chrome.placed.append((wid, side))
    chrome.do = lambda words, *calls: chrome.begin_calls(words, list(calls)).task
    yield chrome
    if not request.node.get_closest_marker("theirs_may_change"):
        assert chrome.tabs[chrome.theirs.id] == ["mail.google.com/mail", "youtube.com/watch"]
        assert chrome.theirs.id not in [wid for wid, _ in chrome.placed]


def mine(desk):
    return [i for i in desk.desktop.open if i != desk.theirs.id]


def tabs_open(desk):
    """The tabs of Munchi's only window."""
    assert len(mine(desk)) == 1, f"one window expected, not {len(mine(desk))}"
    return [name_of(t) for t in desk.tabs[mine(desk)[0]]]


SEARCH = lambda q, **more: ("search", {"query": q, **more})  # noqa: E731


def test_open_chrome_and_search_is_one_thing():
    assert read("Hey Munchi, open the Chrome and search for the Karachi weather.", []) == [("search", {"query": "Karachi weather", "where": "google"})]


async def test_chrome_opens_a_window_of_its_own_once(desk):
    await desk.begin("open chrome")
    await desk.begin("open chrome")
    assert tabs_open(desk) == ["Newtab"] and last(desk, "result")["text"] == "Chrome is in front"


async def test_another_tab_is_a_tab_in_the_same_window(desk):
    await desk.do("search for the weather", SEARCH("weather"))
    desk.desktop.activate(desk.theirs.id)  # the user looks at their own window in between
    await desk.do("Open another tab in same window. And search for the Wikipedia.", ("shortcut", {"what": "new_tab"}), ("search_site", {"site": "Wikipedia", "query": "Wikipedia"}))
    assert len(tabs_open(desk)) == 2 and "Weather" in tabs_open(desk)[0] and "Wikipedia" in tabs_open(desk)[1]


async def test_two_tabs_and_then_youtube(desk):
    await desk.do("Open the Chrome. And open two tabs", ("open_app", {"name": "google-chrome"}), ("search_site", {"another": "yes", "query": "Karachi weather", "site": "Wikipedia"}), SEARCH("weather of Karachi", another="yes"))
    await desk.do("In another tab, open the YouTube.", ("shortcut", {"what": "new_tab"}), ("open_website", {"site": "youtube.com"}))
    assert len(tabs_open(desk)) == 3 and tabs_open(desk)[-1] == "Youtube.Com" and "Newtab" not in tabs_open(desk)


async def test_a_new_search_takes_the_place_of_the_last_one(desk):
    await desk.do("search tea", SEARCH("tea"))
    await desk.do("open github", ("open_website", {"site": "github"}))
    await desk.do("search milk", SEARCH("milk"))
    assert tabs_open(desk) == ["Github.Com", "Milk Google.Com"]


async def test_goes_back_to_a_tab_that_is_open(desk):
    await desk.do("open github", ("open_website", {"site": "github"}))
    await desk.do("search tea", SEARCH("tea"))
    await desk.do("open github", ("open_website", {"site": "github"}))
    assert len(tabs_open(desk)) == 2 and desk.showing[mine(desk)[0]] == 0
    await desk.do("go to the google tab", ("window", {"move": "focus", "name": "google search"}))
    assert desk.showing[mine(desk)[0]] == 1


@pytest.mark.parametrize("name", ["github", "the github tab", "Github.Com - Google Chrome", "that github website"])
async def test_closes_only_that_tab(desk, name):
    await desk.do("open github", ("open_website", {"site": "github"}))
    await desk.do("search tea", SEARCH("tea"))
    await desk.do("close it", ("window", {"move": "close", "name": name}))
    assert last(desk, "result")["ok"] and tabs_open(desk) == ["Tea Google.Com"]


@pytest.mark.parametrize("name", ["", "it", "that chrome tab", "tab"])
async def test_that_tab_is_the_last_one(desk, name):
    await desk.do("open github", ("open_website", {"site": "github"}))
    await desk.do("search tea", SEARCH("tea"))
    await desk.do("close that tab", ("window", {"move": "close", "name": name}))
    assert tabs_open(desk) == ["Github.Com"]


async def test_a_page_whose_title_has_changed_is_still_found(desk):
    await desk.do("open github", ("open_website", {"site": "github"}))
    await desk.do("search tea", SEARCH("tea"))
    desk.tabs[mine(desk)[0]][0] = "github.com/someone/project"
    await desk.do("close github", ("window", {"move": "close", "name": "github"}))
    assert tabs_open(desk) == ["Tea Google.Com"]


async def test_on_the_right_side_gets_a_window_next_to_the_first(desk):
    await desk.do("search tea", SEARCH("tea"))
    first = mine(desk)[0]
    await desk.do("On the right side, open another tab and search milk", ("window", {"move": "right"}), ("shortcut", {"what": "new_tab"}), SEARCH("milk"))
    second = next(i for i in mine(desk) if i != first)
    assert sorted(desk.placed) == sorted([(second, "right"), (first, "left")]) and len(desk.tabs[first]) == len(desk.tabs[second]) == 1


async def test_one_of_two_tabs_goes_to_a_side(desk):
    await desk.do("open github", ("open_website", {"site": "github"}))
    await desk.do("search tea", SEARCH("tea"))
    await desk.do("put github on the left", ("window", {"move": "left", "name": "github"}))
    alone = next(i for i in mine(desk) if [name_of(t) for t in desk.tabs[i]] == ["Github.Com"])
    assert len(mine(desk)) == 2 and desk.placed == [(alone, "left")]


async def test_shift_it_moves_the_whole_window(desk):
    await desk.do("open github", ("open_website", {"site": "github"}))
    await desk.do("search tea", SEARCH("tea"))
    await desk.do("shift it to the left side", ("window", {"move": "left"}))
    assert len(tabs_open(desk)) == 2 and desk.placed == [(mine(desk)[0], "left")]


async def test_put_it_left_and_open_mail_keeps_its_order(desk):
    await desk.do("search tea", SEARCH("tea"))
    await desk.do("put it on the left and open github", ("window", {"move": "left"}), ("open_website", {"site": "github"}))
    assert desk.placed == [(mine(desk)[0], "left")] and len(tabs_open(desk)) == 2


async def test_close_everything_closes_the_window_with_all_its_tabs(desk):
    await desk.do("open github", ("open_website", {"site": "github"}))
    await desk.do("search tea", SEARCH("tea"))
    await desk.begin("close all the profiles you opened")
    assert not mine(desk) and last(desk, "result")["text"] == "Closed 2 tabs"


async def test_a_tab_the_user_added_stays(desk):
    await desk.do("open github", ("open_website", {"site": "github"}))
    desk.tabs[mine(desk)[0]].append("docs.google.com/essay")
    await desk.begin("close everything you opened")
    assert tabs_open(desk) == ["Essay Docs.Google.Com"] or tabs_open(desk) == [name_of("docs.google.com/essay")]


@pytest.mark.parametrize("said,asks", [("", True), ("a chrome profile", True), ("Work", False)])
async def test_open_a_chrome_profile_asks_which_one(desk, monkeypatch, said, asks):
    home = Profile("Default", "Home", "Nadia", "Home")
    monkeypatch.setattr(web, "profiles", lambda: [WORK, home])
    desk.settings.values["HANDS_PROFILES"] = "Work | Home"
    job = desk.do("Open a Chrome profile.", ("open_chrome_profile", {"profile": said} if said else {}))
    if asks:
        await until(lambda: desk.asking)
        assert last(desk, "ask")["options"] == ["Work", "Home"]
        desk.begin("the first one")
    await job
    assert last(desk, "result")["text"] == "Your Work profile is open"


@pytest.mark.theirs_may_change
async def test_closing_the_users_own_window_is_their_choice(desk):
    job = desk.do("close that chrome tab too", ("window", {"move": "close", "name": "chrome"}))
    await until(lambda: desk.asking)
    assert "2 tabs" in last(desk, "ask")["q"]
    desk.begin("only this tab")
    await job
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


@pytest.mark.parametrize("name,title,same", [
    ("Only King Moves - YouTube - Audio playing - Google Chrome", "Only King Moves - YouTube - Google Chrome", True),
    ("(1) Hits - YouTube - Audio playing - Google Chrome", "Hits - YouTube - Google Chrome", True), ("Hits - YouTube - Google Chrome - Nadia", "(3) Hits - YouTube - Google Chrome", True),
    ("Mail - Google Chrome", "Hits - Google Chrome", False), ("", "Hits", False), ("Hits", "", False),
])
def test_chrome_adds_words_to_its_name(name, title, same):
    from munchi.words import same_title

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
    assert last(tube, "result")["text"] == "Playing coke studio number 2" and len(tabs_open(tube)) == 1


async def test_the_first_video_may_be_playing_already(tube):
    await tube.begin("play lofi")
    await tube.begin("play the first video")
    assert "already on" in last(tube, "result")["text"] and len(mine(tube)) == 1


async def test_opening_youtube_and_clicking_for_a_song_becomes_playing_it(tube):
    await tube.begin_calls("on the right side open another tab and play a YouTube song", [
        ("open_website", {"site": "youtube", "another": "yes"}), ("window", {"move": "right"}), ("operate", {"goal": "Play a YouTube song"})]).task
    assert last(tube, "result")["ok"] and "coke studio" in last(tube, "result")["text"] and tube.placed[-1] == (mine(tube)[0], "right")


async def test_reopens_a_tab_that_was_closed(desk):
    await desk.do("open github", ("open_website", {"site": "github"}))
    await desk.do("search tea", SEARCH("tea"))
    await desk.do("close github", ("window", {"move": "close", "name": "github"}))
    await desk.do("open it again", ("open_again", {}))
    assert tabs_open(desk) == ["Tea Google.Com", "Github.Com"]
    await desk.do("close github", ("window", {"move": "close", "name": "github"}))
    await desk.do("search milk", SEARCH("milk"))
    await desk.do("open the github page again", ("open_again", {"what": "the github page"}))
    assert tabs_open(desk) == ["Milk Google.Com", "Github.Com"]


def an_app(name):
    return type("App", (), {"get_name": lambda self: name, "get_id": lambda self: f"{name.lower()}.desktop"})()


@pytest.mark.parametrize("words,called,opens", [
    ("Open the Slack window", "Select", "Slack is open"), ("Open Slack", "Slack", "Slack is open"), ("open the select window", "Select", None),
])
async def test_the_spoken_name_counts_when_the_action_got_it_wrong(desk, monkeypatch, words, called, opens):
    from munchi.actions import apps

    monkeypatch.setattr(apps, "installed", lambda: [an_app("Slack"), an_app("Calculator")])

    async def up(ctx, app):
        return desk.desktop.add(app.get_name(), app.get_name().lower()).id

    monkeypatch.setattr(apps, "bring_up", up)
    await desk.do(words, ("open_app", {"name": called}))
    assert last(desk, "result")["ok"] is bool(opens) and (not opens or last(desk, "result")["text"] == opens)


@pytest.mark.parametrize("called", ["Cipher", "Safer"])
async def test_a_window_with_a_persons_name_is_their_chrome_profile(desk, monkeypatch, called):
    from munchi.actions import apps

    monkeypatch.setattr(apps, "installed", lambda: [an_app("Slack")])
    monkeypatch.setattr(web, "profiles", lambda: [WORK, Profile("P9", "Office", "Omar", "Office", "Omar Siddiqui")])
    await desk.do("open the Siddiqui window", ("open_app", {"name": called}))
    assert last(desk, "result")["text"] == "Your Office profile is open"
