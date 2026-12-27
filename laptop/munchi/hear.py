"""Speech to text. Whoever holds the phone can speak, with nothing to set up.

The laptop listens by itself, and shows the words while they are spoken. A sharper
ear on the internet reads the finished sentence as well, if that is allowed.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np
import sherpa_onnx as sherpa

from .config import MODELS_DIR
from .online_ears import OnlineEars

log = logging.getLogger("munchi.hear")

RATE = 16000
SHORTEST = RATE // 4
SPEECH = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
ALWAYS_LISTEN_FOR = (
    "Munchi", "WhatsApp", "YouTube", "udhaar", "do not disturb", "screenshot", "Wikipedia", "Daraz", "qawwali", "Pakistan", "Karachi", "Lahore", "Islamabad",
    "Hyderabad", "Peshawar", "Quetta", "Multan", "Sindh", "Punjab", "Urdu", "Sindhi", "Tamil",
)


@dataclass
class Heard:
    text: str
    audio: np.ndarray


def to_float(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float32) / 32768


def _levels(audio: np.ndarray) -> np.ndarray:
    blocks = audio[: len(audio) // 320 * 320].reshape(-1, 320)
    return np.sqrt((blocks**2).mean(axis=1)) if len(blocks) else np.zeros(1)


def describe(audio: np.ndarray) -> str:
    """For the log: how long and how loud, never what was said."""
    if not len(audio):
        return "no sound arrived"
    levels = _levels(audio)
    return f"{len(audio) / RATE:.1f} s, loudest {np.abs(audio).max():.3f}, speech level {np.percentile(levels, 95):.4f}, background {np.percentile(levels, 10):.4f}"


def loud_enough(audio: np.ndarray) -> bool:
    return len(audio) >= SHORTEST and float(np.percentile(_levels(audio), 95)) > 0.004


def even_out(audio: np.ndarray) -> np.ndarray:
    """A quiet voice is made louder, so distance from the phone matters less."""
    loud = float(np.percentile(np.abs(audio), 99.5)) if len(audio) else 0
    return audio * min(0.5 / loud, 12) if 0 < loud < 0.35 else audio


class Ear:
    def __init__(self, names: list[str] = (), on_partial: Callable[[str], Awaitable[None]] | None = None, online: OnlineEars | None = None):
        self.on_partial, self.online = on_partial, online
        self._speech = self._load(names)
        self._read = ThreadPoolExecutor(1, "munchi-read")
        self._raw: list[np.ndarray] = []
        self._partials: asyncio.Task | None = None

    def _load(self, names: list[str]):
        base = MODELS_DIR / SPEECH
        words = MODELS_DIR / "listen_for.txt"
        words.write_text("\n".join(dict.fromkeys([*ALWAYS_LISTEN_FOR, *names])) + "\n", encoding="utf-8")
        return sherpa.OfflineRecognizer.from_transducer(
            tokens=str(base / "tokens.txt"), encoder=str(base / "encoder.int8.onnx"),
            decoder=str(base / "decoder.int8.onnx"), joiner=str(base / "joiner.int8.onnx"),
            model_type="nemo_transducer", num_threads=4, decoding_method="modified_beam_search",
            hotwords_file=str(words), hotwords_score=1.5, modeling_unit="bpe", bpe_vocab=str(base / "bpe.vocab"))

    def _transcribe(self, audio: np.ndarray) -> str:
        stream = self._speech.create_stream()
        stream.accept_waveform(RATE, np.concatenate([even_out(audio), np.zeros(RATE // 5, np.float32)]))
        self._speech.decode_stream(stream)
        return stream.result.text.strip()

    # One command: start, feed while the user speaks, then finish or cancel

    def start(self, live_words: bool = True) -> None:
        self.cancel()
        self._partials = asyncio.create_task(self._live_words()) if self.on_partial and live_words else None

    def feed(self, pcm: bytes) -> None:
        self._raw.append(to_float(pcm))

    async def so_far(self) -> str:
        """The words up to now, read by the laptop itself. Good enough to tell whether the sentence is over."""
        audio = np.concatenate(self._raw) if self._raw else np.empty(0, np.float32)
        if not loud_enough(audio):
            return ""
        return await asyncio.get_running_loop().run_in_executor(self._read, self._transcribe, audio)

    def heard_seconds(self) -> float:
        return sum(map(len, self._raw)) / RATE

    async def _live_words(self) -> None:
        """Reads what was said so far, again and again, so words appear while speaking."""
        loop, last, size = asyncio.get_running_loop(), "", 0
        while True:
            await asyncio.sleep(0.35)
            audio = np.concatenate(self._raw) if self._raw else np.empty(0, np.float32)
            if len(audio) - size < RATE // 2 or not loud_enough(audio):
                continue
            size = len(audio)
            text = await loop.run_in_executor(self._read, self._transcribe, audio)
            if text and text != last:
                last = text
                await self.on_partial(text)

    def cancel(self) -> None:
        if self._partials:
            self._partials.cancel()
            self._partials = None
        self._raw = []

    async def finish(self) -> Heard:
        raw = np.concatenate(self._raw) if self._raw else np.empty(0, np.float32)
        self.cancel()
        log.info("recording: %s", describe(raw))
        if not loud_enough(raw):
            return Heard("", raw)
        here = asyncio.get_running_loop().run_in_executor(self._read, self._transcribe, raw)
        if self.online and self.online.wanted:
            sharper = await self.online.hear(even_out(raw))
            if sharper is not None:
                return Heard(sharper, raw)
        return Heard(await here, raw)
