"""Web pages in Chrome windows: waiting for them, and closing only what Munchi opened."""

from __future__ import annotations

import asyncio
import re
from urllib.parse import urlsplit

from .. import screen
from ..desktop import Window
from ..words import plain_title
from .core import Failed

ENDING = re.compile(r"\s+[-–—]\s+(?:Google )?Chrome$")


def site_of(url: str) -> str:
    host = re.sub(r"^www\.", "", urlsplit(url).netloc.lower())
    return "google maps" if host == "google.com" and "/maps" in url else host


HUMAN = re.compile(r"verify (?:that )?you(?:'re| are) (?:a )?human|i'm not a robot|are you a robot|captcha|unusual traffic|needs a human touch|press (?:and|&) hold", re.I)


class NeedsHuman(Failed):
    def __init__(self):
        super().__init__("This site wants to check that you're a human. That part is yours.")


def is_users_own(window: Window) -> bool:
    return "google-chrome" in window.app and "munchi" not in window.app


def same_site(address: str, url: str) -> bool:
    """Chrome shows an address without https:// and www."""
    host = lambda a: re.sub(r"^www\.", "", urlsplit(a if "://" in a else f"https://{a}").netloc.lower())  # noqa: E731
    return bool(address and url) and host(address) == host(url)


async def close_tab(ctx, window: Window, url: str) -> bool:
    """Closes one page in the user's own Chrome, and only if it is the page Munchi opened. Their other tabs stay."""
    window = next((w for w in ctx.desktop.windows() if w.id == window.id), window)
    count, address = await asyncio.to_thread(screen.tabs, window.pid, window.title)
    if count == 1:
        ctx.desktop.close(window.id)
        return True
    if count < 1 or not same_site(address, url):
        return False
    ctx.desktop.activate(window.id)
    await ctx.sleep(0.3)
    active = ctx.desktop.active()
    if not active or active.id != window.id:
        return False
    ctx.desktop.keys("ctrl+w")
    return True


def page_title(window: Window) -> str:
    return plain_title(ENDING.sub("", window.title))


def _window(ctx, wid: int) -> Window | None:
    return next((w for w in ctx.desktop.windows() if w.id == wid), None)


async def _tabs(window: Window) -> tuple[list[str], int]:
    return await asyncio.to_thread(screen.tab_names, window.pid, window.title)


async def tab_of(ctx, thing) -> int | None:
    """Which tab of its window a page is in. First by its title, then by looking at each tab's address."""
    window = _window(ctx, thing.window)
    if window is None:
        return None
    names, showing = await _tabs(window)
    wanted = plain_title(thing.details.get("title", ""))
    same = [i for i, name in enumerate(names) if wanted and plain_title(name) == wanted]
    if same:
        return showing if showing in same else same[-1]
    host = site_of(thing.details.get("url", "")).split(".")[0]
    for i in sorted(range(len(names)), key=lambda i: (host not in names[i].lower(), i != showing)):
        window = _window(ctx, thing.window)
        if not await asyncio.to_thread(screen.tab_do, window.pid, window.title, i, "show"):
            continue
        await ctx.sleep(0.2)
        window = _window(ctx, thing.window)
        if same_site((await asyncio.to_thread(screen.tabs, window.pid, window.title))[1], thing.details.get("url", "")):
            thing.details["title"] = page_title(window)  # it has moved on since
            return i
    return None


async def show_tab(ctx, thing) -> bool:
    """Brings a page Munchi opened to the front. False if its tab is gone."""
    window = _window(ctx, thing.window)
    if window is None:
        return False
    ctx.desktop.activate(window.id)
    if not is_users_own(window):
        return True
    names, showing = await _tabs(window)
    if len(names) < 2:
        return True
    index = await tab_of(ctx, thing)
    if index is None:
        return False
    window = _window(ctx, thing.window)
    return index == showing or await asyncio.to_thread(screen.tab_do, window.pid, window.title, index, "show")


def _closed(ctx, thing) -> None:
    """Gone from the screen, but "open it again" still knows it."""
    thing.window = 0
    if thing in ctx.recent.things:
        ctx.recent.touch(thing)


async def close_page(ctx, thing) -> bool:
    """Closes one thing Munchi opened, and only that. False if it can't be told apart from the user's own tabs."""
    window = _window(ctx, thing.window)
    if window is None:
        _closed(ctx, thing)
        return True
    if is_users_own(window):
        names, _ = await _tabs(window)
        if not names:
            return False
        if len(names) > 1:
            index = await tab_of(ctx, thing)
            window = _window(ctx, thing.window)
            if index is None or not await asyncio.to_thread(screen.tab_do, window.pid, window.title, index, "close"):
                return False
            _closed(ctx, thing)
            return True
    ctx.desktop.close(window.id)
    _closed(ctx, thing)
    return True


async def close_window(ctx, wid: int) -> bool:
    """Closes a window with everything Munchi opened in it. Tabs the user added stay, and then the answer is False."""
    window, pages = _window(ctx, wid), ctx.recent.pages_in(wid)
    if window is None:
        return True
    if is_users_own(window):
        names, _ = await _tabs(window)
        if not names or len(names) > max(len(pages), 1):
            for page in pages if names else []:
                await close_page(ctx, page)
            return False
        if len(names) == 1 and pages and await tab_of(ctx, pages[0]) is None and not pages[0].details.get("blank"):
            return False  # only a page of the user's is left in it
    ctx.desktop.close(wid)
    for page in reversed(pages):
        _closed(ctx, page)
    return True


async def keep_addresses_ready(hosts: list[str]) -> None:
    """Some routers lose address lookups, and each lost one costs five seconds. Asking early means nobody waits for it."""
    few = asyncio.Semaphore(4)

    async def ask(host: str) -> None:
        async with few:
            await finds(host)

    while True:
        await asyncio.gather(*(ask(host) for host in hosts))
        await asyncio.sleep(40)


async def loaded(ctx, wid: int, url: str, site: str, known: asyncio.Task | None = None) -> None:
    """Until a page has arrived, Chrome shows its address as the title. `known` tells whether the address exists."""
    bare = re.sub(r"^www\.", "", urlsplit(url).netloc)

    def ready():
        window = next((w for w in ctx.desktop.windows() if w.id == wid), None)
        if window is None:
            raise Failed(f"The {site} window was closed.")
        title = ENDING.sub("", window.title).strip()
        if title and not re.match(rf"(?:New Tab|Untitled|about:blank|Google Chrome|Loading\W*)$|(?:https?://)?(?:www\.)?{re.escape(bare)}(?:/|$)", title):
            return True
        return known is not None and known.done() and not known.result()

    try:
        await ctx.wait_until(ready, site, 3)
        return
    except Failed as error:
        if "closed" in str(error):
            raise
    # Some pages never get a title. One of them is the page that asks whether you are a robot.
    window = next((w for w in ctx.desktop.windows() if w.id == wid), None)
    items, words = await asyncio.to_thread(screen.look, window.pid, window.title, ctx.desktop.size()) if window else ([], "")
    if HUMAN.search(words) or any(HUMAN.search(item.name) for item in items):
        raise NeedsHuman
    if len(words) > 200:
        return
    try:
        await ctx.wait_until(ready, site, 57)
    except Failed as error:
        if "closed" in str(error):
            raise
        raise Failed(f"{site} didn't open in a minute. Say “try again” when the internet is better.") from None


async def finds(host: str) -> bool:
    try:
        await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(host, 443), 8)
        return True
    except (OSError, asyncio.TimeoutError):
        return False
