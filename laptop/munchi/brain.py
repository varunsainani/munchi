"""The internet brain, used only when the instant rules can't tell.

It can only pick from the action list. It never runs commands of its own, and
everything it picks is checked again before it happens.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import wave
from datetime import datetime

import httpx
import numpy as np

from .actions import Failed, tools
from .config import Settings

log = logging.getLogger("munchi.brain")

GEMINI = "https://generativelanguage.googleapis.com/v1beta/interactions"
GROQ = "https://api.groq.com/openai/v1/chat/completions"

RULES = """You are the brain of Munchi, a voice assistant that operates the user's Ubuntu laptop.
Turn the user's spoken request into calls to the given functions, in the order they should happen.

- Speech recognition makes mistakes, especially with names. Use the contact list and common sense to work out what was meant.
- Do exactly what was asked and nothing more. Never add a message, a recipient or an amount the user did not say.
- Keep the user's own words for WhatsApp messages. Only fix obvious recognition mistakes.
- For emails and documents, write clear, polite, complete text in the user's voice. Never leave placeholders in square brackets.
- If the user asks a question you can answer in one or two sentences, call `answer`.
- If no function fits, call `cannot`. Never pretend that something was done.
- Reply only with function calls."""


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
        for name, ask in (("Gemini", self._gemini), ("Groq", self._groq)):
            if not self.settings.has(f"{name.upper()}_API_KEY"):
                continue
            try:
                calls = await ask(words, audio)
                if calls:
                    return calls[:8]
                log.warning("%s gave no usable answer", name)
            except BrainDown as error:
                log.warning("%s: %s", name, error)
        raise Failed("My brain isn't answering. Check the internet, or use a simpler command.")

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

    async def _gemini(self, words: str, audio: np.ndarray | None) -> list[tuple[str, dict]]:
        heard = [{"type": "text", "text": f"{self._situation()}\n\nThe laptop heard: {words}"}]
        if audio is not None and len(audio) and self.settings.get("SEND_VOICE_TO_BRAIN").lower() == "yes":
            # Off unless the user allows it. The recording settles names and words that the laptop misheard.
            heard.append({"type": "audio", "mime_type": "audio/wav", "data": base64.b64encode(_wav(audio)).decode()})
        data = await self._post(
            self.gemini_url,
            {"x-goog-api-key": self.settings.get("GEMINI_API_KEY")},
            {"model": self.settings.get("GEMINI_MODEL", "gemini-3.8-flash"), "store": False, "system_instruction": RULES,
             "input": heard, "tools": tools(), "generation_config": {"tool_choice": "any", "thinking_level": "low"}})
        return [
            (step["name"], step.get("arguments") or {})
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
                calls.append((call["function"]["name"], json.loads(call["function"]["arguments"] or "{}")))
        except (KeyError, IndexError, ValueError) as error:
            raise BrainDown("sent something unreadable") from error
        return calls


def _wav(audio: np.ndarray) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", ""))
        file.writeframes((audio * 32767).clip(-32768, 32767).astype("<i2").tobytes())
    return out.getvalue()
