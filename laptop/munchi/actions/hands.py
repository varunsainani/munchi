"""Using any app the way a person does: look, find the right thing, press it, check what changed."""

from __future__ import annotations

import asyncio
import logging
import re
import time

from .. import screen
from ..desktop import Window
from ..profiles import may_work_in, profiles, seen_in
from ..screen import Item
from ..words import first_sentence
from .core import SCREEN, Failed, action, choice, text
from .pages import HUMAN, NeedsHuman, is_users_own
from .web import nth_video

NEVER = re.compile(
    r"\b(?:delete|remove|erase|trash|discard|wipe|format|uninstall|buy|purchase|pay|checkout|check out|place (?:your )?order|order now|withdraw|transfer|"
    r"donate|add card|deactivate|close (?:my )?account|log ?out|sign ?out|unsubscribe|empty (?:bin|trash))\b", re.I)
SENDS = re.compile(r"^(?:send|post|publish|share|tweet|reply all|submit)\b", re.I)
MAY_SEND = re.compile(r"\b(?:send|post|publish|share|tweet|reply|submit|message|mail|email|write to|tell|comment)\b", re.I)
log = logging.getLogger("munchi.hands")
WHOLE_SCREEN = re.compile(r"\b(?:screen|display|desktop|laptop|(?:do|can) you see|you (?:are )?see(?:ing)?|looking at|windows? (?:is|are)|open (?:right )?now)\b", re.I)
# These words tell how or where a thing is. Its name alone would lead to the wrong one.
BY_LOOKS = re.compile(
    r"\b(?:red|blue|green|yellow|orange|black|white|pink|purple|grey|gray|brown|picture|photo|image|icon|logo|thumbnail|arrow|cross|corner|"
    r"top|bottom|left|right|middle|above|below|under|next to|beside|first|second|third|fourth|fifth|last|cheapest|biggest|smallest|that has|with the|looks like)\b", re.I)
TERMINAL = re.compile(r"terminal|konsole|xterm|kitty|tilix|alacritty")
NOT_THERE = re.compile(r"\b(?:not|n't|no)\b.{0,30}\b(?:contain|mention|provide|provided|information|include|list|say|specify|specified|show)", re.I)
SCREEN_TOO_DARK = 9  # fewer things than this in a Chrome window means its pages are hidden from us


async def front(ctx) -> Window:
    window = ctx.desktop.active()
    if window is None or TERMINAL.search(window.app):  # then the page Munchi opened last is meant
        last = ctx.recent.last("site", "video", "app", windows=ctx.open_windows())
        there = next((w for w in ctx.desktop.windows() if last and w.id == last.window), None)
        if there and not TERMINAL.search(there.app):
            ctx.desktop.activate(there.id)
            await ctx.sleep(0.3)
            window = there
    if window is None:
        raise Failed("No window is open.")
    if TERMINAL.search(window.app):
        raise Failed("The terminal is in front, and I don't work in there. Open the window you mean first.")
    window = next((w for w in ctx.desktop.windows() if w.id == window.id), window)
    if is_users_own(window):
        await _may_press(ctx, window)
    return window


async def _may_press(ctx, window: Window) -> None:
    """Only in the Chrome profiles the user has listed."""
    opened = next((t for t in ctx.recent.things if t.window == window.id and t.details.get("profile")), None)
    labels = [opened.details["profile"]] if opened else [p.label for p in seen_in(await asyncio.to_thread(screen.buttons, window.pid, window.title), profiles())]
    if labels and not any(may_work_in(ctx.settings.get("HANDS_PROFILES"), label) for label in labels):
        raise Failed(f"This is the {labels[0]} profile. I don't press things in there.")


async def look(ctx, window: Window, just_opened: bool = False, tries: int = 12) -> tuple[list[Item], str]:
    items, words = await asyncio.to_thread(screen.look, window.pid, window.title, ctx.desktop.size())
    for _ in range(tries):  # a page that has just opened describes itself a moment later
        if len(items) >= SCREEN_TOO_DARK or "chrome" not in window.app:
            break
        await ctx.sleep(0.4)
        items, words = await asyncio.to_thread(screen.look, window.pid, window.title, ctx.desktop.size())
    opened = next((t for t in ctx.recent.things if t.window == window.id), None)
    for _ in range(4):  # shops and the like fill in their results after the page has opened
        if "chrome" not in window.app or not (just_opened or opened and time.time() - opened.at < 12):
            break
        size = len(words)
        await ctx.sleep(0.35)
        items, words = await asyncio.to_thread(screen.look, window.pid, window.title, ctx.desktop.size())
        if size > 200 and abs(len(words) - size) < size * 0.05:
            break
    if len(items) < SCREEN_TOO_DARK and "google-chrome" in window.app and "munchi" not in window.app:
        raise Failed("I can open pages in your own Chrome, but I can't see inside them yet. Run “munchi my-chrome” once.")
    if HUMAN.search(words) or any(HUMAN.search(item.name) for item in items):
        raise NeedsHuman
    return items, words


def allowed(item: Item, goal: str) -> None:
    if NEVER.search(item.name):
        raise Failed(f"I don't press “{item.name[:40]}”. That one is yours.")
    if SENDS.match(item.name) and not MAY_SEND.search(goal):
        raise Failed(f"I stopped before “{item.name[:40]}”, because you didn't ask me to send anything.")


def describe(item: Item) -> str:
    return f"{item.kind} “{item.name[:90]}”" + (f" = {item.value[:40]}" if item.value else "")


async def press(ctx, window: Window, item: Item, quick: bool = False) -> bool:
    """Presses it and says whether anything changed."""
    before = screen.fingerprint(*await look(ctx, window)), window.title, {w.id for w in ctx.desktop.windows()}
    if not await asyncio.to_thread(screen.press, item):
        ctx.desktop.click(*item.middle)
    for _ in range(4 if quick else 14):
        await ctx.sleep(0.12 if quick else 0.25)
        now = next((w for w in ctx.desktop.windows() if w.id == window.id), None)
        if now is None or now.title != before[1] or {w.id for w in ctx.desktop.windows()} != before[2]:
            return True
        items, words = await asyncio.to_thread(screen.look, now.pid, now.title, ctx.desktop.size())
        if screen.fingerprint(items, words) != before[0]:
            return True
    return False


async def fill(ctx, window: Window, item: Item, words: str, enter: bool) -> None:
    if item.kind == "password":
        raise Failed("I don't touch passwords. Please type that one yourself.")
    if not await asyncio.to_thread(screen.focus, item):
        ctx.desktop.click(*item.middle)
    await ctx.sleep(0.25)
    active = ctx.desktop.active()
    if not active or active.id != window.id:
        raise Failed("Another window came in front, so I stopped before typing.")
    if item.value:
        ctx.desktop.keys("ctrl+a")
    await asyncio.to_thread(ctx.desktop.type, words)
    if enter:
        ctx.desktop.keys("Return")
        await ctx.sleep(0.8)


async def by_sight(ctx, what: str) -> tuple[int, int, str]:
    """Finds something by looking at the screen, the way a person does. Gives the place and what is written there."""
    if ctx.settings.get("SEE_SCREEN", "yes").lower() == "no":
        raise Failed(f"I can't find “{what}” by name.")
    began, picture = time.monotonic(), await asyncio.to_thread(screen.picture)
    found = await ctx.brain.point(what, picture) if picture else None
    if not found:
        raise Failed(f"I can't see “{what}” on the screen.")
    width, height = ctx.desktop.size()
    x, y, label = round(found[0] * width), round(found[1] * height), found[2]
    log.info("found it by sight in %.1f s", time.monotonic() - began)
    window = await asyncio.to_thread(ctx.desktop.window_at, x, y)
    if window and TERMINAL.search(window.app):
        raise Failed("That is in the terminal, and I don't work in there.")
    if window and is_users_own(window):
        await _may_press(ctx, window)
    return x, y, label


async def press_at(ctx, x: int, y: int, label: str, goal: str) -> tuple[str, bool]:
    """Presses the thing at a place on the screen. Its real name is checked first, whatever the brain called it.
    Gives its name and whether anything changed."""
    window = await asyncio.to_thread(ctx.desktop.window_at, x, y)
    items, words = await asyncio.to_thread(screen.look, window.pid, window.title, ctx.desktop.size()) if window else ([], "")
    there = [i for i in items if i.box[0] <= x < i.box[0] + i.box[2] and i.box[1] <= y < i.box[1] + i.box[3]]
    item = min(there, key=lambda i: i.box[2] * i.box[3], default=None)
    for name in {label, item.name if item else ""} - {""}:
        allowed(Item("button", name, (x, y, 1, 1)), goal)
    before = [(w.id, w.title) for w in ctx.desktop.windows()], screen.fingerprint(items, words)
    ctx.desktop.click(x, y)
    name = (item.name if item and item.name else label or "it")[:60]
    for _ in range(12):
        await ctx.sleep(0.12)
        now = _still(ctx, window)
        if [(w.id, w.title) for w in ctx.desktop.windows()] != before[0] or window and now is None:
            return name, True
        if now and screen.fingerprint(*(await asyncio.to_thread(screen.look, now.pid, now.title, ctx.desktop.size()))) != before[1]:
            return name, True
    return name, False


def _still(ctx, window: Window | None) -> Window | None:
    return next((w for w in ctx.desktop.windows() if window and w.id == window.id), None)


@action(
    "Press one thing on the screen, by its name or by how it looks: 'compose', 'the red bag', 'the first result', 'the picture of the fort', 'the cross in the corner'. Works in every window.", SCREEN,
    name=text("what to press, in the user's own words, with everything they said about it"),
)
async def click(ctx, name: str) -> str:
    if played := await nth_video(ctx, name):
        return played
    found, window = [], None
    try:
        window = await front(ctx)
        async with ctx.step(f"Find “{name[:40]}”"):
            found = [] if BY_LOOKS.search(name) else screen.matching(name, (await look(ctx, window, tries=3))[0])
    except NeedsHuman:
        raise
    except Failed:
        if window is None and not ctx.brain.ready:
            raise
    if found and len({item.name for item in found}) == 1:  # its name is clear, and pressing by name is quickest
        item = found[0]
        allowed(item, f"send {name}")  # the user named this button, so sending is what they asked for
        async with ctx.step(f"Press “{item.name[:40]}”"):
            done = await press(ctx, window, item)
            if not done and not SENDS.match(item.name):  # some pages only listen to a real mouse
                _, done = await press_at(ctx, *item.middle, item.name, f"send {name}")
            if not done:
                raise Failed(f"I pressed “{item.name[:40]}”, but nothing seemed to happen.")
            return f"Pressed {item.name[:50]}"
    async with ctx.step(f"Look for “{name[:40]}”"):
        x, y, label = await by_sight(ctx, name)
    async with ctx.step(f"Press “{(label or name)[:40]}”"):
        pressed, done = await press_at(ctx, x, y, label, f"send {name}")
        if not done:
            raise Failed(f"I pressed “{pressed[:40]}”, but nothing seemed to happen.")
        return f"Pressed {pressed}"


@action(
    "Write something into one field of the window in front.", SCREEN,
    field=text("the name of the field, such as Search or Subject"), words=text("exactly what to write"),
    enter=choice("yes", "no", about="press Enter afterwards, for a search", optional=True),
)
async def fill_in(ctx, field: str, words: str, enter: str = "no") -> str:
    window = await front(ctx)
    async with ctx.step(f"Find the {field} field"):
        items = (await look(ctx, window))[0]
        found = screen.matching(field, items, fields=True)
        blank = [i for i in items if i.kind == "field"]
        if not found and len(blank) == 1:
            found = blank
        if not found:  # it has no name, but it can be seen
            x, y, label = await by_sight(ctx, f"the {field} field, to write in it")
            await press_at(ctx, x, y, label, f"write in {field}")
            active = ctx.desktop.active()
            if not active or active.id != window.id:
                raise Failed(f"I can't see a field called {field}.")
            if re.search(r"password|passcode|\bpin\b", f"{field} {label}", re.I):
                raise Failed("I don't touch passwords. Please type that one yourself.")
            await asyncio.to_thread(ctx.desktop.type, words)
            if enter == "yes":
                ctx.desktop.keys("Return")
            return f"Written in {(label or field)[:40]}"
    async with ctx.step("Write it"):
        await fill(ctx, window, found[0], words, enter == "yes")
    return f"Written in {found[0].name[:40] or field}"


@action(
    "Look at the screen and answer a question about it: what is on it, what a page says, a price, a name, a result, or a summary. Works for every window.", SCREEN,
    question=text("the user's question about what is on the screen"),
)
async def read_screen(ctx, question: str) -> str:
    window = ctx.desktop.active()
    async with ctx.step("Look at the screen"):
        words, title, began = "", window.title if window else "", time.monotonic()
        picture = await asyncio.to_thread(screen.picture) if ctx.settings.get("SEE_SCREEN", "yes").lower() != "no" else b""
        if window and not (picture and WHOLE_SCREEN.search(question)):  # for the screen as a whole the picture says it all
            try:
                await look(ctx, window, tries=3 if picture else 12)
            except Failed:
                pass  # its words can't be read, but the picture still shows it
            words = (await asyncio.to_thread(screen.look, window.pid, window.title, ctx.desktop.size(), True))[1]
        log.info("looked at the screen in %.1f s: %s letters, %s", time.monotonic() - began, len(words), "a picture" if picture else "no picture")
        if len(words) < 20 and not picture:
            raise Failed("I can't see anything I could read.")
    async with ctx.step("Work out the answer"):
        about = lambda: ctx.brain.about_page(question, title, screen.about(question, words), picture, ctx.windows_now())  # noqa: E731
        answer = await about()
        opened = next((t for t in ctx.recent.things if window and t.window == window.id), None)
        if NOT_THERE.search(answer) and opened and time.time() - opened.at < 20:
            await ctx.sleep(1.5)  # perhaps the page wasn't complete yet
            words = (await asyncio.to_thread(screen.look, window.pid, window.title, ctx.desktop.size(), True))[1]
            picture = await asyncio.to_thread(screen.picture) if picture else b""
            answer = await about()
    ctx.page("On the screen", answer)
    return first_sentence(answer)[:140]


STEPS = 12


@action(
    "Do a task inside the app or website in front that needs several presses or reading what is there, and that no other function covers. "
    "For example: open the first result, play the second video, write a new note in this app, find something on this website. "
    "Open the app or website with its own function first.", SCREEN,
    goal=text("the whole task in one or two sentences, with every detail the user gave"),
)
async def operate(ctx, goal: str) -> str:
    if played := await nth_video(ctx, goal):
        return played
    done, stuck, title = [], 0, None
    for _ in range(STEPS):
        window = await front(ctx)
        items, words = await look(ctx, window, just_opened=title not in (None, window.title))
        title = window.title
        shown = items[:130]
        # The list of names is quicker. The picture helps where an app names little, or when pressing by name led nowhere.
        picture = await asyncio.to_thread(screen.picture) if (len(items) < 25 or stuck) and ctx.settings.get("SEE_SCREEN", "yes").lower() != "no" else b""
        moves = await ctx.brain.next_move(goal, window.title, [describe(i) for i in shown], words, done, picture)
        for turn, (move, args) in enumerate(moves):
            if move == "finished":
                if turn:
                    break  # look again before believing it
                answer = str(args.get("result") or "Done")
                if len(answer) > 90:
                    ctx.page("Done", answer)
                return answer[:140]
            if move == "give_up":
                raise Failed(str(args.get("reason") or "I couldn't do that here."))
            if move == "scroll":
                async with ctx.step("Scroll"):
                    ctx.desktop.scroll(args.get("way") != "up")
                    await ctx.sleep(0.6)
                done.append(f"scrolled {args.get('way', 'down')}")
                break
            if move == "press_spot":
                width, height = ctx.desktop.size()
                x, y, label = round(float(args.get("x", 0)) * width / 1000), round(float(args.get("y", 0)) * height / 1000), str(args.get("label", ""))
                there = await asyncio.to_thread(ctx.desktop.window_at, x, y)
                if there and there.id != window.id:
                    done.append(f"“{label[:40]}” is in another window")
                    stuck += 1
                    break
                async with ctx.step(f"Press “{label[:34]}”"):
                    label, changed = await press_at(ctx, x, y, label, goal)
                stuck = 0 if changed else stuck + 1
                done.append(f"pressed the spot “{label[:60]}” -> {'the screen changed' if changed else 'nothing changed'}")
                if changed and args.get("last") == "yes" and turn == len(moves) - 1:
                    return f"Pressed {label}"
                break
            number = int(args.get("number", -1))
            if not 0 <= number < len(shown):
                stuck += 1
                done.append(f"chose number {number}, which does not exist")
                break
            item = shown[number]
            if turn:  # the screen may have moved on since the list was made
                now = [i for i in (await look(ctx, await front(ctx)))[0] if (i.kind, i.name) == (item.kind, item.name)]
                if not now:
                    break
                item = now[0]
            if move == "press":
                allowed(item, goal)
                async with ctx.step(f"Press “{item.name[:34]}”"):
                    changed = await press(ctx, window, item, quick=len(moves) > 1)
                stuck = 0 if changed else stuck + 1
                done.append(f"pressed {item.kind} “{item.name[:60]}” -> {'the screen changed' if changed else 'nothing changed'}")
                if changed and args.get("last") == "yes" and turn == len(moves) - 1:
                    return f"Opened {item.name[:60]}" if item.kind in ("link", "heading", "item") else f"Pressed {item.name[:60]}"
            elif item.kind in ("field", "password"):
                words_to_write = str(args.get("words", ""))
                async with ctx.step(f"Write in {item.name[:24] or 'the field'}"):
                    await fill(ctx, window, item, words_to_write, args.get("enter") == "yes")
                done.append(f"wrote “{words_to_write[:60]}” in {item.kind} “{item.name[:40]}”" + (" and pressed Enter" if args.get("enter") == "yes" else ""))
            else:
                stuck += 1
                done.append(f"“{item.name[:40]}” is not a field")
                break
        if stuck >= 3:
            break
    raise Failed("I tried a few ways, but I couldn't finish that here.")
