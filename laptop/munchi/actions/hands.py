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
        opened = next((t for t in ctx.recent.things if t.window == window.id and t.details.get("profile")), None)
        labels = [opened.details["profile"]] if opened else [p.label for p in seen_in(await asyncio.to_thread(screen.buttons, window.pid, window.title), profiles())]
        if labels and not any(may_work_in(ctx.settings.get("HANDS_PROFILES"), label) for label in labels):
            raise Failed(f"This is the {labels[0]} profile. I don't press things in there.")
    return window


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


@action("Press one button, link, tab or menu in the window in front, by its name.", SCREEN, name=text("the words on it, as the user said them"))
async def click(ctx, name: str) -> str:
    if played := await nth_video(ctx, name):
        return played
    window = await front(ctx)
    async with ctx.step(f"Find “{name}”"):
        found = screen.matching(name, (await look(ctx, window))[0])
    if not found:  # "the first one" is not a name, so look and decide
        return await operate(ctx, f"press or open: {name}")
    async with ctx.step(f"Choose “{name}”"):
        different = list(dict.fromkeys(item.name for item in found))
        item = found[0]
        if len(different) > 1:
            picked = await ctx.ask(f"Which {name}?", [n[:40] for n in different[:5]])
            item = next(i for i in found if i.name == different[picked])
    allowed(item, f"send {name}")  # the user named this button, so sending is what they asked for
    async with ctx.step(f"Press “{item.name[:40]}”"):
        if not await press(ctx, window, item):
            raise Failed(f"I pressed “{item.name[:40]}”, but nothing seemed to happen.")
    return f"Pressed {item.name[:50]}"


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
        if not found:
            raise Failed(f"I can't see a field called {field}.")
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
        moves = await ctx.brain.next_move(goal, window.title, [describe(i) for i in shown], words, done)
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
