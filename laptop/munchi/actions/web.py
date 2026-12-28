"""Websites, searches and videos, in Munchi's own Chrome window."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from urllib.parse import quote_plus, urlsplit

import httpx

from .. import host, screen
from ..config import save_value
from ..desktop import Window, launch
from ..profiles import Profile, closest, matching, may_work_in, profiles
from ..recent import KIND_WORDS, PAGES, Thing
from .system import players, tell_player
from .core import QUIET, WEB, Failed, action, choice, text
from .pages import NeedsHuman, close_page, close_tab, is_users_own, loaded, page_title, same_site, show_tab, site_of

SITES = {
    "youtube": "https://www.youtube.com", "google": "https://www.google.com", "gmail": "https://mail.google.com",
    "whatsapp": "https://web.whatsapp.com", "facebook": "https://www.facebook.com", "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com", "github": "https://github.com", "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com", "google calendar": "https://calendar.google.com", "calendar": "https://calendar.google.com",
    "google maps": "https://maps.google.com", "maps": "https://maps.google.com", "wikipedia": "https://en.wikipedia.org",
    "chatgpt": "https://chatgpt.com", "netflix": "https://www.netflix.com", "daraz": "https://www.daraz.pk",
    "x": "https://x.com", "twitter": "https://x.com", "reddit": "https://www.reddit.com", "dawn": "https://www.dawn.com",
}
# Where each site keeps its own search, so "open Wikipedia and find Lahore" is one step and not ten.
FINDS = {
    "wikipedia": "https://en.wikipedia.org/w/index.php?title=Special:Search&go=Go&search={q}", "youtube": "https://www.youtube.com/results?search_query={q}",
    "google": "https://www.google.com/search?q={q}", "google maps": "https://www.google.com/maps/search/{q}", "maps": "https://www.google.com/maps/search/{q}",
    "google images": "https://www.google.com/search?tbm=isch&q={q}", "images": "https://www.google.com/search?tbm=isch&q={q}",
    "google news": "https://news.google.com/search?q={q}", "google scholar": "https://scholar.google.com/scholar?q={q}", "github": "https://github.com/search?q={q}",
    "daraz": "https://www.daraz.pk/catalog/?q={q}", "amazon": "https://www.amazon.com/s?k={q}", "olx": "https://www.olx.com.pk/items/q-{q}",
    "linkedin": "https://www.linkedin.com/search/results/all/?keywords={q}", "facebook": "https://www.facebook.com/search/top?q={q}", "reddit": "https://www.reddit.com/search/?q={q}",
    "x": "https://x.com/search?q={q}", "twitter": "https://x.com/search?q={q}", "stack overflow": "https://stackoverflow.com/search?q={q}", "imdb": "https://www.imdb.com/find/?q={q}",
    "spotify": "https://open.spotify.com/search/{q}", "pinterest": "https://www.pinterest.com/search/pins/?q={q}", "gmail": "https://mail.google.com/mail/u/0/#search/{q}",
    "google drive": "https://drive.google.com/drive/search?q={q}", "drive": "https://drive.google.com/drive/search?q={q}", "coursera": "https://www.coursera.org/search?query={q}",
    "dictionary": "https://www.merriam-webster.com/dictionary/{q}", "translate": "https://translate.google.com/?sl=auto&tl=en&text={q}",
}


def search_address(site: str, query: str) -> str | None:
    site = re.sub(r"^(?:the )|(?:\s+(?:website|site|app))$|\.(?:com|org|pk|net)$", "", site.strip().lower()).strip()
    if site in FINDS:
        return FINDS[site].format(q=quote_plus(query))
    home = address_for(site)
    return f"https://www.google.com/search?q={quote_plus(query)}+site%3A{urlsplit(home).netloc.removeprefix('www.')}" if home else None


ADDRESS = re.compile(r"^(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})(/\S*)?$", re.I)


def address_for(site: str) -> str | None:
    site = site.strip().lower().removeprefix("the ").removesuffix(" website").strip(" .")
    site = re.sub(r"\s+dot\s+", ".", site)
    if site in SITES:
        return SITES[site]
    found = ADDRESS.match(site)
    return f"https://{found[1]}{found[2] or ''}" if found else None


def profile_in(words: str) -> str:
    """The name of a Chrome profile in what was said, if there is one: 'open the cipher window'."""
    said = set(re.findall(r"[a-z0-9]{4,}", words.lower())) - {"open", "window", "chrome", "profile", "google", "search", "work"}
    for profile in profiles():
        if said & set(re.findall(r"[a-z0-9]{4,}", f"{profile.name} {profile.person} {profile.full}".lower())):
            return next(iter(said & set(re.findall(r"[a-z0-9]{4,}", f"{profile.name} {profile.person} {profile.full}".lower()))))
    return ""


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
    chosen = [profile for profile in found if may_work_in(ctx.settings.get("HANDS_PROFILES"), profile.label)]
    if len(found) == 1 or len(chosen) == 1:  # of several alike, the one the user lets Munchi work in
        return (chosen or found)[0]
    people = [profile.person for profile in found]
    same_name = len({profile.name for profile in found}) == 1 and all(people) and len(set(people)) == len(people)
    # Five buttons that all say the same name help nobody, so show what is different.
    return found[await ctx.ask(f"Which {said} profile?", (people if same_name else [profile.label for profile in found])[:5])]


def ours(ctx, url: str, chosen: Profile | None, blank: bool = True) -> Thing | None:
    """The page of this site that Munchi opened earlier, or an empty window it opened for the next page."""
    open_now, label = ctx.open_windows(), chosen.label if chosen else ""
    for thing in ctx.recent.things:
        if thing.kind in ("site", "video") and thing.window in open_now and thing.details.get("profile", "") == label:
            if thing.details.get("blank") and blank or same_site(thing.details.get("url", ""), url):
                return thing
    return None


async def show_page(ctx, url: str, chosen: Profile | None, another: str = "no") -> tuple[Window, Profile | None]:
    """Opens a page as a tab in Munchi's Chrome window. An earlier page of the same site makes room for it, unless another one is wanted."""
    old = ours(ctx, url, chosen)
    if old and another != "no" and not old.details.get("blank"):
        old = None
    home = _home(ctx, chosen) if another != "window" else None
    window = await _new_tab(ctx, home, chosen, url) if home else None
    if window is None:
        window, chosen = await _new_page(ctx, url, chosen)
        ctx.recent.beside = another == "window"
    if old:
        place = old.details.get("place", "")
        if old.window != window.id and place:
            ctx.desktop.tile(window.id, place) if place in ("left", "right") else ctx.desktop.maximise(window.id)
            ctx.recent.place = place
        await close_page(ctx, old)
        ctx.recent.drop(old)
        ctx.desktop.activate(window.id)
    return _now(ctx, window), chosen


def _home(ctx, chosen: Profile | None) -> int:
    """The Chrome window Munchi opened in this profile. The user's own windows are never used."""
    open_now = {w.id for w in ctx.desktop.windows() if is_users_own(w)}
    return next((t.window for t in ctx.recent.things if chosen and t.kind in PAGES and t.window in open_now and t.details.get("profile") == chosen.label), 0)


TABS = asyncio.Lock()  # two pages at once would be counted wrongly


async def _new_tab(ctx, wid: int, chosen: Profile, url: str = "") -> Window | None:
    """A new tab in that window. None if it didn't arrive there."""
    async with TABS:
        window = next(w for w in ctx.desktop.windows() if w.id == wid)
        before = len((await asyncio.to_thread(screen.tab_names, window.pid, window.title))[0])
        ctx.desktop.activate(wid)
        try:
            await ctx.wait_until(lambda: (a := ctx.desktop.active()) and a.id == wid, "Chrome", 2)
            if not before:
                return None
            if url:  # Chrome puts it into the window that was used last
                launch("google-chrome", f"--profile-directory={chosen.folder}", url)
            else:
                ctx.desktop.keys("ctrl+t")
            for _ in range(50):
                await ctx.sleep(0.08)
                window = _now(ctx, window)
                if len((await asyncio.to_thread(screen.tab_names, window.pid, window.title))[0]) > before:
                    break
            else:
                return None
        except Failed:
            return None
    if url:
        await loaded(ctx, wid, url, site_of(url))
    return _now(ctx, window)


def remember(ctx, kind: str, name: str, window: Window, chosen: Profile | None, **details):
    beside, ctx.recent.beside = ctx.recent.beside, False
    return ctx.recent.add(kind, name, window.id, profile=chosen.label if chosen else "", title=page_title(window), beside=beside, **details)


async def own_window(ctx, page: Thing) -> Window:
    """Moves one of several tabs into a window of its own, so it can stand on one side of the screen."""
    chosen = next((p for p in profiles() if p.label == page.details.get("profile")), None)
    window, chosen = await _new_page(ctx, page.details["url"], chosen)
    await close_page(ctx, page)
    page.window = window.id
    ctx.recent.things.appendleft(page)
    return window


async def open_blank(ctx, profile: str = "", tab: bool = False, window: bool = False) -> bool:
    """Chrome, ready for the next page. With `tab`, a new tab if Munchi's window is open, with `window` always a new window. True if it was only brought forward."""
    chosen = await pick_profile(ctx, usual(ctx, profile)) if usual(ctx, profile) else None
    home = _home(ctx, chosen) if not window else 0
    if home and not tab:
        ctx.desktop.activate(home)
        return True
    shown = await _new_tab(ctx, home, chosen) if home else None
    if shown is None:
        shown = await open_in_profile(ctx, chosen) if chosen else await ctx.browser.show(ctx, "https://www.google.com/", fresh=True)
    remember(ctx, "site", "New tab", shown, chosen, url="chrome://newtab", blank=True)
    return False


async def _new_page(ctx, url: str, chosen: Profile | None) -> tuple[Window, Profile | None]:
    """In the chosen profile, or in Munchi's own Chrome. Google distrusts a new Chrome, so it goes to a profile the user allowed."""
    google = site_of(url) == "google.com"
    if not chosen and google and "google.com" in ctx.browser.refused:
        chosen = _first_allowed(ctx)
    if chosen:
        return await open_in_profile(ctx, chosen, url), chosen
    try:
        return await ctx.browser.show(ctx, url, fresh=True), None
    except NeedsHuman:
        chosen = _first_allowed(ctx) if google else None
        if not chosen:
            raise
        ctx.browser.refused.add("google.com")
        if left := ctx.browser.window_of(ctx, "google.com"):
            ctx.desktop.close(left.id)
        return await open_in_profile(ctx, chosen, url), chosen


def _first_allowed(ctx) -> Profile | None:
    return next((p for name in allowed_names(ctx) for p in profiles() if p.label.lower() == name.lower()), None)


async def open_in_profile(ctx, profile: Profile, url: str = "") -> Window:
    """Opens a page in the user's own Chrome, in a window of its own, so their tabs are never touched."""
    window = await _profile_window(ctx, profile, url)
    if not url:
        return window
    await loaded(ctx, window.id, url, site_of(url))
    window = _now(ctx, window)
    if (await asyncio.to_thread(screen.tabs, window.pid, window.title))[0] > 1:
        # That profile wasn't open yet, so Chrome brought the user's old tabs back and added the page to them.
        shared, window = window, await _profile_window(ctx, profile, url)
        await close_tab(ctx, shared, url)
        ctx.desktop.activate(window.id)
        await loaded(ctx, window.id, url, site_of(url))
    return _now(ctx, window)


def _now(ctx, window: Window) -> Window:
    """The same window with the title it has at this moment."""
    return next((w for w in ctx.desktop.windows() if w.id == window.id), window)


async def _profile_window(ctx, profile: Profile, url: str) -> Window:
    before = {w.id for w in ctx.desktop.windows()}
    launch("google-chrome", f"--profile-directory={profile.folder}", "--new-window", *([url] if url else []))
    fresh = lambda: [w for w in ctx.desktop.windows() if w.id not in before and is_users_own(w)]  # noqa: E731
    await ctx.wait_until(fresh, f"your {profile.label} profile", 40)
    window = fresh()[0]
    ctx.desktop.activate(window.id)
    return window


def usual(ctx, profile: str) -> str:
    """The profile the user named, or the one they chose to always use."""
    wanted = profile or ctx.settings.get("CHROME_PROFILE") or allowed_names(ctx)[0]
    return "" if re.fullmatch(OWN, wanted.lower().strip()) else wanted


def allowed_names(ctx) -> list[str]:
    return [one.strip() for one in ctx.settings.get("HANDS_PROFILES").split("|") if one.strip()] or [""]


OWN = r"(?:your|munchi'?s?)(?: own)?(?: chrome)?(?: profile)?|own|munchi"
ANOTHER = choice(
    "yes", "no", "window", optional=True,
    about="yes: they say another, a second or a new tab. window: only if they ask for a separate or new WINDOW, or for the page next to another one, on one side of the screen")
PROFILE = text("one of the user's own Chrome profiles, only if they name one or say 'there' about it: the name as spoken", optional=True)


@action(
    "Open a website.", WEB,
    site=text("the site name such as YouTube, or its address such as bbc.com"),
    browser=choice("chrome", "firefox", about="only if the user names one", optional=True),
    profile=PROFILE, another=ANOTHER,
)
async def open_website(ctx, site: str, browser: str = "chrome", profile: str = "", another: str = "no") -> str:
    url = address_for(site)
    if not url:
        raise Failed(f"I don't know the address of {site}.")
    site = re.sub(r"^www\.|\.(?:com|org|net|pk)$", "", re.sub(r"^https?://|/.*$", "", site)) or site
    if browser == "firefox":
        async with ctx.step(f"Open {site} in Firefox"):
            before = {w.id for w in ctx.desktop.windows()}
            launch("firefox", "--new-window", url)
            fresh = lambda: [w for w in ctx.desktop.windows() if "firefox" in w.app and w.id not in before]  # noqa: E731
            await ctx.wait_until(fresh, "Firefox", 40)
            ctx.recent.add("site", site, fresh()[0].id, url=url, browser="firefox")
        return f"{site} is open in Firefox"
    named, profile = bool(profile), usual(ctx, profile)
    chosen = await pick_profile(ctx, profile) if profile else None
    where = f" in your {chosen.label} profile" if chosen and named else ""
    if another == "no" and (there := ours(ctx, url, chosen, blank=False)):
        if await show_tab(ctx, there):
            ctx.recent.touch(there)
            return f"{site} is in front{where}"
        ctx.recent.drop(there)  # the user closed that tab
    async with ctx.step(f"Open {site}" + (f" in {chosen.label}" if where else "")):
        window, chosen = await show_page(ctx, url, chosen, another)
    remember(ctx, "site", site, window, chosen, url=url)
    return f"{site} is open{where}"


@action(
    "Open one of the user's own Chrome profiles in a window, without a website. Also for 'open a Chrome profile' without a name.", WEB,
    profile=text("the profile name as spoken. Leave out if they name none", optional=True),
)
async def open_chrome_profile(ctx, profile: str = "") -> str:
    if not profile or re.fullmatch(r"(?:a |my |the |one |another )?(?:google )?(?:chrome )?profiles?|chrome", profile.strip(), re.I):
        names = [name for name in allowed_names(ctx) if name] or [p.label for p in profiles()][:5]
        if not names:
            raise Failed("I can't find your Chrome profiles.")
        profile = names[await ctx.ask("Which profile?", names[:5])] if len(names) > 1 else names[0]
    chosen = await pick_profile(ctx, profile)
    async with ctx.step(f"Open {chosen.label}"):
        await open_blank(ctx, chosen.label)
    return f"Your {chosen.label} profile is open"


@action(
    "Open a website directly at the results for something: 'open Daraz and look for earbuds', 'find Lahore on Wikipedia'. Much faster than opening the site first.", WEB,
    site=text("the site name, such as Wikipedia, Daraz, Amazon or GitHub, or its address"), query=text("what to look for, without words like 'the page about'"), profile=PROFILE, another=ANOTHER,
)
async def search_site(ctx, site: str, query: str, profile: str = "", another: str = "no") -> str:
    url = search_address(site, query)
    if not url:
        raise Failed(f"I don't know the address of {site}.")
    named, profile = bool(profile), usual(ctx, profile)
    chosen = await pick_profile(ctx, profile) if profile else None
    async with ctx.step(f"Find {query} on {site}"):
        window, chosen = await show_page(ctx, url, chosen, another)
    remember(ctx, "site", site, window, chosen, url=url, query=query)
    return f"Here is {query} on {site}" + (f", in your {chosen.label} profile" if chosen and named else "")


@action(
    "Search the web, YouTube or Google Maps.", WEB,
    query=text("what to look for"), where=choice("google", "youtube", "maps", optional=True), profile=PROFILE, another=ANOTHER,
)
async def search(ctx, query: str, where: str = "google", profile: str = "", another: str = "no") -> str:
    q = quote_plus(query)
    url = {"google": f"https://www.google.com/search?q={q}", "youtube": f"https://www.youtube.com/results?search_query={q}",
           "maps": f"https://www.google.com/maps/search/{q}"}[where]
    profile = usual(ctx, profile)
    chosen = await pick_profile(ctx, profile) if profile else None
    async with ctx.step(f"Search {where.capitalize()} for {query}"):
        window, chosen = await show_page(ctx, url, chosen, another)
    remember(ctx, "site", f"{where} search", window, chosen, url=url, query=query)
    return f"Here's what I found for {query}"


SOME_SONG = re.compile(r"(?:(?:a|any|some|the|one|good|nice|youtube|random) )*(?:song|songs|music|video|videos|something)?", re.I)


@action("Find a song or video on YouTube and play it. Always use this to play something, also for just 'play a song'. It opens YouTube by itself.", WEB, query=text("the song, video, singer or channel. 'song' if they name none"), profile=PROFILE, another=ANOTHER)
async def play_video(ctx, query: str, profile: str = "", another: str = "no") -> str:
    if SOME_SONG.fullmatch(query.strip()):
        query = "coke studio pakistan best songs"  # nothing was named, so something most people here enjoy
    async with ctx.step(f"Find {query} on YouTube"):
        found = await find_videos(query)
    return await _play(ctx, found[0], query, usual(ctx, profile), [found[0][0]], another)


NTH = re.compile(r"\b(?P<n>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|top)\s+(?:youtube\s+)?(?:video|song|one|result|clip)\b", re.I)


async def nth_video(ctx, said: str) -> str | None:
    """'Play the first video' after a YouTube search or song. None if that is not what is on the screen."""
    found, last = NTH.search(said), ctx.recent.last("site", "video", windows=ctx.open_windows())
    if not found or not last or "youtube.com" not in last.details.get("url", "") or not last.details.get("query"):
        return None
    place = {"f": 0, "1": 0, "t": 0, "s": 1, "2": 1}.get(found["n"][0].lower(), 0)
    place = {"third": 2, "3rd": 2, "fourth": 3, "4th": 3, "fifth": 4, "5th": 4}.get(found["n"].lower(), place)
    async with ctx.step(f"Find the {found['n'].lower()} video"):
        videos = await find_videos(last.details["query"])
    video = videos[min(place, len(videos) - 1)]
    if last.kind == "video" and last.details.get("video") == video[0]:
        return f"{video[1][:60]} is already on"
    return await _play(ctx, video, last.details["query"], last.details.get("profile", ""), [video[0]])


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


async def _play(ctx, video: tuple[str, str], query: str, profile: str, seen: list[str], another: str = "no") -> str:
    key, title = video
    url = f"https://www.youtube.com/watch?v={key}"
    before = ctx.recent.last("video", windows=ctx.open_windows())
    chosen = await pick_profile(ctx, profile) if profile else None
    async with ctx.step(f"Open it in {chosen.label}" if chosen else "Press play"):
        window, chosen = await show_page(ctx, url, chosen, another)
        if before and before.window and before in ctx.recent.things:
            await close_page(ctx, before)  # two songs at once help nobody
        remember(ctx, "video", title, window, chosen, url=url, video=key, query=query, seen=seen)
        await really_playing(ctx, title, window.pid)
    return f"Playing {title[:60]}"


@action(
    "Open the last website, video, app or file again, for example after it was closed or in another Chrome profile.", WEB,
    what=text("which one, if the user names it", optional=True), profile=PROFILE,
)
async def open_again(ctx, what: str = "", profile: str = "") -> str:
    kinds = next((kind for kind, words in KIND_WORDS.items() if what.lower().removeprefix("the ") in words), None)
    last = (ctx.recent.named(what) if what and not kinds else None) or ctx.recent.last(*([kinds] if kinds else ["video", "site", "app", "file", "document", "code"]))
    if not last:
        raise Failed("I haven't opened anything yet.")
    if last.window in ctx.open_windows() and not profile:  # it was never closed, so bring it back
        await show_tab(ctx, last)
        if last.kind == "video" and (paused := [p for p in players() if p.name == ctx.last_player and not p.playing]):
            tell_player(paused[0], "Play")
        return f"{last.name[:60]} is in front again"
    if last.kind == "video":
        return await _play(ctx, (last.details["video"], last.name), last.details["query"], usual(ctx, profile) or last.details.get("profile", ""), last.details["seen"])
    if last.kind == "app":
        from .apps import open_app

        return await open_app(ctx, last.name)
    if last.kind in ("file", "document", "code"):
        from .apps import open_path

        async with ctx.step(f"Open {last.name}"):
            open_path(Path(last.details["path"]))
        return f"{last.name} is open"
    where = usual(ctx, profile) or last.details.get("profile", "")
    chosen = await pick_profile(ctx, where) if where else None
    async with ctx.step(f"Open {last.name}"):
        window, chosen = await show_page(ctx, last.details["url"], chosen)
    remember(ctx, "site", last.name, window, chosen, **{k: v for k, v in last.details.items() if k not in ("profile", "title", "place")})
    return f"{last.name} is open" + (f" in your {chosen.label} profile" if chosen else "")


@action(
    "Choose which Chrome Munchi uses from now on, when the user says to always use one of their profiles, or Munchi's own again.", QUIET,
    profile=text("the profile name as spoken, or 'munchi' for Munchi's own Chrome"),
)
async def use_profile(ctx, profile: str) -> str:
    if re.fullmatch(OWN, profile.lower().strip()):
        name = "munchi"
    else:
        name = (await pick_profile(ctx, profile)).label
    ctx.settings.values["CHROME_PROFILE"] = name
    save_value("CHROME_PROFILE", name)
    return "From now on I use my own Chrome" if name == "munchi" else f"From now on I use your {name} profile"


async def really_playing(ctx, title: str, pid: int) -> None:
    """Asks Ubuntu's media controls, so 'playing' means that sound and picture are moving."""
    start, steady, advert = re.sub(r"\W+", "", title).lower()[:18], 0, 0
    for turn in range(80):
        ours = [p for p in await asyncio.to_thread(players) if host.plays_in(p, pid)]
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
