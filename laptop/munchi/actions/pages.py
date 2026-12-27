"""Web pages in Chrome windows: waiting for them, and closing only what Munchi opened."""

from __future__ import annotations

import asyncio
import re
from urllib.parse import urlsplit

from .. import screen
from ..desktop import Window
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


async def close_ours(ctx, wid: int) -> bool:
    """Closes something Munchi opened. False if it had to be left, because it can't be told apart from the user's tabs."""
    window = next((w for w in ctx.desktop.windows() if w.id == wid), None)
    if window is None:
        return True
    if not is_users_own(window):
        ctx.desktop.close(wid)
        return True
    opened = next((t for t in ctx.recent.things if t.window == wid), None)
    return await close_tab(ctx, window, opened.details.get("url", "") if opened else "")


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
