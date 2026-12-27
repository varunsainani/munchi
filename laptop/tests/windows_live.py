"""Uses a real Windows desktop: opens programs, types, moves windows, works in Chrome. Run by hand or by GitHub, not by pytest."""

import asyncio
import os
import sys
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
            host.save_picture(PICTURES / f"{len(results):02} {name}.png", desk)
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


def chrome():
    return next((w for w in desk.windows() if w.id == CHROME["id"]), None)


@step("chrome: open a page and read it")
def _():
    before = {w.id for w in desk.windows()}
    launch("google-chrome", "--no-first-run", "--no-default-browser-check", "--new-window", "https://en.wikipedia.org/wiki/Lahore")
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
    launch("google-chrome", "https://example.com/")
    names, showing = wait(lambda: (t := screen.tab_names(chrome().pid, chrome().title)) and len(t[0]) == 2 and t, "a second tab")
    wait(lambda: "Example" in chrome().title, "example.com")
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
        for words in ("what is 25 times 16", "open notepad", "put it on the right side", "close it", "open wikipedia and look for Karachi", "open github in another tab", "close everything you opened",
                      "open the calculator", "switch to dark mode", "undo that", "take a screenshot", "write a note that the test ran"):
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


screen.EYES.close()
good = sum(ok for ok, _ in results)
print(f"\n{good} of {len(results)} parts are fine", flush=True)
sys.exit(good != len(results))
