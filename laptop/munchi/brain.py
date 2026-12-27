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
from .rules import LANGUAGE, TRANSLATE

log = logging.getLogger("munchi.brain")

GEMINI = "https://generativelanguage.googleapis.com/v1beta/interactions"
GROQ = "https://api.groq.com/openai/v1/chat/completions"
MODELS = "gemini-3.5-flash-lite,gemini-helium,gemini-3.8-flash"

RULES = """You are the brain of Munchi, a voice assistant that operates the user's Ubuntu laptop.
Turn the user's spoken request into calls to the given functions, in the order they should happen.

- Speech recognition makes mistakes, especially with names. Use the contact list and common sense to work out what was meant.
- If the name the user said fits more than one contact, pass the name exactly as it was said. Never choose one of them.
- "In Tamil" or another language is often misheard as "and Tamil". A contact is never called a language.
- "Turn off notifications" means do_not_disturb on. If the user wants to focus or rest for some minutes, also set a timer for that time.
- "Udhaar" means credit and is often misheard, for example as "a tofer", "a tarford" or "the door". A person, an amount and a word like that mean the ledger.
- Do exactly what was asked and nothing more. Never add a message, a recipient or an amount the user did not say.
- If no function does what was asked, call `cannot`. Do not offer something similar instead: searching for pizza is not ordering pizza.
- If a message needs something you do not know, such as a password, a number, an address or a file, call `cannot` and say what is missing.
- Keep the user's own words for WhatsApp messages. Only fix obvious recognition mistakes.
- If the user names a language for a message, email or document, write it in that language and its own script, natural and polite, with the same meaning. "Roman Urdu" means Urdu in English letters. Send only the translation.
- For emails and documents, write clear, polite, complete text in the user's voice, using only facts the user gave. Add no reason, detail or promise of your own. If the user says "I have a fever", do not add that a doctor or anyone "advised rest", and do not guess whether it is a school, college or office. Never leave placeholders in square brackets.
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

    def _request(self, words: str) -> str:
        request = f"{self._situation()}\n\nThe laptop heard: {words}"
        if language := wanted_language(words):
            how = f"in {language.title()}" + (", in the letters of that language" if language in LETTERS else ", in English letters" if "roman" in language else "")
            request += f"\n\nThe user wants the message TRANSLATED. Write the `message` {how}. Do not send the English words."
        return request

    async def think(self, words: str, audio: np.ndarray | None = None) -> list[tuple[str, dict]]:
        if not self.ready:
            raise Failed("I only know my instant commands so far. Add a Gemini key and I'll understand much more.")
        waiting = self._brains()
        running: dict[asyncio.Task, str] = {}
        until, missed = time.monotonic() + PATIENCE, ""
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
                        if language := missed_language(words, task.result()):
                            log.warning("%s did not write in %s", name, language)
                            missed = language
                            continue
                        log.info("%s answered", name)
                        return _no_blind_messages(task.result()[:8])
                    if task.exception() and not isinstance(task.exception(), BrainDown):
                        raise task.exception()
                    log.warning("%s: %s", name, task.exception() or "no usable answer")
        finally:
            for task in running:
                task.cancel()
        if missed:
            raise Failed(f"I couldn't write it in {missed} just now, so I didn't send it. Say “try again”.")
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
        heard = [{"type": "text", "text": self._request(words)}]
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
             "messages": [{"role": "system", "content": RULES}, {"role": "user", "content": self._request(words)}]})
        calls = []
        try:
            for call in data["choices"][0]["message"].get("tool_calls") or []:
                calls.append((call["function"]["name"], _clean(json.loads(call["function"]["arguments"] or "{}"))))
        except (KeyError, IndexError, ValueError) as error:
            raise BrainDown("sent something unreadable") from error
        return calls


ARABIC = "\u0600-\u06ff"
LETTERS = {
    "tamil": "\u0b80-\u0bff", "urdu": ARABIC, "sindhi": ARABIC, "pashto": ARABIC, "balochi": ARABIC, "saraiki": ARABIC, "arabic": ARABIC,
    "persian": ARABIC, "farsi": ARABIC, "hindi": "\u0900-\u097f", "punjabi": ARABIC + "\u0a00-\u0a7f", "bengali": "\u0980-\u09ff",
    "bangla": "\u0980-\u09ff", "telugu": "\u0c00-\u0c7f", "chinese": "\u4e00-\u9fff", "japanese": "\u3040-\u30ff\u4e00-\u9fff",
    "korean": "\uac00-\ud7af", "russian": "\u0400-\u04ff",
}


def wanted_language(words: str) -> str:
    asked = re.search(rf"\b(?:in|and|an|into|on)\s+({LANGUAGE})\b|\b({LANGUAGE})\s+(?:message|msg|text|e-?mail|mail)\b", words, re.I)
    return (asked[1] or asked[2]).lower() if asked and TRANSLATE.search(words) else ""


def missed_language(words: str, calls: list[tuple[str, dict]]) -> str:
    """Names the language the user asked for when a message was not written in it. Empty means all is well."""
    language = wanted_language(words)
    if not language:
        return ""
    for name, args in calls:
        message = str(args.get("message", ""))
        if name not in ("send_whatsapp", "send_email") or not message:
            continue
        flat = lambda text: re.sub(r"\W+", " ", text).strip().lower()  # noqa: E731
        copied = language != "english" and len(flat(message)) > 12 and flat(message) in flat(words)
        letters = LETTERS.get(language)
        right = len(re.findall(f"[{letters}]", message)) if letters else 0
        # Names may stay in English letters, but a third alphabet in the middle of a word is a slip.
        mixed = letters and re.search(rf"[^\W\d_a-zA-Z{letters}]", message)
        if copied or mixed or (letters and right < 0.5 * len(re.findall(r"[^\W\d_]", message))):
            return language.capitalize()
    return ""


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
