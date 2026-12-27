"""WhatsApp and email. A message is never sent twice."""

from __future__ import annotations

import asyncio
import re
import smtplib
import ssl
from email.message import EmailMessage

import httpx

from ..config import Contact
from ..words import likeness
from .core import QUIET, SCREEN, Failed, action, text

GRAPH = "https://graph.facebook.com/v27.0"


async def find_contact(ctx, said: str, need: str) -> Contact:
    people = [c for c in ctx.settings.contacts if getattr(c, need)]
    kind = "WhatsApp number" if need == "whatsapp" else "email address"
    if not people:
        raise Failed(f"No contact has a saved {kind} yet.")
    ranked = sorted(((max(likeness(said, n) for n in [c.name, *c.also]), c) for c in people), key=lambda row: -row[0])
    best = ranked[0][0]
    close = [c for score, c in ranked if score >= 74 and score >= best - 6]
    if best == 100 and sum(score == 100 for score, _ in ranked) == 1 and len(close) == 1:
        return ranked[0][1]
    if len(close) == 1:
        return close[0]
    if close:
        return close[await ctx.ask(f"Which {said}?", [c.name for c in close[:5]])]
    names = [c.name for _, c in ranked[:3]]
    picked = await ctx.ask(f"I don't have {said}. Did you mean:", [*names, "None of these"])
    if picked == len(names):
        raise Failed(f"Okay, I didn't send anything. {said} isn't in your contacts.")
    return ranked[picked][1]


async def _agreed(ctx, app: str, name: str, message: str) -> None:
    from .chat import agreed

    if ctx.settings.get("CONFIRM_SENDING", "yes").lower() != "no":
        await agreed(ctx, app, name, message)


WHATSAPP_ERRORS = {
    131047: "{name} has to message the Munchi number first. Then I can reply for 24 hours.",
    131030: "Add {name}'s number to the allowed list in your Meta account first.",
    190: "The WhatsApp key has expired. Make a new one in your Meta account.",
    131056: "Too many messages to {name} at once. Wait a minute.",
}


@action(
    "Send a WhatsApp message to a contact.", QUIET,
    to=text("the contact's name as spoken, or 'him' for the last person"), message=text("the message, in the user's own words, or {same message} to repeat the last one"),
)
async def send_whatsapp(ctx, to: str, message: str) -> str:
    if not ctx.settings.has("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID"):
        raise Failed("WhatsApp isn't set up yet.")
    async with ctx.step(f"Find {to}"):
        person = await find_contact(ctx, to, "whatsapp")
    owner = ctx.settings.get("OWNER_NAME")
    body = f"{owner}: {message}" if owner else message
    ctx.card("whatsapp", person.name, message, "sending")
    await _agreed(ctx, "whatsapp", person.name, message)
    async with ctx.step(f"Send it to {person.name}"):
        reply = await ctx.send_once(lambda: _post_whatsapp(ctx, person.whatsapp, body))
        if reply.status_code != 200:
            code = _error_code(reply)
            ctx.card("whatsapp", person.name, message, "failed")
            raise Failed(WHATSAPP_ERRORS.get(code, "WhatsApp refused the message (code {code}).").format(name=person.name, code=code))
    ctx.card("whatsapp", person.name, message, "sent")
    ctx.recent.add("message", message, to=person.name)
    ctx.recent.add("person", person.name)
    return f"Sent to {person.name}"


async def _post_whatsapp(ctx, number: str, body: str) -> httpx.Response:
    async with httpx.AsyncClient(timeout=httpx.Timeout(20, connect=8)) as client:
        return await client.post(
            f"{ctx.whatsapp_base or GRAPH}/{ctx.settings.get('WHATSAPP_PHONE_ID')}/messages",
            headers={"Authorization": f"Bearer {ctx.settings.get('WHATSAPP_TOKEN')}"},
            json={"messaging_product": "whatsapp", "recipient_type": "individual", "to": number, "type": "text",
                  "text": {"preview_url": False, "body": body[:4096]}},
        )


def _error_code(reply: httpx.Response) -> int:
    try:
        return int(reply.json()["error"]["code"])
    except (ValueError, KeyError, TypeError):
        return reply.status_code


@action(
    "Write and send an email with the user's Gmail.", SCREEN,
    to=text("the person's name as spoken, their email address if it is said, or 'him' for the last person"), subject=text("a short subject line", optional=True),
    message=text("the full email text, polite and complete, written for the user. Leave out if they didn't say what it is about", optional=True),
    profile=text("the Chrome profile whose Gmail to use, only if they name one", optional=True),
)
async def send_email(ctx, to: str, message: str = "", subject: str = "", profile: str = "") -> str:
    if not message.strip():
        raise Failed(f"What should I write to {to}? Say it like: email {to} that the report is ready.")
    if not ctx.settings.has("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD"):
        from .chat import gmail  # the way they would do it themselves: in Chrome, where they are signed in

        return await gmail(ctx, to, message.strip(), subject, profile)
    async with ctx.step(f"Find {to}"):
        person = await find_contact(ctx, to, "email")
    mail = EmailMessage()
    sender = ctx.settings.get("GMAIL_ADDRESS")
    owner = ctx.settings.get("OWNER_NAME")
    mail["From"] = f"{owner} <{sender}>" if owner else sender
    mail["To"] = person.email
    mail["Subject"] = _one_line(subject or message[:60])
    mail.set_content(message)
    ctx.card("email", person.name, message, "sending", mail["Subject"])
    await _agreed(ctx, "email", person.name, message)
    async with ctx.step(f"Send it to {person.name}"):
        try:
            await ctx.send_once(lambda: asyncio.to_thread(_post_email, ctx, mail))
        except smtplib.SMTPAuthenticationError:
            ctx.card("email", person.name, message, "failed", mail["Subject"])
            raise Failed("Gmail refused the app password. Make a new one in your Google account.") from None
        except smtplib.SMTPRecipientsRefused:
            ctx.card("email", person.name, message, "failed", mail["Subject"])
            raise Failed(f"Gmail says {person.name}'s address doesn't work.") from None
    ctx.card("email", person.name, message, "sent", mail["Subject"])
    ctx.recent.add("message", message, to=person.name)
    ctx.recent.add("person", person.name)
    return f"Email sent to {person.name}"


def _one_line(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _post_email(ctx, mail: EmailMessage) -> None:
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20, context=ssl.create_default_context()) as server:
        server.login(ctx.settings.get("GMAIL_ADDRESS"), ctx.settings.get("GMAIL_APP_PASSWORD").replace(" ", ""))
        server.send_message(mail)
