"""Pressing things by name: the right one, never a dangerous one, and never a false 'done'."""

import httpx
import pytest
from test_memory import Desk
from test_runner import last, meta, munchi  # noqa: F401

from munchi import screen
from munchi.desktop import Window
from munchi.screen import Item, matching

ITEMS = [Item(kind, name, (10, 10 * i, 50, 20)) for i, (kind, name) in enumerate([
    ("button", "Compose"), ("link", "Inbox 12 unread"), ("link", "Sent"), ("tab", "Sound"), ("link", "Lofi music to study to"), ("link", "Lofi music for sleep"),
    ("field", "Search mail"), ("password", "Password"), ("button", "Send"), ("button", "Delete forever"), ("button", "Place your order"), ("link", "Sign out")])]


@pytest.mark.parametrize("said,found", [
    ("compose", ["Compose"]), ("the compose button", ["Compose"]), ("compos", ["Compose"]), ("inbox", ["Inbox 12 unread"]), ("sound tab", ["Sound"]),
    ("lofi music", ["Lofi music for sleep", "Lofi music to study to"]), ("send", ["Send"]), ("banana", []),
])
def test_finds_the_right_thing(said, found):
    assert sorted(i.name for i in matching(said, ITEMS)) == sorted(found)


def test_fields_are_only_found_as_fields():
    assert [i.name for i in matching("search", ITEMS, fields=True)] == ["Search mail"] and matching("search mail", ITEMS) == []


@pytest.fixture
def app(munchi, monkeypatch):  # noqa: F811
    """A pretend window whose text changes when something real is pressed."""
    desk = munchi.desktop = Desk()
    window = desk.add("Mail", "mail")
    state = {"items": list(ITEMS), "text": "Welcome to your mail", "pressed": [], "dead": False}
    desk.size = lambda: (1920, 1080)
    monkeypatch.setattr(screen, "look", lambda pid, title, size, whole=False: (state["items"], state["text"]))

    def press(item):
        state["pressed"].append(item.name)
        if not state["dead"]:
            state["text"] += f" {item.name}"
        return True

    monkeypatch.setattr(screen, "buttons", lambda pid, title: [])
    monkeypatch.setattr(screen, "picture", lambda: b"a picture")
    monkeypatch.setattr(screen, "press", press)
    monkeypatch.setattr(screen, "focus", lambda item: True)
    munchi.state, munchi.window = state, window
    return munchi


async def say(app, words):
    await app.begin(words)
    result = last(app, "result")
    return result["ok"], result["text"]


async def test_presses_and_reports(app):
    assert await say(app, "click compose") == (True, "Pressed Compose")
    assert app.state["pressed"] == ["Compose"]


@pytest.mark.parametrize("said", ["click delete forever", "press place your order", "click sign out"])
async def test_never_deletes_pays_or_signs_out(app, said):
    ok, text = await say(app, said)
    assert not ok and "I don't press" in text and app.state["pressed"] == []


async def test_a_dead_button_is_not_called_done(app):
    app.state["dead"] = True
    ok, text = await say(app, "click compose")
    assert not ok and "nothing seemed to happen" in text


async def test_stops_when_a_site_asks_for_a_human(app):
    app.state["text"] = "Please verify you are human to continue"
    ok, text = await say(app, "click compose")
    assert not ok and "That part is yours" in text and app.state["pressed"] == []


async def test_never_works_in_a_terminal(app):
    app.desktop.open[app.window.id] = Window(app.window.id, "bash", "gnome-terminal", 7)
    ok, text = await say(app, "click compose")
    assert not ok and "terminal" in text


@pytest.mark.parametrize("profile,fine", [("Work", True), ("campus.edu (Nadia)", True), ("campus.edu (Bilal)", False), ("", True)])
async def test_only_works_in_the_profiles_the_user_allowed(app, profile, fine):
    app.settings.values["HANDS_PROFILES"] = "Work | campus.edu (Nadia)"
    app.desktop.open[app.window.id] = Window(app.window.id, "Mail", "google-chrome google-chrome", 7)
    if profile:
        app.recent.add("site", "mail", app.window.id, profile=profile)
    ok, text = await say(app, "click compose")
    assert ok is fine and bool(app.state["pressed"]) is fine


def brain_says(app, *rounds):
    """The brain's answers, one list of moves per question."""
    answers, asked = list(rounds), []

    def answer(request: httpx.Request):
        asked.append(request.content.decode())
        calls = answers.pop(0) if answers else [("finished", {"result": "Done"})]
        return httpx.Response(200, json={"steps": [{"type": "function_call", "name": n, "arguments": a} for n, a in calls]})

    app.settings.values |= {"GEMINI_API_KEY": "a", "GEMINI_MODELS": "one"}
    app.brain.client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return asked


async def test_a_longer_task_goes_step_by_step(app):
    asked = brain_says(app, [("operate", {"goal": "open my inbox and then the sound tab"})], [("press", {"number": 1}), ("press", {"number": 3})],
                       [("finished", {"result": "Your inbox is open"})])
    ok, text = await say(app, "please sort out my inbox for me and then the sound tab")
    assert ok and "Your inbox is open" in text and app.state["pressed"] == ["Inbox 12 unread", "Sound"]
    assert "the screen changed" in asked[2]


async def test_a_task_may_not_send_unless_asked(app):
    brain_says(app, [("operate", {"goal": "look at my inbox"})], [("press", {"number": 8})])
    ok, text = await say(app, "have a careful look around my inbox please")
    assert not ok and "didn't ask me to send" in text and app.state["pressed"] == []


async def test_a_task_never_touches_a_password(app):
    brain_says(app, [("operate", {"goal": "sign in"})], [("write", {"number": 7, "words": "1234"})])
    ok, text = await say(app, "get me into this website somehow please")
    assert not ok and "passwords" in text


async def test_the_second_half_of_a_request_is_not_forgotten(app, monkeypatch):
    async def bring_up(ctx, found):
        return app.window.id

    from munchi.actions import apps

    monkeypatch.setattr(apps, "bring_up", bring_up)
    monkeypatch.setattr(apps, "find_app", lambda ctx, name: _calculator())
    brain_says(app, [("open_app", {"name": "calculator"})], [("operate", {"goal": "work out 45 times 12"})], [("finished", {"result": "45 times 12 is 540"})])
    ok, text = await say(app, "get the calculator up and work out 45 times 12 for the class")
    assert ok and text == "Calculator is open. 45 times 12 is 540"


async def _calculator():
    return type("App", (), {"get_name": lambda self: "Calculator", "get_id": lambda self: "calculator.desktop"})()


async def test_a_press_that_finishes_the_task_ends_it(app):
    brain_says(app, [("operate", {"goal": "open the first thing"})], [("press", {"number": 0, "last": "yes"})], [("give_up", {"reason": "should not be asked again"})])
    ok, text = await say(app, "open the first thing in here and be done")
    assert ok and app.state["pressed"] == [ITEMS[0].name] and ITEMS[0].name in text


@pytest.mark.parametrize("button,fine", [("Work", True), ("Nadia", True), ("Bilal", False), ("Bookmarks", True)])
async def test_knows_whose_chrome_window_it_is_from_the_window_itself(app, monkeypatch, button, fine):
    from munchi.actions import hands
    from munchi.profiles import Profile

    app.settings.values["HANDS_PROFILES"] = "Work | campus.edu (Nadia)"
    monkeypatch.setattr(hands, "profiles", lambda: [Profile("1", "Work", "Omar", "Work"), Profile("2", "campus.edu", "Nadia", "campus.edu (Nadia)"), Profile("3", "campus.edu", "Bilal", "campus.edu (Bilal)")])
    monkeypatch.setattr(screen, "buttons", lambda pid, title: ["Back", "Reload", button])
    app.desktop.open[app.window.id] = Window(app.window.id, "Mail", "google-chrome google-chrome", 7)
    ok, text = await say(app, "click compose")
    assert ok is fine and bool(app.state["pressed"]) is fine


@pytest.mark.parametrize("where", ["google-chrome google-chrome", "gnome-terminal gnome-terminal", "code code"])
async def test_sees_every_window_whoever_opened_it(app, where):
    app.desktop.open[app.window.id] = Window(app.window.id, "Something", where, 7)
    asked = brain_says(app, [("read_screen", {"question": "what is on the screen"})], [("say", {"words": "Your mail is open. There are 12 unread."})])
    ok, text = await say(app, "Munchi what do you see on the screen, tell me")
    assert ok and text == "Your mail is open." and '"image"' in asked[1] and "Something" in asked[1] and "Welcome to your mail" not in asked[1]

    asked = brain_says(app, [("read_screen", {"question": "what does this page say about mail"})], [("say", {"words": "Welcome."})])
    await say(app, "Munchi what does this page say about mail then")
    assert "Welcome to your mail" in asked[1], "a question about a page needs its words"


async def test_no_picture_if_the_user_does_not_want_one(app):
    app.settings.values["SEE_SCREEN"] = "no"
    asked = brain_says(app, [("read_screen", {"question": "what is on the screen"})], [("say", {"words": "Your mail."})])
    await say(app, "Munchi what do you see on the screen, tell me")
    assert '"image"' not in asked[1]


async def test_the_brain_knows_the_windows(app):
    app.desktop.add("Karachi weather", "google-chrome google-chrome")
    app.recent.add("site", "google search", app.desktop.front, url="https://www.google.com", place="left")
    asked = brain_says(app, [("answer", {"words": "ok"})])
    await say(app, "Munchi please do something clever with that one")
    seen = asked[0]
    assert "Karachi weather" in seen and "opened by Munchi, on the left, in front" in seen and "the user's own" in seen


async def test_the_first_video_is_not_the_name_of_a_button(app):
    brain_says(app, [("press", {"number": 1, "last": "yes"})])
    ok, text = await say(app, "Munchi please play the first video for me now")
    assert ok and app.state["pressed"] == [ITEMS[1].name]


async def test_uses_the_page_it_opened_when_a_terminal_is_in_front(app):
    app.recent.add("site", "mail", app.window.id, url="https://mail.example")
    terminal = app.desktop.add("work", "gnome-terminal")
    app.desktop.activate = lambda wid: setattr(app.desktop, "front", wid)
    assert app.desktop.front == terminal.id
    ok, _ = await say(app, "click compose")
    assert ok and app.desktop.front == app.window.id
