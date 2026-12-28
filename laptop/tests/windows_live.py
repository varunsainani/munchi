"""Uses a real Windows desktop: opens programs, types, moves windows, works in Chrome. Run by hand or by GitHub, not by pytest."""

import asyncio
import http.server
import os
import re
import sys
import threading
import time
import traceback
from pathlib import Path

os.environ.setdefault("MUNCHI_CONFIG", str(Path(os.environ["TEMP"]) / "munchi-config"))
os.environ.setdefault("MUNCHI_DATA", str(Path(os.environ["TEMP"]) / "munchi-data"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from munchi import config, host, screen  # noqa: E402
from munchi.desktop import Desktop, launch  # noqa: E402

PICTURES = Path(os.environ.get("PICTURES", "pictures"))
PICTURES.mkdir(exist_ok=True)
desk, results = Desktop(), []


def step(name):
    def wrap(work):
        began = time.monotonic()
        try:
            said = work()
            results.append((True, name))
            print(f"ok    {name}: {said} ({time.monotonic() - began:.1f}s)", flush=True)
        except Exception as error:  # noqa: BLE001
            results.append((False, name))
            print(f"WRONG {name}: {type(error).__name__}: {error}", flush=True)
            traceback.print_exc(limit=3)
        try:
            host.save_picture(PICTURES / f"{len(results):02} {re.sub(r'[^a-z0-9 ]', '', name)}.png", desk)
        except OSError as error:
            print("      no picture:", error)
    return wrap


def wait(check, what, seconds=20):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if found := check():
            return found
        time.sleep(0.15)
    raise TimeoutError(what)


@step("the desktop")
def _():
    return desk.size(), desk.workarea(), desk.monitors(), [w.title[:30] for w in desk.windows()]


@step("installed apps")
def _():
    apps = host.installed()
    assert len(apps) > 10
    return len(apps), sorted(a.name for a in apps)[:60]


@step("the app list both ways")
def _():
    from munchi.actions.apps import app_scores
    from munchi.windows import host as own

    direct, files = own._start_menu(), own._shortcuts()
    assert len(direct) > 30 and len(files) > 10, (len(direct), len(files))
    assert app_scores("the calculator app")[0][1].name == "Calculator" and app_scores("file explorer")[0][1].name == "File Explorer"
    return f"{len(direct)} from Windows, {len(files)} from the shortcuts"


@step("the report")
def _():
    from munchi import report

    words = report.text()
    assert "Notepad" in words and "Apps it can open" in words
    return report.save(), len(words)


@step("notepad: open, write, read back, move")
def _():
    launch("notepad.exe")
    pad = wait(lambda: next((w for w in desk.windows() if "notepad" in w.app), None), "notepad")
    desk.activate(pad.id)
    wait(lambda: (a := desk.active()) and a.id == pad.id, "notepad in front")
    time.sleep(1)
    kept = desk.keep_copied()
    desk.type("Hello from Munchi, سلام\nline two")
    time.sleep(0.5)
    desk.keys("ctrl+a", "ctrl+c")
    time.sleep(0.4)
    assert desk.copied().strip() == "Hello from Munchi, سلام\nline two", repr(desk.copied())
    desk.give_back(kept)
    desk.tile(pad.id, "left")
    time.sleep(0.6)
    box, area = desk.box(pad.id), desk.workarea()
    assert abs(box[0] - area[0]) < 12 and abs(box[2] - area[2] // 2) < 24, (box, area)
    items, words = screen.look(pad.pid, pad.title, desk.size())
    desk.maximise(pad.id)
    time.sleep(0.4)
    assert desk.box(pad.id)[2] >= area[2] - 20
    desk.minimise(pad.id)
    time.sleep(0.4)
    assert desk.hidden(pad.id)
    desk.activate(pad.id)
    wait(lambda: (a := desk.active()) and a.id == pad.id, "notepad back")
    desk.close(pad.id)
    time.sleep(1)
    front = desk.active()
    if front:  # it asks about saving
        items, _ = screen.look(front.pid, front.title, desk.size())
        if button := next((i for i in items if re.match(r"don.?t save", i.name, re.I)), None):
            screen.press(button)
    wait(lambda: pad.id not in {w.id for w in desk.windows()}, "notepad to close", 6)
    return box, [f"{i.kind} {i.name}"[:24] for i in items][:14]


@step("theme, wallpaper, battery, players, sound")
def _():
    was = host.is_dark()
    back = host.set_dark(not was)
    assert host.is_dark() is not was
    back()
    assert host.is_dark() is was
    try:
        sound = host.volume_now()
    except RuntimeError as error:
        sound = str(error)
    return len(host.wallpapers()), host.battery(), host.players(), sound, "light", host.brightness_now()


@step("a small picture of the screen")
def _():
    shot = host.picture()
    assert shot[:2] == b"\xff\xd8"
    return f"{len(shot) // 1024} KB"


CHROME = {}


class Page(http.server.BaseHTTPRequestHandler):
    """A page of our own, because public sites limit how often GitHub's machines may visit them."""

    def do_GET(self):  # noqa: N802
        text = "<p>Lahore is the capital of Punjab and its largest city. " + "People have lived here for a very long time. " * 45 + "</p>"
        page = f"<title>{self.path.strip('/') or 'Start'} - Test page</title><h1>Lahore</h1><a href='/history'>View history</a> <a href='/search'>Search</a>{text}"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(page.encode())

    def log_message(self, *_):
        pass


pages = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
threading.Thread(target=pages.serve_forever, daemon=True).start()
HERE = f"http://127.0.0.1:{pages.server_port}"


def chrome():
    return next((w for w in desk.windows() if w.id == CHROME["id"]), None)


@step("chrome: open a page and read it")
def _():
    before = {w.id for w in desk.windows()}
    launch("google-chrome", "--no-first-run", "--no-default-browser-check", "--new-window", f"{HERE}/Lahore")
    window = wait(lambda: next((w for w in desk.windows() if w.id not in before and "google-chrome" in w.app and "Lahore" in w.title), None), "the page", 40)
    CHROME["id"] = window.id
    desk.maximise(window.id)
    began = time.monotonic()
    items, words = wait(lambda: (seen := screen.look(chrome().pid, chrome().title, desk.size())) and len(seen[1]) > 1500 and seen, "words of the page", 25)
    took = time.monotonic() - began
    assert "Punjab" in words
    return window.title, f"{len(items)} things, {len(words)} letters after {took:.1f}s", [i.name for i in items][:8]


@step("chrome: tabs")
def _():
    desk.activate(chrome().id)
    launch("google-chrome", f"{HERE}/Second")
    names, showing = wait(lambda: (t := screen.tab_names(chrome().pid, chrome().title)) and len(t[0]) == 2 and t, "a second tab")
    wait(lambda: "Second" in chrome().title, "the second page")
    count, address, buttons = screen.EYES.ask(do="tabs", pid=chrome().pid, title=chrome().title).values()
    assert screen.tab_do(chrome().pid, chrome().title, 0, "show")
    wait(lambda: "Lahore" in chrome().title, "the first tab")
    assert screen.tab_do(chrome().pid, chrome().title, 1, "close")
    wait(lambda: len(screen.tab_names(chrome().pid, chrome().title)[0]) == 1, "one tab left")
    return names, showing, address, buttons[:12]


@step("chrome: press a link by name")
def _():
    items, _ = screen.look(chrome().pid, chrome().title, desk.size())
    link = screen.matching("history", items) or screen.matching("Punjab", items)
    assert link and screen.press(link[0]), [i.name for i in items][:30]
    return link[0].name


@step("whole commands")
def _():
    from munchi.browser import Browser
    from munchi.runner import Runner
    from munchi.store import Store

    desk.close(chrome().id)
    settings, events = config.load(), []
    settings.values["CHROME_PROFILE"] = "Person 1" if False else ""
    runner = Runner(settings, Store(":memory:"), desk, Browser(), events.append)
    said = []

    async def work():
        for words in ("what is 25 times 16", "open the calculator", "put it on the right side", "close it", "open wikipedia and look for Karachi", "open github in another tab", "close everything you opened",
                      "open notepad", "switch to dark mode", "undo that", "take a screenshot", "write a note that the test ran"):
            began = time.monotonic()
            job = runner.begin(words)
            if job:
                await asyncio.wait([job], timeout=45)
            last = next((e for e in reversed(events) if e["t"] in ("result", "ask")), {})
            said.append((bool(last.get("ok")), f"{words} -> {last.get('text') or last.get('q')} ({time.monotonic() - began:.1f}s)"))
            print("     ", "ok " if last.get("ok") else "NO ", said[-1][1], flush=True)
            host.save_picture(PICTURES / f"command {len(said):02}.png", desk)

    asyncio.run(work())
    good = sum(ok for ok, _ in said)
    assert good == len(said), f"{good} of {len(said)}"
    return f"{good} of {len(said)}"


@step("code in VS Code")
def _():
    """Only the words of the brain are given here. The files, VS Code and Chrome are real."""
    from munchi.browser import Browser
    from munchi.runner import Runner
    from munchi.store import Store

    if host.editor()[0] != "VS Code":
        raise RuntimeError(f"VS Code isn't here, only {host.editor()[0]}")
    events, answers = [], ["print('hello')\n", "print('hello')\nprint('bye')\n", "<title>Tea</title><h1>Tea shop</h1>\n"]
    runner = Runner(config.load(), Store(":memory:"), desk, Browser(), events.append)

    async def write(task, file, old="", on_text=lambda text: None):
        await asyncio.sleep(1)
        return answers.pop(0)

    runner.brain.code = write
    said = []

    async def work():
        for words, call, front in (
            ("write a program that says hello", ("write_code", {"task": "say hello", "file": "hello.py"}), "hello.py"), ("also say bye", ("change_code", {"change": "say bye"}), "hello.py"), ("undo that", ("undo_last", {}), "hello.py"),
            ("write a page about tea", ("write_code", {"task": "tea", "file": "tea.html"}), "tea.html"), ("show it in Chrome", ("run_code", {}), "tea"), ("open a new VS Code window", ("open_app", {"name": "VS Code"}), "visual studio code"),
        ):
            began = time.monotonic()
            await asyncio.wait([runner.begin_calls(words, [call]).task], timeout=60)
            last = next((e for e in reversed(events) if e["t"] == "result"), {})
            took = time.monotonic() - began
            await asyncio.sleep(1)
            title = desk.active().title if desk.active() else ""
            said.append(bool(last.get("ok")) and front in title.lower())
            print("     ", "ok " if said[-1] else "NO ", f"{words} -> {last.get('text')} ({took:.1f}s), in front: {title}", flush=True)
            host.save_picture(PICTURES / f"code {len(said)}.png", desk)

    asyncio.run(work())
    assert all(said), f"{sum(said)} of {len(said)}"
    return f"{len(said)} of {len(said)}"


@step("the start window")
def _():
    import subprocess

    code = """
import sys, time
from pathlib import Path
from PySide6.QtCore import QTimer
from munchi import config, host
from munchi.__main__ import pair_link
from munchi.bar import Bar
from munchi.desktop import Desktop
from PySide6.QtWidgets import QLabel
from munchi.update import Newer
from munchi.windows.home import Home
settings = config.load()
bar = Bar()
home = Home(settings, lambda: pair_link(settings), bar.leave)
home.bring()
where, desk = Path(sys.argv[1]), Desktop()
QTimer.singleShot(1200, lambda: host.save_picture(where / "home 1.png", desk))
QTimer.singleShot(1500, lambda: (home.tell({"t": "phone", "on": True, "via": "internet"}), home.tell({"t": "model", "part": 0.42})))
QTimer.singleShot(2400, lambda: host.save_picture(where / "home 2.png", desk))
def everything():
    home._looked(Newer("9.9.9", 1, "x"), "")
    home._save_report()
def cut():
    host.save_picture(where / "home 3.png", desk)
    short = [label.text()[:40] for label in home.findChildren(QLabel) if label.isVisible() and label.wordWrap() and label.height() < label.heightForWidth(label.width())]
    print("cut off:", short, "size:", home.width(), home.height(), flush=True)
QTimer.singleShot(2800, everything)
QTimer.singleShot(5200, cut)
QTimer.singleShot(5600, bar.leave)
sys.exit(bar.run([]))
"""
    done = subprocess.run([sys.executable, "-c", code, str(PICTURES)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-1500:]
    assert "cut off: []" in done.stdout, done.stdout[-600:]
    return done.stdout.strip()


@step("the bar")
def _():
    import subprocess

    code = """
import threading, time, sys
from pathlib import Path
from munchi.bar import Bar
from munchi import host
from munchi.desktop import Desktop
def play():
    time.sleep(1)
    show = [({"t": "state", "s": "listening"}, {"t": "partial", "text": "Open Wikipedia and look for Lahore"}),
            ({"t": "state", "s": "thinking", "heard": "Open Wikipedia and look for Lahore", "j": 1}, {"t": "step", "n": 1, "text": "Find Lahore on Wikipedia", "state": "run", "j": 1}),
            ({"t": "ask", "id": 1, "q": "To Nadia Khan, by Slack: \u201cI am late\u201d Shall I send this?", "options": ["Yes, send it", "No, don't send it"], "j": 1},),
            ({"t": "ask_done", "id": 1, "j": 1}, {"t": "result", "ok": True, "text": "Here is Lahore on Wikipedia", "secs": 1.8, "j": 1})]
    for n, events in enumerate(show):
        for event in events: bar.post(event)
        time.sleep(1.2)
        host.save_picture(Path(sys.argv[1]) / f"bar {n + 1}.png", Desktop())
    bar.leave()
bar = Bar(lambda: threading.Thread(target=play, daemon=True).start())
sys.exit(bar.run([]))
"""
    done = subprocess.run([sys.executable, "-c", code, str(PICTURES)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-1500:]
    return "shown four times"


screen.EYES.close()
good = sum(ok for ok, _ in results)
print(f"\n{good} of {len(results)} parts are fine", flush=True)
sys.exit(good != len(results))
