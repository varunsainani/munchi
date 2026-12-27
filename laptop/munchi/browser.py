"""Munchi's own Chrome window. The user's normal Chrome profile is never touched."""

from __future__ import annotations

import asyncio
import re

from playwright.async_api import Error, async_playwright
from playwright.async_api import TimeoutError as TooSlow

from .actions.core import Failed
from .config import DATA_DIR

PROFILE = DATA_DIR / "chrome"
PATIENCE = 60_000
NO_INTERNET = ("ERR_INTERNET_DISCONNECTED", "ERR_NAME_NOT_RESOLVED", "ERR_PROXY", "ERR_NETWORK_CHANGED", "ERR_ADDRESS_UNREACHABLE")


async def _online() -> bool:
    try:
        await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo("www.google.com", 443), 5)
        return True
    except (OSError, asyncio.TimeoutError):
        return False


class Browser:
    def __init__(self, headless: bool = False):
        self.headless = headless
        self._playwright = None
        self._context = None
        self._opening = asyncio.Lock()

    async def _page(self):
        async with self._opening:
            if self._context is None:
                PROFILE.mkdir(parents=True, exist_ok=True)
                self._playwright = self._playwright or await async_playwright().start()
                try:
                    self._context = await self._playwright.chromium.launch_persistent_context(
                        str(PROFILE), channel="chrome", headless=self.headless, no_viewport=True,
                        ignore_default_args=["--enable-automation"],
                        args=["--class=munchi-chrome", "--start-maximized", "--no-first-run", "--no-default-browser-check",
                              "--disable-session-crashed-bubble", "--autoplay-policy=no-user-gesture-required"])
                except Error as error:
                    if "ProcessSingleton" in str(error) or "existing browser session" in str(error):
                        raise Failed("Munchi's Chrome is already open for signing in. Close it and try again.") from None
                    raise Failed("Chrome didn't open.") from error
                self._context.on("close", lambda *_: setattr(self, "_context", None))
            pages = self._context.pages
            return pages[-1] if pages else await self._context.new_page()

    async def goto(self, ctx, url: str):
        """Opens an address and waits until it can really be used."""
        page = await ctx.guard(self._page())
        if page.url not in ("about:blank", "chrome://newtab/", "chrome://new-tab-page/"):
            page = await ctx.guard(self._context.new_page())
        site = re.sub(r"^https?://(www\.)?|/.*$", "", url)
        for attempt in (1, 2):
            slow = asyncio.get_running_loop().call_later(6, ctx.note, f"Waiting for {site}. The internet is slow")
            try:
                await ctx.guard(page.goto(url, wait_until="domcontentloaded", timeout=PATIENCE))
                break
            except TooSlow:
                raise Failed(f"{site} didn't open in a minute. Say “try again” when the internet is better.") from None
            except Error as error:
                if "ERR_ABORTED" in str(error):
                    break  # the site sent us somewhere else, which is fine
                if attempt == 2 or not any(sign in str(error) for sign in (*NO_INTERNET, "ERR_CONNECTION", "ERR_TIMED_OUT")):
                    if not await _online():
                        raise Failed("There's no internet right now. Say “try again” in a moment.") from None
                    if "NAME_NOT_RESOLVED" in str(error):
                        raise Failed(f"There's no website called {site}.") from None
                    raise Failed(f"{site} won't open.") from None
                await ctx.sleep(3)
            finally:
                slow.cancel()
        await page.bring_to_front()
        self._raise_window(ctx)
        return page

    async def ready(self, ctx, locator, what: str) -> None:
        try:
            await ctx.guard(locator.wait_for(state="visible", timeout=PATIENCE))
        except TooSlow:
            raise Failed(f"I waited a minute for {what}, but they never appeared. Say “try again”.") from None

    def _raise_window(self, ctx) -> None:
        for window in ctx.desktop.windows():
            if "munchi-chrome" in window.app:
                ctx.desktop.activate(window.id)
                return

    async def close(self) -> None:
        if self._context:
            await self._context.close()
        if self._playwright:
            await self._playwright.stop()
