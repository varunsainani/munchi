"""Munchi's own Chrome: a normal window with its own profile.

Munchi opens an address the way a person would, and learns what happened from the
window title and Ubuntu's media controls. The pages describe their buttons to
assistive tools, which is how Munchi can press them by name. Signing in works normally.
"""

from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

from .actions.core import Failed
from .actions.pages import finds, loaded, site_of
from .config import DATA_DIR
from .desktop import Window, launch

PROFILE = DATA_DIR / "chrome"


def command(*more: str) -> list[str]:
    return ["google-chrome", f"--user-data-dir={PROFILE}", "--class=munchi-chrome", "--no-first-run",
            "--no-default-browser-check", "--autoplay-policy=no-user-gesture-required", "--force-renderer-accessibility", *more]


class Browser:
    def __init__(self):
        self._opening = asyncio.Lock()
        self._rooms: dict[str, asyncio.Lock] = {}
        self._windows: dict[str, int] = {}
        self.refused: set[str] = set()  # sites that ask this new Chrome whether it is a robot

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
            known = asyncio.create_task(finds(host))  # Chrome doesn't have to wait for this
            window = await self._new_window(ctx, url, site)
            if old:
                ctx.desktop.close(old.id)
            await loaded(ctx, window.id, url, site, known)
            if known.done() and not known.result():
                ctx.desktop.close(window.id)
                if await finds("www.google.com"):
                    raise Failed(f"There's no website called {site}.")
                raise Failed("There's no internet right now. Say “try again” in a moment.")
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
