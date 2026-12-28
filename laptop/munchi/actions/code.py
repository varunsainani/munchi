"""Writing and changing code, in VS Code where it is there.

The brain writes the code into a file of its own, never into the user's files, and the editor shows how it grows.
Munchi only writes it: starting a program stays in the user's hands. A web page can be looked at in Chrome.
"""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path

from .. import host
from ..desktop import launch
from ..refused import Refused
from .core import Failed, action, text

# What a language is called when somebody says it, and how its files end.
ENDINGS = {
    "python": "py", "html": "html", "css": "css", "javascript": "js", "typescript": "ts", "react": "jsx", "java": "java", "kotlin": "kt", "c++": "cpp", "c plus plus": "cpp", "cpp": "cpp", "c sharp": "cs", "c#": "cs",
    "php": "php", "sql": "sql", "go": "go", "golang": "go", "rust": "rs", "ruby": "rb", "swift": "swift", "dart": "dart", "flutter": "dart", "bash": "sh", "shell": "sh", "matlab": "m", "json": "json", "xml": "xml", "yaml": "yaml",
    "markdown": "md", "c": "c", "r": "r", "assembly": "asm",
}
KINDS = {*ENDINGS.values(), "htm", "tsx", "h", "hpp", "kts", "yml", "toml", "csv", "txt", "ipynb", "bat", "cmd", "ps1", "vbs", "lua", "pl", "scala", "vue", "svelte"}
WEB_PAGE = re.compile(r"\b(?:web ?(?:page|site|app)|landing page|home ?page|portfolio|html)\b", re.I)
CODE_WORDS = re.compile(r"\b(?:code|vs ?code|script|python|html|css|java ?script|java|php|sql|kotlin|c ?plus ?plus|program (?:in|that|to|which))\b|c\+\+|c#", re.I)
A_LETTER = re.compile(r"\b(?:letter|application|essay|report|document|paragraph|note|assignment|summary|cv|resume)\b", re.I)
SMALL = {"a", "an", "the", "of", "for", "to", "in", "with", "and", "that", "which", "me", "my", "write", "make", "create", "build", "code", "program", "script", "please", "using", "simple", "some", "file", "app"}


def folder() -> Path:
    place = Path.home() / "Documents/Munchi/code"
    place.mkdir(parents=True, exist_ok=True)
    return place


def file_name(asked: str, task: str) -> str:
    """A safe name with the right ending. The brain usually gives one, and otherwise the task does."""
    asked = re.split(r"[\\/]", asked.strip())[-1]
    stem, dot, ending = asked.rpartition(".")
    if not dot or ending.lower() not in KINDS:
        stem, ending = asked, ""
    if not ending:
        spoken = task.lower()
        named = [end for name, end in ENDINGS.items() if re.search(rf"(?<![\w+#]){re.escape(name)}(?![\w+#])", spoken) and (len(name) > 1 or re.search(rf"\bin {name}\b|\b{name} (?:program|code|language)\b", spoken))]
        ending = named[0] if named else "html" if WEB_PAGE.search(task) else "py"
    if not re.search(r"\w", stem):
        stem = "_".join([word for word in re.findall(r"[a-z0-9]+", task.lower()) if word not in SMALL and word not in ENDINGS][:3])
    stem = re.sub(r"[^\w-]+", "_", stem).strip("_-")[:40] or "code"
    return f"{stem}.{ending.lower()}"


def free_place(name: str) -> Path:
    """Never over an older file."""
    target, copy = folder() / name, 2
    while target.exists():
        target, copy = folder() / f"{Path(name).stem}_{copy}{Path(name).suffix}", copy + 1
    return target


def lines(code: str) -> str:
    count = code.count("\n") + 1
    return f"{count} line{'s' if count != 1 else ''}"


def _ours(ctx, path: Path) -> list:
    """The windows in which Munchi opened this file. The user may have a file with the same name in a window of their own."""
    mine = {thing.window for thing in ctx.recent.things if thing.kind == "code"}
    return [w for w in ctx.desktop.windows() if w.id in mine and path.name.lower() in w.title.lower()]


async def show(ctx, path: Path):
    """The file in the editor. A second one becomes a tab in the window that Munchi opened for the first."""
    name, new, more = host.editor()
    if there := _ours(ctx, path):
        ctx.desktop.activate(there[0].id)
        return there[0], name
    before = {(w.id, w.title) for w in ctx.desktop.windows()}
    fresh = lambda: [w for w in ctx.desktop.windows() if (w.id, w.title) not in before and path.name.lower() in w.title.lower()]  # noqa: E731
    last = ctx.recent.last("code", windows=ctx.open_windows())
    if last and more:
        ctx.desktop.activate(last.window)
        await ctx.wait_until(lambda: (a := ctx.desktop.active()) and a.id == last.window, name, 5)
        await ctx.sleep(0.3)  # the editor itself also has to notice which of its windows is in front
        launch(*more, str(path))
    else:
        launch(*new, str(path))
    await ctx.wait_until(fresh, f"{name} to open", 45)
    window = fresh()[0]
    ctx.desktop.activate(window.id)
    return window, name


async def _on_top(ctx, path: Path, window: int) -> None:
    """A new editor likes to put a page of its own, such as "Welcome", in front of the file."""
    more = host.editor()[2]
    for _ in range(2):
        await ctx.sleep(0.8)
        if _ours(ctx, path) or not more:
            return
        ctx.desktop.activate(window)
        launch(*more, str(path))


@action(
    "Write code: a program, a script, a function, a web page or a query, in any language. It opens VS Code by itself and shows the code there.",
    task=text("everything the code should do, with every detail the user gave, and the language if they named one"),
    file=text("a short fitting file name with the right ending, such as calculator.py or index.html"),
)
async def write_code(ctx, task: str, file: str = "") -> str:
    path = free_place(file_name(file, f"{task} {ctx.said}"))
    path.write_text("", encoding="utf-8")
    kept = time.monotonic()

    def grow(code: str) -> None:
        nonlocal kept
        if time.monotonic() - kept > 0.25:  # the editor reads the file again after each change
            kept = time.monotonic()
            path.write_text(code, encoding="utf-8")

    async with ctx.step(f"Write {path.name}"):
        writing = asyncio.create_task(ctx.brain.code(task, path.name, on_text=grow))
        opening = asyncio.create_task(show(ctx, path))
        try:
            code = await writing
            path.write_text(code, encoding="utf-8")
            ctx.recent.add("code", path.name, path=str(path))  # whatever happens to the editor, the code is there
            try:
                window, editor = await opening
            except Failed:
                raise Failed(f"The code is written, but {host.editor()[0]} didn't open. It is in Documents, Munchi, code, as {path.name}.") from None
        except BaseException:
            for job in (writing, opening):
                job.cancel()
            await asyncio.gather(writing, opening, return_exceptions=True)
            if not path.read_text(encoding="utf-8"):
                path.unlink()  # the empty file of a moment ago
            raise
        await ctx.settle(window.id, editor)
        ctx.recent.add("code", path.name, window.id, path=str(path))
        await _on_top(ctx, path, window.id)
    return f"{path.name} is ready in {editor}, {lines(code)}"


def _back(path: Path, new: str, old: str) -> None:
    if path.read_text(encoding="utf-8") != new:
        raise Refused("You changed the file since then, so I left it alone. Press Ctrl and Z in it.")
    path.write_text(old, encoding="utf-8")


def _meant(ctx) -> Path:
    """The code the user is talking about: the one in front, or else the one from last time. Only files from Munchi's own folder."""
    front = ctx.desktop.active()
    if front and "chrome" not in front.app:
        here = [path for path in folder().iterdir() if path.is_file() and re.search(rf"(?<![\w-]){re.escape(path.name.lower())}(?![\w.])", front.title.lower())]
        if here:
            return max(here, key=lambda path: len(path.name))
    last = ctx.recent.last("code")
    if last and Path(last.details["path"]).exists():
        return Path(last.details["path"])
    raise Failed("I only change code that I wrote myself. Tell me what to write first.")


async def _keep_typed(ctx, path: Path) -> None:
    """What the user typed into the file and didn't save yet belongs to it as well."""
    unsaved = lambda: [w for w in _ours(ctx, path) if re.match(r"[●•*]", w.title.strip())]  # noqa: E731
    if there := unsaved():
        ctx.desktop.activate(there[0].id)
        await ctx.wait_until(lambda: (a := ctx.desktop.active()) and a.id == there[0].id, "the editor", 5)
        ctx.desktop.keys("ctrl+s")
        await ctx.wait_until(lambda: not unsaved(), "your changes to be saved", 5)


@action(
    "Change, extend, fix or shorten the code Munchi wrote, such as 'add a delete button', 'make it blue', 'fix the error', 'add comments'.",
    change=text("exactly what should change, with every detail the user gave"),
)
async def change_code(ctx, change: str) -> str:
    path = _meant(ctx)
    async with ctx.step(f"Change {path.name}"):
        await _keep_typed(ctx, path)
        old = path.read_text(encoding="utf-8")
        code = await ctx.brain.code(change, path.name, old=old)
        if code.strip() == old.strip():
            raise Failed(f"{path.name} already is that way, so I changed nothing.")
        await _keep_typed(ctx, path)
        if path.read_text(encoding="utf-8") != old:
            raise Failed("You changed the file while I was thinking, so I left it alone. Say it again.")
        path.write_text(code, encoding="utf-8")
        ctx.can_undo("code", lambda: _back(path, code, old))
        window, editor = await show(ctx, path)
        ctx.recent.add("code", path.name, window.id, path=str(path))
    return f"{path.name} is changed, now {lines(code)}"


@action("Show the web page Munchi wrote in the browser, or start the program it wrote. For 'run it', 'show it in Chrome', 'open the page I asked for'.")
async def run_code(ctx) -> str:
    path = _meant(ctx)
    if path.suffix not in (".html", ".htm"):
        raise Failed("I write programs, but I don't start them. Press the play button at the top right of VS Code.")
    from ..browser import command

    async with ctx.step(f"Show {path.name}"):
        await _keep_typed(ctx, path)
        shown = ctx.recent.last("site", windows=ctx.open_windows())
        if shown and shown.details.get("url") == path.as_uri():
            ctx.desktop.activate(shown.window)
            await ctx.wait_until(lambda: (a := ctx.desktop.active()) and a.id == shown.window, "the page", 5)
            ctx.desktop.keys("F5")
            return f"{path.name} is in front, with the newest changes"
        before = ctx.open_windows()
        launch(*command("--new-window", path.as_uri()))
        fresh = lambda: [w for w in ctx.desktop.windows() if w.id not in before and "chrome" in w.app]  # noqa: E731
        await ctx.wait_until(fresh, "Chrome to open", 40)
        window = fresh()[0]
        ctx.desktop.activate(window.id)
        ctx.recent.add("site", path.name, window.id, url=path.as_uri())
    return f"{path.name} is open in Chrome"
