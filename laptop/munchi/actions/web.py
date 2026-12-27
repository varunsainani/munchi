"""Websites, searches and videos, in Munchi's own Chrome window."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from urllib.parse import quote_plus

import httpx

from ..config import DATA_DIR
from ..desktop import launch
from ..profiles import Profile, matching, profiles
from .system import Player, players, tell_player
from .core import WEB, Failed, action, choice, text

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


CHROME_FOLDER = DATA_DIR / "chrome"


async def pick_profile(ctx, said: str) -> Profile:
    known = profiles()
    found = matching(said, known)
    if not found:
        raise Failed(f"You don't have a Chrome profile called {said}.")
    if len(found) == 1:
        return found[0]
    people = [profile.person for profile in found]
    same_name = len({profile.name for profile in found}) == 1 and all(people) and len(set(people)) == len(people)
    # Five buttons that all say the same name help nobody, so show what is different.
    return found[await ctx.ask(f"Which {said} profile?", (people if same_name else [profile.label for profile in found])[:5])]


async def open_in_profile(ctx, profile: Profile, url: str = "") -> None:
    """Opens a new window of the user's own Chrome. From there on it is theirs, and Munchi can't click in it."""
    before = {w.id for w in ctx.desktop.windows()}
    launch("google-chrome", f"--profile-directory={profile.folder}", "--new-window", *([url] if url else []))
    fresh = lambda: [w for w in ctx.desktop.windows() if w.id not in before and "google-chrome" in w.app and "munchi" not in w.app]  # noqa: E731
    await ctx.wait_until(fresh, f"your {profile.label} profile", 40)
    ctx.desktop.activate(fresh()[0].id)


PROFILE = text("only if the user names one of their own Chrome profiles: the name as spoken", optional=True)


@action(
    "Open a website.", WEB,
    site=text("the site name such as YouTube, or its address such as bbc.com"),
    browser=choice("munchi", "chrome", "firefox", about="only if the user names one. 'chrome' is the user's own Chrome", optional=True),
    profile=PROFILE,
)
async def open_website(ctx, site: str, browser: str = "munchi", profile: str = "") -> str:
    url = address_for(site)
    if not url:
        raise Failed(f"I don't know the address of {site}.")
    if profile:
        chosen = await pick_profile(ctx, profile)
        async with ctx.step(f"Open {site} in {chosen.label}"):
            await open_in_profile(ctx, chosen, url)
        return f"{site} is open in your {chosen.label} profile"
    async with ctx.step(f"Open {site}"):
        if browser == "munchi":
            await ctx.browser.show(ctx, url)
        else:
            app, mark = ("firefox", "firefox") if browser == "firefox" else ("google-chrome", "google-chrome")
            before = {(w.id, w.title) for w in ctx.desktop.windows()}
            launch(app, "--new-window", url)
            await ctx.wait_until(lambda: any(mark in w.app and (w.id, w.title) not in before for w in ctx.desktop.windows()), browser.capitalize(), 40)
    return f"{site} is open"


@action("Open one of the user's own Chrome profiles, without a website.", WEB, profile=text("the profile name as spoken"))
async def open_chrome_profile(ctx, profile: str) -> str:
    chosen = await pick_profile(ctx, profile)
    async with ctx.step(f"Open {chosen.label}"):
        await open_in_profile(ctx, chosen)
    return f"Your {chosen.label} profile is open"


@action(
    "Search the web, YouTube or Google Maps.", WEB,
    query=text("what to look for"), where=choice("google", "youtube", "maps", optional=True), profile=PROFILE,
)
async def search(ctx, query: str, where: str = "google", profile: str = "") -> str:
    q = quote_plus(query)
    url = {"google": f"https://www.google.com/search?q={q}", "youtube": f"https://www.youtube.com/results?search_query={q}",
           "maps": f"https://www.google.com/maps/search/{q}"}[where]
    chosen = await pick_profile(ctx, profile) if profile else None
    async with ctx.step(f"Search {where.capitalize()} for {query}"):
        if chosen:
            await open_in_profile(ctx, chosen, url)
        else:
            await ctx.browser.show(ctx, url, fresh=True)
    return f"Here's what I found for {query}"


@action("Find a song or video on YouTube and play it.", WEB, query=text("the song, video or channel"), profile=PROFILE)
async def play_video(ctx, query: str, profile: str = "") -> str:
    async with ctx.step(f"Find {query} on YouTube"):
        video, title = await _first_video(query)
    url = f"https://www.youtube.com/watch?v={video}"
    if profile:
        chosen = await pick_profile(ctx, profile)
        async with ctx.step(f"Open it in {chosen.label}"):
            await open_in_profile(ctx, chosen, url)
        return f"{title[:60]} is open in your {chosen.label} profile"
    async with ctx.step("Press play"):
        await ctx.browser.show(ctx, url, fresh=True)
        await really_playing(ctx, title)
    return f"Playing {title[:60]}"


async def really_playing(ctx, title: str) -> None:
    """Asks Ubuntu's media controls, so 'playing' means that sound and picture are moving."""
    start, steady, advert = re.sub(r"\W+", "", title).lower()[:18], 0, 0
    for turn in range(80):
        ours = [p for p in await asyncio.to_thread(players) if is_munchis(p)]
        right = [p for p in ours if re.sub(r"\W+", "", p.title).lower().startswith(start)]
        steady = steady + 1 if right and right[0].playing else 0
        advert = advert + 1 if not right and ours and ours[0].playing else 0
        if steady == 3 or advert == 6:  # a page that is still settling can play for a blink and stop again
            ctx.player_used((right or ours)[0].name)
            return
        if right and not right[0].playing and turn % 6 == 5:
            await asyncio.to_thread(tell_player, right[0], "Play")
        if turn == 20:
            ctx.note("The video is loading")
        await ctx.sleep(0.4)
    raise Failed("The video is open, but it didn't start. The internet may be slow.")


def is_munchis(player: Player) -> bool:
    """Chrome puts its process number in the player's name, and that process knows which profile it runs."""
    found = re.search(r"instance_?(\d+)", player.name)
    try:
        return bool(found) and str(CHROME_FOLDER).encode() in Path(f"/proc/{found[1]}/cmdline").read_bytes()
    except OSError:
        return False


async def _first_video(query: str) -> tuple[str, str]:
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            page = (await client.get("https://www.youtube.com/results", params={"search_query": query}, headers={"Accept-Language": "en"})).text
    except httpx.HTTPError:
        raise Failed("YouTube isn't answering. Say “try again” in a moment.") from None
    found = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})".*?"title":\{"runs":\[\{"text":("(?:[^"\\]|\\.)*")', page, re.S)
    if not found:
        raise Failed(f"I couldn't find {query} on YouTube.")
    return found[1], json.loads(found[2])
