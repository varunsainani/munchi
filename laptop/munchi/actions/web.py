"""Websites, searches and videos, in Munchi's own Chrome window."""

from __future__ import annotations

import re
from urllib.parse import quote_plus

from ..desktop import launch
from .core import Failed, action, choice, text

SITES = {
    "youtube": "https://www.youtube.com", "google": "https://www.google.com", "gmail": "https://mail.google.com",
    "whatsapp": "https://web.whatsapp.com", "facebook": "https://www.facebook.com", "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com", "github": "https://github.com", "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com", "google calendar": "https://calendar.google.com", "calendar": "https://calendar.google.com",
    "google maps": "https://maps.google.com", "maps": "https://maps.google.com", "wikipedia": "https://en.wikipedia.org",
    "chatgpt": "https://chatgpt.com", "netflix": "https://www.netflix.com", "daraz": "https://www.daraz.pk",
    "x": "https://x.com", "twitter": "https://x.com", "reddit": "https://www.reddit.com", "dawn": "https://www.dawn.com",
}
ADDRESS = re.compile(r"^(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})(/\S*)?$", re.I)


def address_for(site: str) -> str | None:
    site = site.strip().lower().removeprefix("the ").removesuffix(" website").strip(" .")
    site = re.sub(r"\s+dot\s+", ".", site)
    if site in SITES:
        return SITES[site]
    found = ADDRESS.match(site)
    return f"https://{found[1]}{found[2] or ''}" if found else None


@action(
    "Open a website.",
    site=text("the site name such as YouTube, or its address such as bbc.com"),
    browser=choice("munchi", "firefox", about="only 'firefox' if the user names Firefox", optional=True),
)
async def open_website(ctx, site: str, browser: str = "munchi") -> str:
    url = address_for(site)
    if not url:
        raise Failed(f"I don't know the address of {site}.")
    async with ctx.step(f"Open {site}"):
        if browser == "firefox":
            launch("firefox", url)
            await ctx.wait_until(lambda: any("firefox" in w.app for w in ctx.desktop.windows()), "Firefox", 40)
        else:
            await ctx.browser.goto(ctx, url)
    return f"{site} is open"


@action("Search the web, YouTube or Google Maps.", query=text("what to look for"), where=choice("google", "youtube", "maps", optional=True))
async def search(ctx, query: str, where: str = "google") -> str:
    q = quote_plus(query)
    url = {"google": f"https://www.google.com/search?q={q}", "youtube": f"https://www.youtube.com/results?search_query={q}",
           "maps": f"https://www.google.com/maps/search/{q}"}[where]
    async with ctx.step(f"Search {where.capitalize()} for {query}"):
        await ctx.browser.goto(ctx, url)
    return f"Here's what I found for {query}"


@action("Find a song or video on YouTube and play it.", query=text("the song, video or channel"))
async def play_video(ctx, query: str) -> str:
    async with ctx.step(f"Find {query} on YouTube"):
        page = await ctx.browser.goto(ctx, f"https://www.youtube.com/results?search_query={quote_plus(query)}")
        first = page.locator("ytd-video-renderer a#video-title").first
        await ctx.browser.ready(ctx, first, "the results")
        title = (await first.get_attribute("title")) or query
    async with ctx.step("Press play"):
        await first.click()
        moving = "() => { const v = document.querySelector('video'); return !!v && !v.paused && v.currentTime > 0.3 }"
        try:
            await ctx.guard(page.wait_for_function(moving, timeout=15000))
        except Exception as error:
            if type(error).__name__ != "TimeoutError":
                raise
            await page.keyboard.press("k")
            await ctx.guard(page.wait_for_function(moving, timeout=30000))
    return f"Playing {title[:60]}"
