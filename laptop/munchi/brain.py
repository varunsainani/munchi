"""The internet brain, used only when the instant rules can't tell.

It can only pick from the action list. It never runs commands of its own, and
everything it picks is checked again before it happens.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import re
import time
import wave
from datetime import datetime
from functools import partial

import httpx
import numpy as np

from .actions import Failed, tools
from .config import Settings

log = logging.getLogger("munchi.brain")

GEMINI = "https://generativelanguage.googleapis.com/v1beta/interactions"
GROQ = "https://api.groq.com/openai/v1/chat/completions"
MODELS = "gemini-3.5-flash-lite,gemini-helium,gemini-3.8-flash"

RULES = """You are the brain of Munchi, a voice assistant that operates the user's Ubuntu laptop.
Turn the user's spoken request into calls to the given functions, in the order they should happen.

- Speech recognition makes mistakes, especially with names. Use the contact list and common sense to work out what was meant.
- "Udhaar" means credit and is often misheard, for example as "a tofer", "a tarford" or "the door". A person, an amount and a word like that mean the ledger.
- Do exactly what was asked and nothing more. Never add a message, a recipient or an amount the user did not say.
- If no function does what was asked, call `cannot`. Do not offer something similar instead: searching for pizza is not ordering pizza.
- If a message needs something you do not know, such as a password, a number, an address or a file, call `cannot` and say what is missing.
- Keep the user's own words for WhatsApp messages. Only fix obvious recognition mistakes.
- For emails and documents, write clear, polite, complete text in the user's voice, using only facts the user gave. Never invent reasons, doctors, dates, places or promises, and never leave placeholders in square brackets.
- If the user asks a question you can answer in one or two sentences, call `answer`.
- Reply only with function calls."""

# If a brain is busy or slow, the next one starts as well and the first good answer wins.
SPARE_AFTER = 3.5
PATIENCE = 24


class BrainDown(Exception):
    """This brain can't answer right now. Try the next one."""


class Brain:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(25, connect=6))
        self.gemini_url, self.groq_url = GEMINI, GROQ

    @property
    def ready(self) -> bool:
        return self.settings.has("GEMINI_API_KEY") or self.settings.has("GROQ_API_KEY")

    def _situation(self) -> str:
        people = ", ".join(c.name for c in self.settings.contacts) or "none saved"
        owner = self.settings.get("OWNER_NAME") or "unknown"
        return f"Now: {datetime.now():%A %d %B %Y, %I:%M %p}. The user's name: {owner}. Contacts: {people}."

    async def think(self, words: str, audio: np.ndarray | None = None) -> list[tuple[str, dict]]:
        if not self.ready:
            raise Failed("I only know my instant commands so far. Add a Gemini key and I'll understand much more.")
        waiting = self._brains()
        running: dict[asyncio.Task, str] = {}
        until = time.monotonic() + PATIENCE
        try:
            while (left := until - time.monotonic()) > 0 and (waiting or running):
                if waiting:
                    name, ask = waiting.pop(0)
                    running[asyncio.create_task(ask(words, audio))] = name
                done, _ = await asyncio.wait(
                    running, timeout=min(left, SPARE_AFTER) if waiting else left, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    name = running.pop(task)
                    if task.exception() is None and task.result():
                        log.info("%s answered", name)
                        return _no_blind_messages(task.result()[:8])
                    if task.exception() and not isinstance(task.exception(), BrainDown):
                        raise task.exception()
                    log.warning("%s: %s", name, task.exception() or "no usable answer")
        finally:
            for task in running:
                task.cancel()
        raise Failed("My brain isn't answering right now. Say “try again”, or use a simpler command.")

    def _brains(self) -> list:
        """In the order they are tried. The best one gets two chances before the less careful spare."""
        gemini = [m.strip() for m in self.settings.get("GEMINI_MODELS", MODELS).split(",") if m.strip()]
        found = [(model, partial(self._gemini, model)) for model in gemini] if self.settings.has("GEMINI_API_KEY") else []
        spare = [("Groq", self._groq)] if self.settings.has("GROQ_API_KEY") else []
        return [*found[:1], *found[:1], *spare, *found[1:]]

    async def _post(self, url: str, headers: dict, body: dict) -> dict:
        try:
            reply = await self.client.post(url, headers=headers, json=body)
        except httpx.HTTPError as error:
            raise BrainDown(type(error).__name__) from error
        if reply.status_code != 200:
            raise BrainDown(f"answered {reply.status_code}")
        try:
            return reply.json()
        except ValueError as error:
            raise BrainDown("sent something unreadable") from error

    async def _gemini(self, model: str, words: str, audio: np.ndarray | None) -> list[tuple[str, dict]]:
        heard = [{"type": "text", "text": f"{self._situation()}\n\nThe laptop heard: {words}"}]
        if audio is not None and len(audio) and self.settings.get("SEND_VOICE_TO_BRAIN").lower() == "yes":
            # Off unless the user allows it. The recording settles names and words that the laptop misheard.
            heard.append({"type": "audio", "mime_type": "audio/wav", "data": base64.b64encode(_wav(audio)).decode()})
        data = await self._post(
            self.gemini_url,
            {"x-goog-api-key": self.settings.get("GEMINI_API_KEY")},
            {"model": model, "store": False, "system_instruction": RULES,
             "input": heard, "tools": tools(), "generation_config": {"tool_choice": "any", "thinking_level": "low"}})
        return [
            (step["name"], _clean(step.get("arguments") or {}))
            for step in data.get("steps", []) if step.get("type") == "function_call" and step.get("name")
        ]

    async def _groq(self, words: str, audio: np.ndarray | None) -> list[tuple[str, dict]]:
        listed = [{"type": "function", "function": {k: v for k, v in tool.items() if k != "type"}} for tool in tools()]
        data = await self._post(
            self.groq_url, {"Authorization": f"Bearer {self.settings.get('GROQ_API_KEY')}"},
            {"model": self.settings.get("GROQ_MODEL", "openai/gpt-oss-120b"), "tools": listed, "tool_choice": "required", "temperature": 0,
             "messages": [{"role": "system", "content": RULES}, {"role": "user", "content": f"{self._situation()}\n\nThe laptop heard: {words}"}]})
        calls = []
        try:
            for call in data["choices"][0]["message"].get("tool_calls") or []:
                calls.append((call["function"]["name"], _clean(json.loads(call["function"]["arguments"] or "{}"))))
        except (KeyError, IndexError, ValueError) as error:
            raise BrainDown("sent something unreadable") from error
        return calls


UNKNOWN_THING = re.compile(
    r"^(?:here is |here's )?(?:the|my|our|his|her|their|your|that|this)\s+(?:[\w'-]+\s+){0,3}"
    r"(?:password|passcode|pin|code|number|address|link|location|file|document|photo|picture|video|cv|resume|details|account)\W*$", re.I)


def _no_blind_messages(calls: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """Stops 'send Rafay the wifi password' from sending just the words 'the wifi password'."""
    for name, args in calls:
        message = str(args.get("message", "")).strip()
        if name in ("send_whatsapp", "send_email") and UNKNOWN_THING.match(message):
            thing = re.sub(r"^(?:here is |here's )", "", message, flags=re.I).rstrip(".!? ")
            return [("cannot", {"reason": f"I don't know {thing}, so I didn't send anything. Tell me exactly what to write."})]
    return calls


def _clean(args: dict) -> dict:
    """Some models write a new line as the two characters \\ and n."""
    return {k: v.replace("\\r", "").replace("\\n", "\n") if isinstance(v, str) else v for k, v in args.items()}


def _wav(audio: np.ndarray) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", ""))
        file.writeframes((audio * 32767).clip(-32768, 32767).astype("<i2").tobytes())
    return out.getvalue()
