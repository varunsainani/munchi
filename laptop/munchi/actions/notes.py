"""Alarms, the udhaar ledger, daily memory, documents and plain answers."""

from __future__ import annotations

import asyncio
import html
import re
from datetime import datetime
from pathlib import Path

from .. import host
from ..desktop import launch
from ..maths import as_sum, nice, work_out, written
from ..words import likeness, nice_time, rupees, when
from .core import QUIET, Failed, action, choice, number, text


@action(
    "Set an alarm, a timer or a reminder.", QUIET,
    kind=choice("alarm", "timer", "reminder"), time=text("when, as spoken, such as '6 am' or 'in 10 minutes'"),
    label=text("what to remind about", optional=True),
)
async def set_alarm(ctx, kind: str, time: str, label: str = "") -> str:
    at = when(time)
    if not at:
        raise Failed("I didn't catch the time. Try “6 AM” or “in 10 minutes”.")
    async with ctx.step(f"Set the {kind}"):
        entry = ctx.store.add_alarm(at.timestamp(), kind, label or kind.capitalize())
    ctx.can_undo(kind, lambda: ctx.store.drop_alarm(entry))
    return f"{kind.capitalize()} set for {nice_time(at)}"


@action("Remember a short note for the user.", QUIET, words=text("what to remember, as they said it"))
async def note(ctx, words: str) -> str:
    words = words.strip(" .,:")
    if not words:
        raise Failed("What should I note?")
    words = words[0].upper() + words[1:]
    async with ctx.step("Write the note"):
        entry = ctx.store.note(words)
    ctx.can_undo("note", lambda: ctx.store.forget_note(entry))
    return f"Noted: {words}"


@action("Read back what the user asked to note.", QUIET, about=text("the topic. Leave out for all notes", optional=True))
async def read_notes(ctx, about: str = "") -> str:
    notes = ctx.store.notes()
    if not notes:
        raise Failed("You haven't asked me to note anything yet.")
    if asked := set(re.findall(r"\w{3,}", about.lower())) - {"the", "about", "for", "and"}:
        fits = lambda row: sum(max((likeness(a, w) for w in re.findall(r"\w{3,}", row["words"].lower())), default=0) >= 85 for a in asked)  # noqa: E731
        best = max(map(fits, notes))
        notes = [row for row in notes if best and fits(row) == best]
        if not notes:
            raise Failed(f"I have no note about {about}.")
    if len(notes) > 1:
        ctx.page("Your notes", "\n".join(f"{datetime.fromtimestamp(row['at']):%d %b}: {row['words']}" for row in notes[:20]))
        return f"You have {len(notes)} notes. The newest: {notes[0]['words']}"
    return notes[0]["words"]


def _known_person(ctx, said: str) -> str:
    """Keeps one spelling per person, so Ali and ali share one balance."""
    names = {p for p, _ in ctx.store.balances()} | {c.name for c in ctx.settings.contacts}
    best = max(names, key=lambda n: likeness(said, n), default=None)
    return best if best and likeness(said, best) >= 88 else said.strip().title()


@action(
    "Write udhaar (credit) in the ledger.", QUIET,
    person=text("who"), amount=number("how many rupees"),
    way=choice("owes_me", "i_owe", "paid_me", "i_paid", about="owes_me: they took credit. paid_me: they paid back"),
    note=text("what it was for", optional=True),
)
async def ledger_add(ctx, person: str, amount: int, way: str, note: str = "") -> str:
    if amount <= 0:
        raise Failed("I didn't catch the amount.")
    name = _known_person(ctx, person)
    async with ctx.step(f"Write {rupees(amount)} for {name}"):
        entry = ctx.store.owe(name, amount if way in ("owes_me", "i_paid") else -amount, note)
    ctx.can_undo("ledger entry", lambda: ctx.store.forget_entry(entry))
    return _balance_line(name, ctx.store.balance(name))


def _balance_line(name: str, total: int) -> str:
    if total > 0:
        return f"{name} owes you {rupees(total)}"
    return f"You owe {name} {rupees(-total)}" if total < 0 else f"{name} is all clear"


@action("Read the udhaar ledger, for one person or everyone.", QUIET, person=text("who. Leave out for everyone", optional=True))
async def ledger_read(ctx, person: str = "") -> str:
    if person:
        name = _known_person(ctx, person)
        return _balance_line(name, ctx.store.balance(name))
    rows = ctx.store.balances()
    if not rows:
        return "The ledger is empty"
    ctx.table("Udhaar", [(name, _balance_line(name, total).replace(f"{name} ", "").replace(name, "them")) for name, total in rows])
    owed = sum(total for _, total in rows if total > 0)
    return f"People owe you {rupees(owed)} in total"


@action(
    "Look in the daily memory for what the user did or who they contacted.", QUIET,
    day=choice("today", "yesterday"), about=text("a name or word to look for", optional=True),
    only=choice("messages", "everything", optional=True),
)
async def memory(ctx, day: str, about: str = "", only: str = "everything") -> str:
    rows = [r for r in ctx.store.day(0 if day == "today" else 1) if r["ok"] and r["action"] not in ("memory", "answer", "tell")]
    if only == "messages":
        rows = [r for r in rows if r["action"] in ("send_whatsapp", "send_email")]
    if about:
        rows = [r for r in rows if about.lower() in f"{r['heard']} {r['args']} {r['result']}".lower()]
    if not rows:
        return f"Nothing {'with ' + about + ' ' if about else ''}{day}"
    ctx.table(day.capitalize(), [(datetime.fromtimestamp(r["at"]).strftime("%I:%M %p").lstrip("0"), r["result"]) for r in rows[-8:]])
    return f"{len(rows)} thing{'s' if len(rows) != 1 else ''} {day}"


@action(
    "Write a letter, application or document and open it in Word or whatever writes documents here. It opens that program by itself. For something short to remember use `note`.",
    title=text("a short title"), body=text("the full text, with blank lines between paragraphs, containing only facts the user said"),
)
async def write_document(ctx, title: str, body: str) -> str:
    folder = Path.home() / "Documents/Munchi"
    folder.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^\w \-]", "", title).strip()[:60] or "Note"
    kind = host.writer()  # the kind of document that something on this computer can open
    target = folder / f"{name}.{kind}"
    copy = 2
    while target.exists():
        target, copy = folder / f"{name} {copy}.{kind}", copy + 1
    async with ctx.step("Write the document"):
        parts = [p.strip() for p in body.split("\n") if p.strip()]
        if kind == "fodt":
            paragraphs = "".join(f'<text:p text:style-name="Body">{html.escape(p)}</text:p>' for p in parts)
            target.write_text(DOCUMENT.format(title=html.escape(title), body=paragraphs), encoding="utf-8")
        elif kind == "rtf":
            target.write_text(as_rtf(title, parts), encoding="ascii")
        else:
            target.write_text("\n\n".join([title, *parts]) + "\n", encoding="utf-8")
    async with ctx.step("Open the document"):
        launch(*(("libreoffice", "--writer") if kind == "fodt" else ("xdg-open",)), str(target))
        opened = lambda: [w for w in ctx.desktop.windows() if target.stem.lower() in w.title.lower()]  # noqa: E731
        await ctx.wait_until(opened, "the document to open", 60)
        await ctx.settle(opened()[0].id, "The document")
        ctx.recent.add("document", title, opened()[0].id, path=str(target))
    return f"“{title}” is ready"


def as_rtf(title: str, parts: list[str]) -> str:
    """A document for Word. Letters outside plain English are written as numbers there."""
    def safe(words: str) -> str:
        units = words.encode("utf-16-le")
        codes = [int.from_bytes(units[i:i + 2], "little") for i in range(0, len(units), 2)]
        return "".join(chr(c) if c < 128 and chr(c) not in "\\{}" else f"\\u{c - 65536 if c > 32767 else c}?" for c in codes)

    lines = "".join(f"\\pard\\sa240\\sl336\\slmult1\\fs24 {safe(p)}\\par\n" for p in parts)
    return f"{{\\rtf1\\ansi\\deff0{{\\fonttbl{{\\f0 Calibri;}}}}\n\\pard\\sa280\\b\\fs40 {safe(title)}\\b0\\par\n{lines}}}"


DOCUMENT = """<?xml version="1.0" encoding="UTF-8"?>
<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.text">
<office:styles>
<style:style style:name="Head" style:family="paragraph"><style:paragraph-properties fo:margin-bottom="0.5cm"/><style:text-properties fo:font-size="20pt" fo:font-weight="bold"/></style:style>
<style:style style:name="Body" style:family="paragraph"><style:paragraph-properties fo:margin-bottom="0.3cm" fo:line-height="140%"/><style:text-properties fo:font-size="12pt"/></style:style>
</office:styles>
<office:body><office:text><text:p text:style-name="Head">{title}</text:p>{body}</office:text></office:body>
</office:document>
"""


@action(
    "Work out a sum, exactly and at once. Use this for every calculation.", QUIET,
    expression=text("the sum with digits and + - * / ** ( ) or sqrt(), for example 45 * 12"),
    show=choice("yes", "no", about="yes if the user wants to see it in the Calculator app", optional=True),
)
async def calculate(ctx, expression: str, show: str = "no") -> str:
    text_sum = as_sum(expression) or expression
    try:
        value = nice(work_out(text_sum))
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError):
        raise Failed("I can't work that one out.") from None
    if show == "yes":
        from .apps import bring_up, find_app

        async with ctx.step("Open Calculator"):
            app = await find_app(ctx, "calculator")
            window = await bring_up(ctx, app)
            ctx.recent.add("app", app.get_name(), window)
        async with ctx.step(f"Type {written(text_sum)}"):
            ctx.desktop.keys("Escape")
            await asyncio.to_thread(ctx.desktop.type, text_sum.replace(" ", "").replace("**", "^"))
            ctx.desktop.keys("Return")
    return f"{written(text_sum)} = {value}"


@action("Answer a short question or talk back when no other action fits.", QUIET, words=text("the answer, one or two short sentences"))
async def answer(ctx, words: str) -> str:
    return words


@action("Say that the request cannot be done with the actions available.", QUIET, reason=text("one short sentence, plain words"))
async def cannot(ctx, reason: str) -> str:
    raise Failed(reason)
