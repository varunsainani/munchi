"""Munchi's own Chrome: a normal window with its own profile.

Munchi opens an address the way a person would, and learns what happened from the
window title and Ubuntu's media controls. The pages describe their buttons to
assistive tools, which is how Munchi can press them by name. Signing in works normally.
"""

from __future__ import annotations

import asyncio
import re
from urllib.parse import urlsplit

from .actions.core import Failed
from .config import DATA_DIR
from .desktop import Window, launch

PROFILE = DATA_DIR / "chrome"
ENDING = re.compile(r"\s+[-–—]\s+(?:Google )?Chrome$")


def site_of(url: str) -> str:
    host = re.sub(r"^www\.", "", urlsplit(url).netloc.lower())
    return "google maps" if host == "google.com" and "/maps" in url else host


def command(*more: str) -> list[str]:
    return ["google-chrome", f"--user-data-dir={PROFILE}", "--class=munchi-chrome", "--no-first-run",
            "--no-default-browser-check", "--autoplay-policy=no-user-gesture-required", "--force-renderer-accessibility", *more]


async def finds(host: str) -> bool:
    try:
        await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(host, 443), 8)
        return True
    except (OSError, asyncio.TimeoutError):
        return False


class Browser:
    def __init__(self):
        self._opening = asyncio.Lock()
        self._rooms: dict[str, asyncio.Lock] = {}
        self._windows: dict[str, int] = {}

    def window_of(self, ctx, site: str) -> Window | None:
        wanted = self._windows.get(site)
        return next((w for w in ctx.desktop.windows() if w.id == wanted), None)

    async def show(self, ctx, url: str, fresh: bool = False) -> Window:
        """Opens an address in its own window. A site that is already open is only brought forward, unless `fresh`."""
        site, host = site_of(url), urlsplit(url).netloc
        async with self._rooms.setdefault(site, asyncio.Lock()):  # one window per site, whoever asks
            old = self.window_of(ctx, site)
            if old and not fresh:
                ctx.desktop.activate(old.id)
                return old
            if not await finds(host):
                if await finds("www.google.com"):
                    raise Failed(f"There's no website called {site}.")
                raise Failed("There's no internet right now. Say “try again” in a moment.")
            window = await self._new_window(ctx, url, site)
            if old:
                ctx.desktop.close(old.id)
            await self._loaded(ctx, window.id, host, site)
            return window

    async def _new_window(self, ctx, url: str, site: str) -> Window:
        async with self._opening:  # so a new window is never mistaken for another job's
            before = {w.id for w in ctx.desktop.windows()}
            fresh = lambda: [w for w in ctx.desktop.windows() if w.id not in before and "munchi-chrome" in w.app]  # noqa: E731
            PROFILE.mkdir(parents=True, exist_ok=True)
            launch(*command("--new-window", url))
            await ctx.wait_until(fresh, "Chrome to open", 40)
            window = fresh()[0]
            self._windows[site] = window.id
        ctx.desktop.activate(window.id)
        return window

    async def _loaded(self, ctx, wid: int, host: str, site: str) -> None:
        """Until a page has arrived, Chrome shows its address as the title."""
        bare = re.sub(r"^www\.", "", host)

        def ready():
            window = next((w for w in ctx.desktop.windows() if w.id == wid), None)
            if window is None:
                raise Failed(f"The {site} window was closed.")
            title = ENDING.sub("", window.title).strip()
            return title and title not in ("New Tab", "Untitled", "about:blank", "Google Chrome") and not re.match(
                rf"(?:https?://)?(?:www\.)?{re.escape(bare)}(?:/|$)", title)

        try:
            await ctx.wait_until(ready, site, 60)
        except Failed as error:
            if "closed" in str(error):
                raise
            raise Failed(f"{site} didn't open in a minute. Say “try again” when the internet is better.") from None
