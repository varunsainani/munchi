"""Messages in the user's own Slack and Gmail, written the way a person would write them.

Names are easily misheard, so nothing is written before the right chat is open, the text
is read back from the message box, and the user says yes before it goes.
A message is sent once or not at all.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from urllib.parse import quote

from .. import screen
from ..config import Contact, save_contact
from ..words import likeness
from .core import SCREEN, Failed, action, choice, text
from .pages import close_page
from .web import pick_profile, remember, show_page, usual

SLACK_TITLE = re.compile(r"^(?:[*!•]\s*|\(\d+\)\s*)*(?P<name>.+?) \((?P<kind>[^()]+)\) - (?P<place>.+?)(?: - \d+ new items?)? - Slack$")
APPS = {"slack": "Slack", "email": "email", "whatsapp": "WhatsApp", "telegram": "Telegram"}
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def same_person(said: str, shown: str) -> bool:
    """'Zohaib' is Zohaib Khan, and 'Khan' is too. Every word that was said has to be there."""
    words = re.findall(r"\w+", re.sub(r"\b(?:the|my|channel|group|on|in|slack)\b", " ", said.lower()))
    there = re.findall(r"\w+", shown.lower())
    return bool(words) and all(max((likeness(word, other) for other in there), default=0) >= 80 for word in words)


async def _in_front(ctx, wid: int) -> None:
    active = ctx.desktop.active()
    if not active or active.id != wid:
        raise Failed("Another window came in front, so I sent nothing.")


async def _box(ctx, wid: int) -> str:
    """What the message box holds right now. Empty if there is nothing in it."""
    mark = f"munchi-{uuid.uuid4().hex}"
    await asyncio.to_thread(ctx.desktop.copy, mark)
    await _in_front(ctx, wid)
    ctx.desktop.keys("ctrl+a")
    await ctx.sleep(0.08)
    ctx.desktop.keys("ctrl+c")
    await ctx.sleep(0.2)
    held = await asyncio.to_thread(ctx.desktop.copied)
    return "" if held == mark else held.strip()


def _alike(one: str, other: str) -> bool:
    plain = lambda t: re.sub(r"[\W_]+", "", t).lower()  # noqa: E731  # apps turn quotes and smileys into others
    return plain(one) == plain(other) or likeness(one, other) >= 95


async def agreed(ctx, app: str, name: str, message: str) -> None:
    """Reads the message to the user and waits for a spoken yes. Anything else, silence too, means it is not sent."""
    if ctx.settings.get("CONFIRM_SENDING", "yes").lower() == "no":
        return await last_moment(ctx, name)
    short = message if len(message) <= 260 else message[:240].rsplit(" ", 1)[0] + " ... and so on"
    if await ctx.ask(f"To {name}, by {APPS[app]}: “{short}” Shall I send this?", ["Yes, send it", "No, don't send it"]):
        raise Failed("Okay, I didn't send it.")


async def last_moment(ctx, name: str) -> None:
    """The user can still say stop. Then this is cancelled. While somebody speaks, the count stands still."""
    seconds = min(max(int(float(ctx.settings.get("SEND_DELAY", "4") or 4)), 0), 15)
    for left in range(seconds, 0, -1):
        ctx.note(f"Sending to {name} in {left}. Say “stop” to keep it back")
        await ctx.sleep(1)
        while ctx.somebody_speaks:
            await ctx.sleep(0.1)


async def _write_and_send(ctx, wid: int, app: str, name: str, message: str) -> None:
    kept = await asyncio.to_thread(ctx.desktop.keep_copied)
    written = sent = False
    try:
        async with ctx.step(f"Write to {name}"):
            if await _box(ctx, wid):
                ctx.desktop.keys("End")
                raise Failed(f"There is already an unfinished message to {name}. I left it as it is.")
            await asyncio.to_thread(ctx.desktop.copy, message)
            await _in_front(ctx, wid)
            ctx.desktop.keys("ctrl+v")
            written = True
            await ctx.sleep(0.4)
            if not _alike(await _box(ctx, wid), message):
                raise Failed("The message didn't land in the box as it should, so I didn't send it.")
            ctx.desktop.keys("End")
        ctx.card(app, name, message, "sending")
        await agreed(ctx, app, name, message)
        async with ctx.step(f"Send it to {name}"):
            ctx.desktop.activate(wid)  # something else may have been opened while the question stood
            await ctx.sleep(0.3)
            if not _alike(await _box(ctx, wid), message):
                raise Failed("The message in the box has changed, so I didn't send it.")
            ctx.desktop.keys("End")
            sent = True  # from here on it must never be sent again
            ctx.desktop.keys("Return")
            await ctx.sleep(0.7)
            if await _box(ctx, wid):
                raise Failed(f"I pressed send, but the message still stands in the box. Have a look at {app.capitalize()}.")
        ctx.card(app, name, message, "sent")
    except BaseException:
        ctx.card(app, name, message, "failed")
        active = ctx.desktop.active()
        if written and not sent and active and active.id == wid:
            ctx.desktop.keys("ctrl+a", "BackSpace")
        raise
    finally:
        await asyncio.to_thread(ctx.desktop.give_back, kept)


async def slack(ctx, to: str, message: str) -> str:
    from .apps import bring_up, find_app

    app = await find_app(ctx, "slack")
    async with ctx.step("Open Slack"):
        wid = await bring_up(ctx, app)
        ctx.recent.add("app", "Slack", wid, was_open=True)
    title = lambda: next((w.title for w in ctx.desktop.windows() if w.id == wid), "")  # noqa: E731
    async with ctx.step(f"Find {to}"):
        await _in_front(ctx, wid)
        before = title()
        ctx.desktop.keys("Escape", "ctrl+k")
        await ctx.sleep(0.6)
        await asyncio.to_thread(ctx.desktop.type, to)
        await ctx.sleep(1.3)
        await _in_front(ctx, wid)
        ctx.desktop.keys("Return")
        for _ in range(16):
            await ctx.sleep(0.2)
            found = SLACK_TITLE.match(title())
            if found and (title() != before or same_person(to, found["name"])):
                break
        if not found or title() == before and not same_person(to, found["name"]):
            ctx.desktop.keys("Escape")
            raise Failed(f"I can't find {to} in Slack.")
    name, place = found["name"], found["place"]
    if not same_person(to, name) and await ctx.ask(f"Slack found “{name}”. Is that who you mean?", [f"Yes, {name}", "No, don't send it"]):
        raise Failed("Okay, I sent nothing.")
    await _write_and_send(ctx, wid, "slack", name, message)
    ctx.recent.add("person", name)
    ctx.recent.add("message", message)
    return f"Sent to {name} in {place} on Slack"


def spoken_address(said: str) -> str:
    """'nadia dot khan at gmail dot com' is an address."""
    said = said.strip().lower()
    if found := ADDRESS.search(said):
        return found[0]
    said = re.sub(r"\s+at the rate(?: of)?\s+|\s+at\s+", "@", said)
    said = re.sub(r"\s+dot\s+", ".", said)
    said = re.sub(r"\s+(?:underscore)\s+", "_", re.sub(r"\s+(?:dash|hyphen|minus)\s+", "-", said)).replace(" ", "")
    return said if ADDRESS.fullmatch(said) else ""


async def _address_of(ctx, to: str, chosen) -> tuple[str, str]:
    """The name and address of somebody: said aloud, saved before, or from the user's Google Contacts."""
    if address := spoken_address(to):
        return address, address
    known = [c for c in ctx.settings.contacts if c.email and any(same_person(to, n) for n in (c.name, *c.also))]
    if len(known) == 1:
        return known[0].name, known[0].email
    if known:
        person = known[await ctx.ask(f"Which {to}?", [c.name for c in known[:5]])]
        return person.name, person.email
    async with ctx.step(f"Look up {to} in your Google Contacts"):
        url = f"https://contacts.google.com/search/{quote(to)}"
        window, chosen = await show_page(ctx, url, chosen, "yes")
        page = remember(ctx, "site", "Google Contacts", window, chosen, url=url)
        found: list[str] = []
        for _ in range(12):
            await ctx.sleep(0.4)
            now = next((w for w in ctx.desktop.windows() if w.id == window.id), window)
            words = (await asyncio.to_thread(screen.look, now.pid, now.title, ctx.desktop.size()))[1]
            found = list(dict.fromkeys(ADDRESS.findall(words)))
            if found or re.search(r"no (?:results|contacts)", words, re.I):
                break
        await close_page(ctx, page)
    if not found:
        raise Failed(f"I don't know {to}'s email address. Say it once, like “nadia at gmail dot com”.")
    picked = await ctx.ask(f"Which address is {to}'s?", [*found[:4], "None of these"])
    if picked == len(found[:4]):
        raise Failed("Okay, I sent nothing.")
    save_contact(Contact(to.title(), email=found[picked]))
    ctx.settings.contacts.append(Contact(to.title(), email=found[picked]))
    return to.title(), found[picked]


async def gmail(ctx, to: str, message: str, subject: str, profile: str = "") -> str:
    profile = usual(ctx, profile)
    chosen = await pick_profile(ctx, profile) if profile else None
    name, address = await _address_of(ctx, to, chosen)
    subject = subject or " ".join(message.split()[:6])
    url = f"https://mail.google.com/mail/?view=cm&fs=1&to={quote(address)}&su={quote(subject)}&body={quote(message)}"
    async with ctx.step(f"Write to {name}"):
        window, chosen = await show_page(ctx, url, chosen, "yes")
        page = remember(ctx, "site", "Gmail message", window, chosen, url=url)
        send = None
        for _ in range(40):
            now = next((w for w in ctx.desktop.windows() if w.id == window.id), window)
            items, words = await asyncio.to_thread(screen.look, now.pid, now.title, ctx.desktop.size())
            send = next((i for i in items if re.match(r"Send\b(?! options)", i.name) and i.kind == "button"), None)
            everything = " ".join([words, *(f"{i.name} {i.value}" for i in items)]).lower()
            if send and address.lower() in everything:  # the address appears a moment after the button
                break
            if re.search(r"\b(?:sign in|choose an account)\b", words, re.I):
                raise Failed("Gmail isn't signed in in that Chrome profile.")
            await ctx.sleep(0.35)
        else:
            raise Failed(f"Gmail didn't take the address {address}, so I sent nothing." if send else "Gmail didn't get ready, so I sent nothing.")
    ctx.card("email", name, message, "sending", subject)
    try:
        await agreed(ctx, "email", name, f"{subject}. {message}")
        async with ctx.step(f"Send it to {name}"):
            if not await asyncio.to_thread(screen.press, send):
                raise Failed("I couldn't press Send, so nothing was sent.")
            for _ in range(24):
                await ctx.sleep(0.3)
                now = next((w for w in ctx.desktop.windows() if w.id == window.id), None)
                if now is None:
                    break
                items, words = await asyncio.to_thread(screen.look, now.pid, now.title, ctx.desktop.size())
                if re.search(r"message (?:has been )?sent|your message has been sent", words, re.I) or not any(re.match(r"Send\b", i.name) for i in items):
                    break
            else:
                raise Failed("I pressed Send, but Gmail didn't confirm it. Look in your Sent folder before you try again.")
    except BaseException:
        ctx.card("email", name, message, "failed", subject)
        raise
    ctx.card("email", name, message, "sent", subject)
    await close_page(ctx, page)
    ctx.recent.add("person", name)
    ctx.recent.add("message", message)
    return f"Email sent to {name}"


@action(
    "Send a message to a person or channel in Slack or Telegram, from the user's own account.", SCREEN,
    app=choice("slack", "telegram", about="the app they name, or the one that was used last"),
    to=text("the person or channel as spoken, or 'him' for the last person"),
    message=text("the message in the user's own words. Leave out if they didn't say what to write", optional=True),
)
async def send_chat(ctx, app: str, to: str, message: str = "") -> str:
    if not message.strip():
        raise Failed(f"What should I write to {to}? Say it like: tell {to} that I'm late.")
    if app == "telegram":
        raise Failed("Telegram isn't signed in on this laptop yet. Open it and sign in once.")
    return await slack(ctx, to, message.strip())
