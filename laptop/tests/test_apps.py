"""Opening apps: the right one, a new window when a new one was asked for, and never a claim that isn't true."""

import itertools
import sys

import pytest

from munchi import host
from munchi.actions import apps
from munchi.actions.apps import WANTS_NEW, app_scores, apps_line, plain_name
from munchi.rules import read
from munchi.runner import as_meant
from test_memory import Desk
from test_runner import last, munchi  # noqa: F401

WINDOWS_LAPTOP = ["Access", "Calculator", "Excel", "File Explorer", "Google Chrome", "Microsoft Edge", "Notepad", "PowerPoint", "Visual Studio Code", "Word", "WordPad"]
UBUNTU_LAPTOP = ["Calculator", "Files", "LibreOffice", "LibreOffice Calc", "LibreOffice Impress", "LibreOffice Writer", "Slack", "Terminal", "Text Editor", "Visual Studio Code"]


class App:
    file = ""

    def __init__(self, name):
        self.name = name

    def get_name(self):
        return self.name

    def get_id(self):
        return self.name


@pytest.fixture
def laptop(munchi, monkeypatch):  # noqa: F811
    """A pretend desktop with pretend apps. `behaves` says what an app does when it is started."""
    desk = munchi.desktop = Desk()
    munchi.started, munchi.behaves, munchi.framed = [], {}, {}
    desk.framed = lambda wid: munchi.framed.get(wid, True)
    desk.answers = lambda wid: True
    desk.activate = lambda wid: setattr(desk, "front", wid)

    def start(app, new=False):
        munchi.started.append((app.name, new))
        return munchi.behaves.get(app.name, lambda: desk.add(app.name, app.name.lower()) and new)()

    monkeypatch.setattr(host, "start_app", start)
    monkeypatch.setattr(host, "windows_of", lambda windows, app: [w for w in windows if w.app == app.name.lower()])
    monkeypatch.setattr(host, "CHROME_APPS", ("Google Chrome",))

    def has(*names):
        monkeypatch.setattr(apps, "installed", lambda: [App(name) for name in names])

    munchi.has = has
    has(*UBUNTU_LAPTOP)
    return munchi


async def do(laptop, words, *calls):
    await laptop.begin_calls(words, list(calls)).task
    return last(laptop, "result")["text"]


@pytest.mark.parametrize("said", ["Word", "Microsoft Word", "MS Word", "the Word app", "microsoft word 2016"])
@pytest.mark.parametrize("there", ["Word", "Word 2016", "Microsoft Word 2010", "Microsoft Office Word"])
def test_word_by_all_its_names(monkeypatch, said, there):
    monkeypatch.setattr(apps, "installed", lambda: [App("WordPad"), App("Notepad"), App(there)])
    monkeypatch.setattr(apps, "NICKNAMES", {})
    score, app = app_scores(said)[0]
    assert app.name == there and score >= 78


@pytest.mark.parametrize("said,opens", [
    ("LibreOffice Writer", "Word"), ("libreoffice impress", "PowerPoint"), ("Microsoft PowerPoint", "PowerPoint"), ("power point", "PowerPoint"), ("LibreOffice Calc", "Excel"), ("VS Code", "Visual Studio Code"), ("text editor", "Notepad"),
])
async def test_on_a_windows_laptop(laptop, monkeypatch, said, opens):
    laptop.has(*WINDOWS_LAPTOP)
    monkeypatch.setattr(apps, "NICKNAMES", {"vs code": "visual studio code"})
    assert await do(laptop, f"open {said}", ("open_app", {"name": said})) == f"{opens} is open"


@pytest.mark.parametrize("said,opens", [("Word", "LibreOffice Writer"), ("Microsoft PowerPoint", "LibreOffice Impress"), ("MS Excel", "LibreOffice Calc"), ("notepad", "Text Editor")])
async def test_on_a_laptop_without_office(laptop, monkeypatch, said, opens):
    monkeypatch.setattr(apps, "NICKNAMES", {})
    assert await do(laptop, f"open {said}", ("open_app", {"name": said})) == f"{opens} is open"


async def test_says_what_is_missing(laptop):
    laptop.has("Notepad", "Calculator")
    assert await do(laptop, "open Word", ("open_app", {"name": "Word"})) == "I can't find Word on this laptop."


async def test_an_open_app_comes_forward_and_says_so(laptop):
    old = laptop.desktop.add("finished.pptx", "libreoffice impress")
    laptop.desktop.add("Slack", "slack")
    assert await do(laptop, "open impress", ("open_app", {"name": "LibreOffice Impress"})) == "LibreOffice Impress was already open, so I brought it forward"
    assert laptop.started == [] and laptop.desktop.active().id == old.id


# The sentences of 28 December, with what the brain answered to them.
@pytest.mark.parametrize("words,call", [
    ("Open the new window.", ("open_app", {"name": "libreoffice-impress"})),
    ("I want you open a new window blank window.", ("shortcut", {"what": "new_tab"})),
    ("Open the LibreOffice. Blank window.", ("open_app", {"name": "libreoffice-impress"})),
    ("Open a new LibreOffice window", ("open_app", {"name": "LibreOffice", "new": "yes"})),
])
async def test_a_new_window_is_a_new_window(laptop, words, call):
    old = laptop.desktop.add("finished.pptx", "libreoffice impress")
    assert await do(laptop, words, call) == "A new LibreOffice Impress window is open"
    assert laptop.started == [("LibreOffice Impress", True)] and len(laptop.desktop.open) == 2 and laptop.desktop.active().id != old.id


async def test_a_tip_in_front_doesnt_hide_the_app(laptop):
    laptop.desktop.add("Files", "files", pid=3)
    laptop.desktop.add("Untitled 1", "libreoffice calc", pid=9)
    laptop.desktop.add("Tip of the Day", "soffice", pid=9)
    assert await do(laptop, "open the new window", ("open_app", {"name": "this", "new": "yes"})) == "A new LibreOffice Calc window is open"


async def test_a_blank_libreoffice_is_a_text_if_nothing_is_open(laptop):
    assert await do(laptop, "open a blank LibreOffice", ("open_app", {"name": "LibreOffice"})) == "A new LibreOffice Writer window is open"


async def test_an_app_with_only_one_window_is_not_called_new(laptop, monkeypatch):
    old = laptop.desktop.add("Slack", "slack")
    laptop.behaves["Slack"] = lambda: False
    ticks = itertools.count()
    monkeypatch.setattr(apps.time, "monotonic", lambda: next(ticks) * 0.5)
    text = await do(laptop, "open a new Slack window", ("open_app", {"name": "Slack", "new": "yes"}))
    assert text == "Slack opened no second window. The one that was open is in front." and not last(laptop, "result")["ok"] and laptop.desktop.active().id == old.id


@pytest.mark.parametrize("own_window", [True, False])
@pytest.mark.parametrize("open_already", [True, False])
async def test_a_new_sheet_in_excel_comes_with_a_key(laptop, monkeypatch, open_already, own_window):
    laptop.has(*WINDOWS_LAPTOP)
    monkeypatch.setattr(App, "file", property(lambda self: "excel" if self.name == "Excel" else ""), raising=False)
    monkeypatch.setattr(host, "NEW_BY_KEYS", {"excel": "ctrl+n"})
    desk = laptop.desktop

    def keys(which):
        assert which == "ctrl+n" and desk.active().app == "excel"
        if not own_window:
            desk.close(desk.active().id)
        desk.add("Book1 - Excel", "excel")

    desk.keys = keys
    if open_already:
        desk.add("Excel", "excel")
    assert await do(laptop, "open a new Excel sheet", ("open_app", {"name": "Excel"})) == "A new Excel window is open"
    assert desk.active().title == "Book1 - Excel" and len(laptop.started) == (not open_already)


async def test_the_picture_at_the_start_is_not_the_window(laptop):
    """Word shows a picture without a frame first. It goes away, and then the real window comes."""
    laptop.has(*WINDOWS_LAPTOP)
    desk, looks = laptop.desktop, itertools.count()
    real_windows = desk.windows

    def windows():
        if laptop.started and next(looks) == 8:
            desk.close(picture[0].id)
            desk.add("Document1 - Word", "word")
        return real_windows()

    picture = []

    def start():
        picture.append(desk.add("Word", "word"))
        laptop.framed[picture[0].id] = False
        return True

    laptop.behaves["Word"] = start
    monkey = pytest.MonkeyPatch()
    monkey.setattr(desk, "windows", windows)
    try:
        assert await do(laptop, "open Word", ("open_app", {"name": "Word"})) == "Word is open"
    finally:
        monkey.undo()
    assert laptop.recent.last("app").window == desk.active().id != picture[0].id and desk.active().title == "Document1 - Word"


@pytest.mark.parametrize("words,new", [
    ("open a new window", True), ("open the blank document", True), ("open another terminal", True), ("make a new presentation", True), ("blank window", True), ("a second Word document", True), ("open a new VS Code", True),
    ("open a new tab", False), ("open Word", False), ("open the window", False), ("what is new today", False), ("open the news page", False), ("open another tab in this window", False),
])
def test_when_somebody_wants_a_new_one(words, new):
    assert bool(WANTS_NEW.search(words)) is new


def test_a_new_tab_stays_a_tab():
    tab = [("shortcut", {"what": "new_tab"})]
    assert as_meant(tab, "open a new tab in this window") == tab and as_meant(tab, "open a new page tab") == tab
    several = [("open_app", {"name": "Slack"}), ("open_app", {"name": "Files"})]
    assert as_meant(several, "open Slack and a new window of files") == several


@pytest.mark.parametrize("words,name", [
    ("open a new window", "this"), ("open the new window", "this"), ("open a new blank window", "this"), ("open another terminal", "terminal"), ("open a blank document", "word"), ("open a new presentation", "powerpoint"),
    ("open a new spreadsheet", "excel"), ("open new word document", "word"), ("open a new document in word", "word"), ("open a new libreoffice window", "libreoffice"), ("open a new chrome window", "chrome"),
])
def test_new_windows_without_the_internet(words, name):
    assert read(words, []) == [("open_app", {"name": name, "new": "yes"})]


def test_other_new_things_are_not_apps():
    assert read("open a new tab", []) == [("shortcut", {"what": "new_tab"})]
    for words in ("open the new video", "open a new youtube tab", "open the last message"):
        assert all("new" not in args for _, args in read(words, []) or [])


def test_the_brain_knows_word_even_with_many_apps(monkeypatch):
    monkeypatch.setattr(apps, "installed", lambda: [App(f"Accessory number {n}") for n in range(300)] + [App("Word"), App("PowerPoint"), App("Visual Studio Code"), App("Python 3.12 Manuals")])
    line = apps_line()
    assert all(name in line for name in ("Word;", "PowerPoint;", "Visual Studio Code;")) and "Manuals" not in line and len(line) < 2000


def test_names_without_the_makers_name():
    assert [plain_name(n) for n in ("Microsoft Edge", "Excel 2019", "MS Word", "Visual Studio Code", "Notepad++", "Microsoft 365")] == ["edge", "excel", "word", "visual studio code", "notepad++", "365"]


@pytest.mark.skipif(sys.platform != "linux", reason="Ubuntu's own list of apps")
def test_impress_is_not_calc():
    from munchi.desktop import Window

    class Entry(App):
        def __init__(self, name, wm):
            super().__init__(name)
            self.wm = wm

        def get_id(self):
            return f"{self.wm}.desktop"

        def get_startup_wm_class(self):
            return self.wm

        def get_executable(self):
            return "libreoffice"

    window = Window(1, "finished.pptx - LibreOffice Impress", "libreoffice libreoffice-impress", 5)
    from munchi.ubuntu.host import windows_of

    assert windows_of([window], Entry("LibreOffice Impress", "libreoffice-impress")) == [window] and windows_of([window], Entry("LibreOffice Calc", "libreoffice-calc")) == []
