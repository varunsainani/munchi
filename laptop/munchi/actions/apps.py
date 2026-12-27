"""Opening apps, arranging windows, typing and shortcuts."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio  # noqa: E402
from rapidfuzz import fuzz  # noqa: E402

from .. import screen
from ..desktop import launch
from ..recent import CHROME_THING, IT, PAGES
from .core import Failed, action, choice, text
from .pages import close_page, close_window, is_users_own, show_tab

NICKNAMES = {
    "chrome": "google chrome", "browser": "google chrome", "vs code": "visual studio code", "vscode": "visual studio code",
    "code": "visual studio code", "file manager": "files", "word": "libreoffice writer", "writer": "libreoffice writer",
    "excel": "libreoffice calc", "powerpoint": "libreoffice impress", "calc": "libreoffice calc", "notepad": "text editor",
    "editor": "text editor", "command line": "terminal",
}


def installed() -> list[Gio.DesktopAppInfo]:
    return [a for a in Gio.AppInfo.get_all() if a.should_show()]


def app_scores(said: str) -> list[tuple[float, Gio.DesktopAppInfo]]:
    said = re.sub(r"\b(the|my|app|application|program)\b", " ", said.lower()).strip()
    said = NICKNAMES.get(said, re.sub(r"\s+", " ", said))
    scored = []
    for app in installed():
        name = app.get_name().lower()
        if name == said:
            score = 100.0
        elif said in name.split() or name in said.split():
            score = 92.0
        else:
            score = fuzz.ratio(said, name)
        scored.append((score, app))
    return sorted(scored, key=lambda row: -row[0])


def app_names() -> list[str]:
    return list(dict.fromkeys(app.get_name() for app in installed()))


def named_in(words: str) -> Gio.DesktopAppInfo | None:
    """The app whose whole name was spoken, if there is exactly one."""
    words = f" {re.sub(r'[^a-z0-9 ]', ' ', words.lower())} "
    found = {app.get_name(): app for app in installed() if len(app.get_name()) > 3 and f" {app.get_name().lower()} " in words}
    return next(iter(found.values())) if len(found) == 1 else None


async def find_app(ctx, said: str) -> Gio.DesktopAppInfo:
    ranked = app_scores(said)
    best = [row for row in ranked if row[0] >= 78]
    if not best and (meant := named_in(ctx.said)):  # the action got the name wrong, but the words had it right
        return meant
    if not best:
        raise Failed(f"I can't find an app called {said}.")
    top = [row for row in best if row[0] >= best[0][0] - 3]
    names = list(dict.fromkeys(app.get_name() for _, app in top))
    if best[0][0] < 100 and len(names) > 1:
        picked = await ctx.ask(f"Which {said}?", names[:5])
        return next(app for _, app in top if app.get_name() == names[picked])
    return best[0][1]


def windows_of(ctx, app: Gio.DesktopAppInfo) -> list:
    marks = {(app.get_startup_wm_class() or "").lower(), Path(app.get_id() or "").stem.lower(),
             Path(app.get_executable() or "").name.lower(), app.get_name().lower()} - {"", "env", "flatpak", "snap", "sh", "bash"}
    return [w for w in ctx.desktop.windows() if any(m in w.app.split() or m == w.app for m in marks)]


# These reopen the user's last files, so typing would land in them. Always start with a blank page instead.
CHROME = ("google-chrome.desktop", "com.google.Chrome.desktop")
BLANK_PAGE = {"org.gnome.TextEditor.desktop": ("gnome-text-editor", "--standalone")}


async def bring_up(ctx, app: Gio.DesktopAppInfo) -> int:
    """Opens the app, or brings it forward if it is already open. Returns its window."""
    blank = BLANK_PAGE.get(app.get_id())
    open_now = [] if blank else windows_of(ctx, app)
    if open_now:
        ctx.desktop.activate(open_now[0].id)
        await ctx.wait_until(lambda: (a := ctx.desktop.active()) and a.id == open_now[0].id, app.get_name(), 5)
        return open_now[0].id
    before = {w.id for w in ctx.desktop.windows()}
    launch(*(blank or ("gio", "launch", app.get_filename())))
    fresh = lambda: [w for w in windows_of(ctx, app) if w.id not in before] or [w for w in ctx.desktop.windows() if w.id not in before]  # noqa: E731
    await ctx.wait_until(fresh, f"{app.get_name()} to open", 40)
    fresh = fresh()
    ctx.desktop.activate(fresh[0].id)
    await ctx.settle(fresh[0].id, app.get_name())
    return fresh[0].id


@action("Open an app on the laptop, such as Files, Calculator or VS Code. Not for websites.", name=text("the app name"))
async def open_app(ctx, name: str) -> str:
    if not any(score >= 78 for score, _ in app_scores(name)[:1]) and not named_in(ctx.said):
        from .web import open_chrome_profile, profile_in  # "the cipher window" is a Chrome profile, not an app

        if profile := profile_in(name) or profile_in(ctx.said):
            return await open_chrome_profile(ctx, profile)
    app = await find_app(ctx, name)
    async with ctx.step(f"Open {app.get_name()}"):
        if app.get_id() in CHROME:  # never the user's own window, that one is theirs
            from .web import open_blank

            return "Chrome is in front" if await open_blank(ctx) else "Chrome is open"
        before = ctx.open_windows()
        window = await bring_up(ctx, app)
        ctx.recent.add("app", app.get_name(), window, was_open=window in before)
    return f"{app.get_name()} is open"


async def pick_window(ctx, name: str):
    if not name and (last := ctx.recent.last(windows=ctx.open_windows())):
        name = "it"  # what Munchi opened last is meant, not whatever the user has in front
    if not name or name.lower() in ("this", "window", "this window", "the window", "current window"):
        window = ctx.desktop.active()
        if not window:
            raise Failed("No window is open.")
        return window, "Window", None
    open_now = ctx.desktop.windows()
    # First what Munchi opened itself: "it", "the music", "the piano one".
    known = ctx.recent.window_for(name, {w.id for w in open_now})
    if known:
        return next(w for w in open_now if w.id == known.window), known.name[:40], known
    if re.fullmatch(IT, name.lower()):
        raise Failed("I'm not sure which window you mean. Say its name.")
    matches = [
        w for w in open_now
        if max(fuzz.partial_ratio(name.lower(), w.app), fuzz.partial_ratio(name.lower(), w.title.lower())) >= 85
    ]
    if not matches and (ranked := app_scores(name)) and ranked[0][0] >= 78:
        matches = windows_of(ctx, ranked[0][1])
    if not matches:
        raise Failed(f"{name.capitalize()} isn't open.")
    return matches[0], name[:1].upper() + name[1:], None


MOVES = ("close", "focus", "minimise", "maximise", "left", "right")


@action(
    "Close, focus (switch to), minimise or maximise a window or one tab, or place it on the left or right half of the screen.",
    move=choice(*MOVES), name=text("the app, website or window name. 'it' for the last thing Munchi opened, also when they say that tab or that Chrome tab. 'this window' for the one in front", optional=True),
)
async def window(ctx, move: str, name: str = "") -> str:
    target, label, page = await pick_window(ctx, name)
    desk = ctx.desktop
    whole = bool(re.search(r"\bwindow\b|\bprofile\b", name, re.I)) or not page or page.kind not in PAGES
    others = [t for t in ctx.recent.pages_in(target.id) if t is not page]
    async with ctx.step(f"{label}: {move}"):
        if move == "close":
            if is_users_own(target):
                ours = bool(page or others)
                if ours and await (close_window(ctx, target.id) if whole else close_page(ctx, page)):
                    return f"{label} is closed"
                return await close_the_users(ctx, target)
            desk.close(target.id)
            try:
                await ctx.wait_until(lambda: target.id not in {w.id for w in desk.windows()}, f"{label} to close", 6)
            except Failed:
                raise Failed(f"{label} is asking something before it closes. Have a look.") from None
        elif move == "minimise":
            desk.minimise(target.id)
        else:
            if page and others and not whole and move in ("left", "right") and not re.fullmatch(rf"{IT}|{CHROME_THING}|", re.sub(r"^(?:that|this|the)\s+", "", name.lower().strip())):
                from .web import own_window  # one of several tabs, so it needs a window of its own to stand on a side

                target = await own_window(ctx, page)
            if not (page and page.kind in PAGES and await show_tab(ctx, page)):
                desk.activate(target.id)
            if move == "maximise":
                desk.maximise(target.id)
            elif move in ("left", "right"):
                desk.tile(target.id, move)
                if page and page.details.pop("beside", None):  # opened next to another page, so show both
                    rest = {t.window for t in ctx.recent.things if t.kind in PAGES and t.window != target.id} & ctx.open_windows()
                    if len(rest) == 1:
                        other = "right" if move == "left" else "left"
                        desk.tile(next(iter(rest)), other)
                        for thing in ctx.recent.pages_in(next(iter(rest))):
                            thing.details["place"] = other
                        desk.activate(target.id)
            for thing in ctx.recent.things:
                if thing.window == target.id and move in ("left", "right", "maximise"):
                    thing.details["place"] = move
    return {"close": f"{label} is closed", "focus": f"{label} is in front", "minimise": f"{label} is minimised",
            "maximise": f"{label} fills the screen"}.get(move, f"{label} is on the {move}")


async def close_the_users(ctx, target) -> str:
    """The user's own Chrome window. Closing it could take many tabs along, so they decide."""
    tabs, _ = await asyncio.to_thread(screen.tabs, target.pid, target.title)
    title = re.sub(r"\s+[-–]\s+Google Chrome$", "", target.title)[:36]
    many = f"with {tabs} tabs" if tabs > 1 else "of yours"
    picked = await ctx.ask(f"“{title}” is a window {many}. Close it?", ["Only this tab", "The whole window", "Leave it"])
    if picked == 2:
        raise Failed("Okay, I left it open.")
    if picked == 1:
        ctx.desktop.close(target.id)
        return "Window closed"
    ctx.desktop.activate(target.id)
    await ctx.sleep(0.3)
    active = ctx.desktop.active()
    if not active or active.id != target.id:
        raise Failed("Another window came in front, so I closed nothing.")
    ctx.desktop.keys("ctrl+w")
    return "Tab closed"


@action("Close every window, tab and profile Munchi opened, when the user says to close both, all, everything, or all the tabs or profiles you opened.")
async def close_opened(ctx) -> str:
    open_now = ctx.open_windows()
    mine = [thing for thing in ctx.recent.things if thing.window in open_now and not thing.details.get("was_open")]
    if not mine:
        raise Failed("I haven't opened anything that is still open.")
    windows, kept = list(dict.fromkeys(thing.window for thing in mine)), []
    async with ctx.step("Close what I opened"):
        for wid in windows:
            if not await close_window(ctx, wid):
                kept.append(wid)
        await ctx.sleep(0.3)
    many = lambda n, what: f"{n} {what}{'s' if n != 1 else ''}"  # noqa: E731
    left = [t for t in mine if t in ctx.recent.things and t.window in kept]
    if len(left) == len(mine):
        raise Failed("I couldn't tell my tabs from yours in that window, so I left it open.")
    pages = sum(t.kind in PAGES for t in mine) - len(left)
    done = f"Closed {many(pages, 'tab')}" if pages and pages == len(mine) - len(left) else f"Closed {many(len(mine) - len(left), 'thing')}"
    return done + (". Your own tabs are still open" if kept else "")


@action("Hide all windows and show the desktop.")
async def show_desktop(ctx) -> str:
    async with ctx.step("Show the desktop"):
        ctx.desktop.show_desktop()
    return "Here's your desktop"


@action("Type words into the app that is open right now.", words=text("exactly what to type"))
async def type_text(ctx, words: str) -> str:
    active = ctx.desktop.active()
    if not active:
        raise Failed("Open an app first, then tell me what to type.")
    if re.search(r"terminal|konsole|xterm|kitty|tilix|alacritty", active.app):
        raise Failed("I don't type into the terminal.")
    async with ctx.step("Type it"):
        await ctx.settle(active.id, "The app")
        # A few words at a time, so a pop-up can't swallow the rest unnoticed.
        for piece in re.findall(r"\S+\s*(?:\S+\s*){0,3}", words):
            _still_in_front(ctx, active)
            await asyncio.to_thread(ctx.desktop.type, piece)
        await ctx.sleep(0.15)
        _still_in_front(ctx, active)
    return "Typed"


def _still_in_front(ctx, window) -> None:
    now = ctx.desktop.active()
    if not now or now.id != window.id:
        raise Failed("Another window popped up while I was typing, so I stopped. Check the text.")


SHORTCUTS = {
    "save": "ctrl+s", "undo": "ctrl+z", "redo": "ctrl+shift+z", "copy": "ctrl+c", "paste": "ctrl+v", "cut": "ctrl+x",
    "select_all": "ctrl+a", "enter": "Return", "new_tab": "ctrl+t", "close_tab": "ctrl+w", "next_tab": "ctrl+Tab",
    "refresh": "F5", "back": "alt+Left", "find": "ctrl+f", "print": "ctrl+p", "full_screen": "F11", "escape": "Escape",
    "zoom_in": "ctrl+plus", "zoom_out": "ctrl+minus", "scroll_down": "", "scroll_up": "",
}


@action("Use a common shortcut in the app that is open right now.", what=choice(*SHORTCUTS))
async def shortcut(ctx, what: str) -> str:
    active = ctx.desktop.active()
    if not active:
        raise Failed("No window is open.")
    if what == "new_tab" and "firefox" not in active.app:
        from .web import open_blank

        async with ctx.step("Open a new tab"):
            await open_blank(ctx, tab=True)
        return "A new tab is open"
    if what == "close_tab" and "firefox" not in active.app:
        return await window(ctx, "close", "that chrome tab" if ctx.recent.last("site", "video", windows=ctx.open_windows()) else "this window")
    name = what.replace("_", " ")
    async with ctx.step(name.capitalize()):
        if what.startswith("scroll"):
            ctx.desktop.scroll(down=what == "scroll_down")
        else:
            ctx.desktop.keys(SHORTCUTS[what])
    return f"{name.capitalize()}: done"


PLACES = ("Documents", "Downloads", "Desktop", "Pictures", "Videos", "Music")


@action(
    "Find a file or folder by name in Documents, Downloads, Desktop, Pictures, Videos or Music, and open it.",
    name=text("words from the file name"),
)
async def open_file(ctx, name: str) -> str:
    async with ctx.step("Look for the file"):
        wanted = [w for w in re.findall(r"\w+", name.lower()) if w not in ("the", "my", "file", "folder", "pdf", "called")]
        scored = []
        for place in PLACES:
            base = Path.home() / place
            if base.name.lower() == " ".join(wanted):
                scored.append((200.0, base))
            for depth in ("*", "*/*"):
                for path in base.glob(depth):
                    if path.name.startswith(".") or "node_modules" in path.parts:
                        continue
                    stem = re.sub(r"[_\-.]+", " ", path.stem.lower())
                    hits = sum(w in stem for w in wanted)
                    if hits:
                        scored.append((hits / len(wanted) * 100 + fuzz.ratio(" ".join(wanted), stem) / 10, path))
        scored.sort(key=lambda row: (-row[0], -row[1].stat().st_mtime))
    if not wanted or not scored or scored[0][0] < 50:
        raise Failed(f"I couldn't find a file called {name}.")
    close = [p for s, p in scored if s >= scored[0][0] - 2][:5]
    path = close[0]
    if len(close) > 1:
        path = close[await ctx.ask("Which one?", [f"{p.name} ({p.parent.name})" for p in close])]
    async with ctx.step(f"Open {path.name}"):
        shown = [w for w in ctx.desktop.windows() if path.stem.lower() in w.title.lower()]
        if shown and path.is_file():
            ctx.desktop.activate(shown[0].id)
            return f"{path.name} was already open"
        before = {(w.id, w.title) for w in ctx.desktop.windows()}
        launch("xdg-open", str(path))
        opened = lambda: [w for w in ctx.desktop.windows() if (w.id, w.title) not in before]  # noqa: E731
        await ctx.wait_until(opened, f"{path.name} to open", 40)
        ctx.recent.add("file", path.name, opened()[0].id, path=str(path))
    return f"{path.name} is open"
