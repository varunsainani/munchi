"""Websites, searches and videos, in Munchi's own Chrome window."""

from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import quote_plus

import httpx

from ..config import save_value
from ..desktop import Window, launch
from ..profiles import Profile, closest, matching, profiles
from ..recent import KIND_WORDS
from .system import players, tell_player
from .core import QUIET, WEB, Failed, action, choice, text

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


async def pick_profile(ctx, said: str) -> Profile:
    known = profiles()
    found = matching(said, known)
    if not found:
        maybe = closest(said, known)
        if not maybe:
            raise Failed("I can't find your Chrome profiles.")
        picked = await ctx.ask(f"I don't know the profile “{said}”. Which one?", [*(profile.label for profile in maybe), "None of these"])
        if picked == len(maybe):
            raise Failed("Okay, I left it.")
        return maybe[picked]
    if len(found) == 1:
        return found[0]
    people = [profile.person for profile in found]
    same_name = len({profile.name for profile in found}) == 1 and all(people) and len(set(people)) == len(people)
    # Five buttons that all say the same name help nobody, so show what is different.
    return found[await ctx.ask(f"Which {said} profile?", (people if same_name else [profile.label for profile in found])[:5])]


async def open_in_profile(ctx, profile: Profile, url: str = "") -> Window:
    """Opens a new window of the user's own Chrome. From there on it is theirs, and Munchi can't click in it."""
    before = {w.id for w in ctx.desktop.windows()}
    launch("google-chrome", f"--profile-directory={profile.folder}", "--new-window", *([url] if url else []))
    fresh = lambda: [w for w in ctx.desktop.windows() if w.id not in before and "google-chrome" in w.app and "munchi" not in w.app]  # noqa: E731
    await ctx.wait_until(fresh, f"your {profile.label} profile", 40)
    ctx.desktop.activate(fresh()[0].id)
    return fresh()[0]


def usual(ctx, profile: str) -> str:
    """The profile the user named, or the one they chose to always use."""
    return "" if re.fullmatch(OWN, profile.lower().strip()) else profile or ctx.settings.get("CHROME_PROFILE")


OWN = r"(?:your|munchi'?s?)(?: own)?(?: chrome)?(?: profile)?|own|munchi"
PROFILE = text("one of the user's own Chrome profiles, only if they name one or say 'there' about it: the name as spoken", optional=True)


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
    site = re.sub(r"^www\.|\.(?:com|org|net|pk)$", "", re.sub(r"^https?://|/.*$", "", site)) or site
    if browser == "munchi" and (profile := usual(ctx, profile)):
        chosen = await pick_profile(ctx, profile)
        async with ctx.step(f"Open {site} in {chosen.label}"):
            window = await open_in_profile(ctx, chosen, url)
        ctx.recent.add("site", site, window.id, url=url, profile=chosen.label)
        return f"{site} is open in your {chosen.label} profile"
    async with ctx.step(f"Open {site}"):
        if browser == "munchi":
            window = await ctx.browser.show(ctx, url)
            ctx.recent.add("site", site, window.id, url=url)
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
    profile = usual(ctx, profile)
    chosen = await pick_profile(ctx, profile) if profile else None
    async with ctx.step(f"Search {where.capitalize()} for {query}"):
        window = await open_in_profile(ctx, chosen, url) if chosen else await ctx.browser.show(ctx, url, fresh=True)
    ctx.recent.add("site", f"{where} search", window.id, url=url, query=query, profile=chosen.label if chosen else "")
    return f"Here's what I found for {query}"


@action("Find a song or video on YouTube and play it.", WEB, query=text("the song, video or channel"), profile=PROFILE)
async def play_video(ctx, query: str, profile: str = "") -> str:
    async with ctx.step(f"Find {query} on YouTube"):
        found = await find_videos(query)
    return await _play(ctx, found[0], query, usual(ctx, profile), [found[0][0]])


@action(
    "Go on with the last video or song: play it again from the start, or play a different one like it.", WEB,
    which=choice("same", "another"), profile=PROFILE,
)
async def play_more(ctx, which: str, profile: str = "") -> str:
    last = ctx.recent.last("video")
    if not last:
        raise Failed("Nothing was played yet. Tell me what to play.")
    query, seen = last.details["query"], last.details["seen"]
    video = (last.details["video"], last.name)
    if which == "another":
        async with ctx.step("Find another one like it"):
            fresh = [v for v in await find_videos(query) if v[0] not in seen]
        if not fresh:
            raise Failed(f"I've played everything I found for {query}.")
        video, seen = fresh[0], [*seen, fresh[0][0]]
    return await _play(ctx, video, query, usual(ctx, profile) or last.details.get("profile", ""), seen)


async def _play(ctx, video: tuple[str, str], query: str, profile: str, seen: list[str]) -> str:
    key, title = video
    url = f"https://www.youtube.com/watch?v={key}"
    before = ctx.recent.last("video", windows=ctx.open_windows())
    chosen = await pick_profile(ctx, profile) if profile else None
    async with ctx.step(f"Open it in {chosen.label}" if chosen else "Press play"):
        window = await open_in_profile(ctx, chosen, url) if chosen else await ctx.browser.show(ctx, url, fresh=True)
        if before and before.window != window.id:
            ctx.desktop.close(before.window)  # two songs at once help nobody
        ctx.recent.add("video", title, window.id, url=url, video=key, query=query, seen=seen, profile=chosen.label if chosen else "")
        await really_playing(ctx, title, window.pid)
    return f"Playing {title[:60]}" + (f" in your {chosen.label} profile" if chosen else "")


@action(
    "Open the last website, video, app or file again, for example after it was closed or in another Chrome profile.", WEB,
    what=text("which one, if the user names it", optional=True), profile=PROFILE,
)
async def open_again(ctx, what: str = "", profile: str = "") -> str:
    kinds = next((kind for kind, words in KIND_WORDS.items() if what.lower().removeprefix("the ") in words), None)
    last = ctx.recent.last(*([kinds] if kinds else ["video", "site", "app", "file", "document"]))
    if not last:
        raise Failed("I haven't opened anything yet.")
    if last.window in ctx.open_windows() and not profile:  # it was never closed, so bring it back
        ctx.desktop.activate(last.window)
        if last.kind == "video" and (paused := [p for p in players() if p.name == ctx.last_player and not p.playing]):
            tell_player(paused[0], "Play")
        return f"{last.name[:60]} is in front again"
    if last.kind == "video":
        return await _play(ctx, (last.details["video"], last.name), last.details["query"], usual(ctx, profile) or last.details.get("profile", ""), last.details["seen"])
    if last.kind == "app":
        from .apps import open_app

        return await open_app(ctx, last.name)
    if last.kind in ("file", "document"):
        async with ctx.step(f"Open {last.name}"):
            launch("xdg-open", last.details["path"])
        return f"{last.name} is open"
    where = usual(ctx, profile) or last.details.get("profile", "")
    chosen = await pick_profile(ctx, where) if where else None
    async with ctx.step(f"Open {last.name}"):
        window = await open_in_profile(ctx, chosen, last.details["url"]) if chosen else await ctx.browser.show(ctx, last.details["url"])
    ctx.recent.add("site", last.name, window.id, **{**last.details, "profile": chosen.label if chosen else ""})
    return f"{last.name} is open" + (f" in your {chosen.label} profile" if chosen else "")


@action(
    "Choose which Chrome Munchi uses from now on, when the user says to always use one of their profiles, or Munchi's own again.", QUIET,
    profile=text("the profile name as spoken, or 'munchi' for Munchi's own Chrome"),
)
async def use_profile(ctx, profile: str) -> str:
    if re.fullmatch(OWN, profile.lower().strip()):
        name = ""
    else:
        name = (await pick_profile(ctx, profile)).label
    ctx.settings.values["CHROME_PROFILE"] = name
    save_value("CHROME_PROFILE", name)
    return f"From now on I use your {name} profile" if name else "From now on I use my own Chrome"


async def really_playing(ctx, title: str, pid: int) -> None:
    """Asks Ubuntu's media controls, so 'playing' means that sound and picture are moving."""
    start, steady, advert = re.sub(r"\W+", "", title).lower()[:18], 0, 0
    for turn in range(80):
        ours = [p for p in await asyncio.to_thread(players) if re.search(rf"instance_?{pid}\b", p.name)]  # Chrome puts its process number there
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


async def find_videos(query: str) -> list[tuple[str, str]]:
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            page = (await client.get("https://www.youtube.com/results", params={"search_query": query}, headers={"Accept-Language": "en"})).text
    except httpx.HTTPError:
        raise Failed("YouTube isn't answering. Say “try again” in a moment.") from None
    found = []
    for part in page.split('"videoRenderer":{"videoId":"')[1:]:
        title = re.search(r'"title":\{"runs":\[\{"text":("(?:[^"\\]|\\.)*")', part)
        if title and re.fullmatch(r"[\w-]{11}", part[:11]) and part[:11] not in [key for key, _ in found]:
            found.append((part[:11], json.loads(title[1])))
    if not found:
        raise Failed(f"I couldn't find {query} on YouTube.")
    return found[:12]
