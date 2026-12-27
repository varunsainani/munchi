"""A sharper ear on the internet, for when it answers in time.

The laptop always listens too. If the internet is slow, or the free limit is reached,
its own result is used and nobody notices.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import re
import time
import wave

import httpx
import numpy as np

from .config import Settings

log = logging.getLogger("munchi.ears")

GROQ = "https://api.groq.com/openai/v1/audio/transcriptions"
GEMINI = "https://generativelanguage.googleapis.com/v1beta/interactions"
PATIENCE = 1.9  # after this the laptop's own result is good enough
EMPTY_TALK = re.compile(r"^\W*(?:thank you|thanks for watching|thank you for watching|you|bye|okay)?\W*$", re.I)  # what these models say to silence


class OnlineEars:
    def __init__(self, settings: Settings, words: list[str]):
        self.settings, self.words = settings, list(dict.fromkeys(words))
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(6, connect=2.5))
        self._resting: dict[str, float] = {}

    @property
    def wanted(self) -> bool:
        return self.settings.get("HEAR_ONLINE", "yes").lower() != "no" and (self.settings.has("GROQ_API_KEY") or self.settings.has("GEMINI_API_KEY"))

    def _ways(self) -> list:
        ways = []
        if self.settings.has("GROQ_API_KEY"):
            ways += [("whisper-large-v3", self._groq), ("whisper-large-v3-turbo", self._groq)]
        if self.settings.has("GEMINI_API_KEY"):
            ways.insert(1, ("gemini-transcribe-1", self._gemini))
        return [(name, ask) for name, ask in ways if self._resting.get(name, 0) <= time.monotonic()]

    async def hear(self, audio: np.ndarray) -> str | None:
        """The text, or None if nobody answered in time."""
        sound, until = _wav(audio), time.monotonic() + PATIENCE
        for name, ask in self._ways():
            left = until - time.monotonic()
            if left < 0.3:
                break
            try:
                reply = await asyncio.wait_for(ask(name, sound), left)
            except (httpx.HTTPError, asyncio.TimeoutError) as error:
                log.info("%s did not answer: %s", name, type(error).__name__)
                continue
            if reply.status_code == 429:
                self._resting[name] = time.monotonic() + _rest_time(reply)
            if reply.status_code != 200:
                log.info("%s answered %s", name, reply.status_code)
                continue
            try:
                text = _text(reply.json())
            except (ValueError, KeyError, TypeError):
                continue
            log.info("%s heard it", name)
            return "" if EMPTY_TALK.match(text) else text
        return None

    async def _groq(self, model: str, sound: bytes) -> httpx.Response:
        hint = "Spoken commands for a laptop assistant in Pakistan. Words that may come up: " + ", ".join(self.words)
        return await self.client.post(
            GROQ, headers={"Authorization": f"Bearer {self.settings.get('GROQ_API_KEY')}"}, files={"file": ("command.wav", sound, "audio/wav")},
            data={"model": model, "language": "en", "temperature": "0", "prompt": hint[:800]})

    async def _gemini(self, model: str, sound: bytes) -> httpx.Response:
        return await self.client.post(
            GEMINI, headers={"x-goog-api-key": self.settings.get("GEMINI_API_KEY")},
            json={"model": model, "store": False, "input": [{"type": "audio", "mime_type": "audio/wav", "data": base64.b64encode(sound).decode()}],
                  "generation_config": {"transcription_config": {"custom_vocabulary": self.words[:200], "language_codes": ["en-IN"]}}})


def _text(data: dict) -> str:
    if "text" in data:
        return data["text"].strip()
    return " ".join(part["text"] for step in data.get("steps", []) for part in step.get("content") or [] if part.get("type") == "text").strip()


def _rest_time(reply: httpx.Response) -> float:
    try:
        return min(max(float(reply.headers.get("retry-after", 30)), 10), 3600)
    except ValueError:
        return 30


def _wav(audio: np.ndarray) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", ""))
        file.writeframes((audio * 32767).clip(-32768, 32767).astype("<i2").tobytes())
    return out.getvalue()
