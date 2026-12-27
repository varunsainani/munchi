"""Alarms, the udhaar ledger, daily memory, documents and plain answers."""

from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path

from ..desktop import launch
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
    "Write a letter, note or document and open it in LibreOffice Writer.",
    title=text("a short title"), body=text("the full text, with blank lines between paragraphs, containing only facts the user said"),
)
async def write_document(ctx, title: str, body: str) -> str:
    folder = Path.home() / "Documents/Munchi"
    folder.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^\w \-]", "", title).strip()[:60] or "Note"
    target = folder / f"{name}.fodt"
    copy = 2
    while target.exists():
        target, copy = folder / f"{name} {copy}.fodt", copy + 1
    async with ctx.step("Write the document"):
        paragraphs = "".join(f'<text:p text:style-name="Body">{html.escape(p.strip())}</text:p>' for p in body.split("\n") if p.strip())
        target.write_text(DOCUMENT.format(title=html.escape(title), body=paragraphs), encoding="utf-8")
    async with ctx.step("Open it in Writer"):
        launch("libreoffice", "--writer", str(target))
        opened = lambda: [w for w in ctx.desktop.windows() if target.stem.lower() in w.title.lower()]  # noqa: E731
        await ctx.wait_until(opened, "Writer to open", 60)
        await ctx.settle(opened()[0].id, "Writer")
        ctx.recent.add("document", title, opened()[0].id, path=str(target))
    return f"“{title}” is ready"


DOCUMENT = """<?xml version="1.0" encoding="UTF-8"?>
<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.text">
<office:styles>
<style:style style:name="Head" style:family="paragraph"><style:paragraph-properties fo:margin-bottom="0.5cm"/><style:text-properties fo:font-size="20pt" fo:font-weight="bold"/></style:style>
<style:style style:name="Body" style:family="paragraph"><style:paragraph-properties fo:margin-bottom="0.3cm" fo:line-height="140%"/><style:text-properties fo:font-size="12pt"/></style:style>
</office:styles>
<office:body><office:text><text:p text:style-name="Head">{title}</text:p>{body}</office:text></office:body>
</office:document>
"""


@action("Answer a short question or talk back when no other action fits.", QUIET, words=text("the answer, one or two short sentences"))
async def answer(ctx, words: str) -> str:
    return words


@action("Say that the request cannot be done with the actions available.", QUIET, reason=text("one short sentence, plain words"))
async def cannot(ctx, reason: str) -> str:
    raise Failed(reason)
