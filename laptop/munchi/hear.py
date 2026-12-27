"""Speech to text on this laptop, for one person's voice only.

Three free models work together, all running on the laptop:
  VoxLock   removes other voices while the user speaks
  Parakeet  turns speech into text
  ERes2Net  checks that the speaker is the owner
"""

from __future__ import annotations

import asyncio
import logging
import os
import wave
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import sherpa_onnx as sherpa

from .config import CONFIG_DIR, MODELS_DIR

log = logging.getLogger("munchi.hear")

RATE = 16000
PIECE = RATE * 160 // 1000  # VoxLock keeps up with live speech in pieces this big
SHORTEST = RATE // 4
SPEECH = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
CLEANER = "sherpa-onnx-voxlock-int8"
SPEAKER = "3dspeaker_speech_eres2net_sv_en_voxceleb_16k.onnx"
ALWAYS_LISTEN_FOR = (
    "Munchi", "WhatsApp", "YouTube", "udhaar", "do not disturb", "screenshot", "Wikipedia", "qawwali", "Pakistan", "Karachi", "Lahore", "Islamabad",
    "Hyderabad", "Peshawar", "Quetta", "Multan", "Sindh", "Punjab", "Urdu", "Sindhi", "Tamil",
)


@dataclass
class Heard:
    text: str
    is_owner: bool
    score: float
    audio: np.ndarray


def to_float(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float32) / 32768


def describe(audio: np.ndarray) -> str:
    """For the log: how long and how loud, never what was said."""
    if not len(audio):
        return "no sound arrived"
    blocks = audio[: max(len(audio) // 320, 1) * 320]
    levels = np.sqrt((blocks[: len(blocks) // 320 * 320].reshape(-1, 320) ** 2).mean(axis=1)) if len(blocks) >= 320 else np.array([0.0])
    return f"{len(audio) / RATE:.1f} s, loudest {np.abs(audio).max():.3f}, speech level {np.percentile(levels, 95):.4f}, background {np.percentile(levels, 10):.4f}"


def loud_enough(audio: np.ndarray) -> bool:
    if len(audio) < SHORTEST:
        return False
    blocks = audio[: len(audio) // 320 * 320].reshape(-1, 320)
    levels = np.sqrt((blocks**2).mean(axis=1))
    return float(np.percentile(levels, 95)) > 0.004


class VoicePrint:
    """What the owner sounds like. Kept only on this laptop."""

    def __init__(self, folder: Path = CONFIG_DIR):
        self.vector_path, self.sample_path = folder / "voiceprint.npz", folder / "voiceprint.wav"
        self._model = sherpa.SpeakerEmbeddingExtractor(
            sherpa.SpeakerEmbeddingExtractorConfig(model=str(MODELS_DIR / SPEAKER), num_threads=2))
        self.vector: np.ndarray | None = None
        self.limit, self.clear = 0.5, 0.7
        if self.vector_path.exists():
            saved = np.load(self.vector_path)
            self.vector, self.limit, self.clear = saved["vector"], float(saved["limit"]), float(saved["clear"])

    @property
    def ready(self) -> bool:
        return self.vector is not None

    def _embed(self, audio: np.ndarray) -> np.ndarray:
        stream = self._model.create_stream()
        stream.accept_waveform(RATE, audio)
        stream.input_finished()
        vector = np.array(self._model.compute(stream), dtype=np.float32)
        return vector / (np.linalg.norm(vector) or 1)

    def score(self, audio: np.ndarray) -> float:
        return float(self._embed(audio) @ self.vector) if self.ready else 1.0

    def learn(self, clips: list[np.ndarray]) -> None:
        vectors = np.stack([self._embed(clip) for clip in clips])
        mean = vectors.mean(axis=0)
        mean /= np.linalg.norm(mean)
        # How far the owner drifts from their own average decides how strict to be.
        # Each clip is judged against the others only, the way a new command will be.
        others = [(vectors.sum(axis=0) - v) / np.linalg.norm(vectors.sum(axis=0) - v) for v in vectors]
        own = np.array([v @ other for v, other in zip(vectors, others)])
        self.vector = mean
        self.limit = float(np.clip(own.min() - 0.2, 0.38, 0.55))
        self.clear = float(np.clip(np.median(own) - 0.08, self.limit + 0.05, 0.8))
        self.vector_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(self.vector_path, vector=self.vector, limit=self.limit, clear=self.clear)
        with wave.open(str(self.sample_path), "wb") as out:
            out.setparams((1, 2, RATE, 0, "NONE", ""))
            out.writeframes((np.concatenate(clips) * 32767).clip(-32768, 32767).astype("<i2").tobytes())
        os.chmod(self.vector_path, 0o600)
        os.chmod(self.sample_path, 0o600)

    def forget(self) -> None:
        self.vector = None
        self.vector_path.unlink(missing_ok=True)
        self.sample_path.unlink(missing_ok=True)


class Ear:
    def __init__(self, names: list[str] = (), on_partial: Callable[[str], Awaitable[None]] | None = None):
        self.on_partial = on_partial
        self.voice = VoicePrint()
        self._speech = self._load_speech(names)
        self._cleaner = None
        self._read = ThreadPoolExecutor(1, "munchi-read")
        self._clean = ThreadPoolExecutor(1, "munchi-clean")
        self._raw: list[np.ndarray] = []
        self._cleaned: list[np.ndarray] = []
        self._waiting = np.empty(0, np.float32)
        self._cleaning: list[asyncio.Future] = []
        self._partials: asyncio.Task | None = None
        self.load_cleaner()

    def _load_speech(self, names: list[str]):
        base = MODELS_DIR / SPEECH
        words = MODELS_DIR / "listen_for.txt"
        words.write_text("\n".join(dict.fromkeys([*ALWAYS_LISTEN_FOR, *names])) + "\n", encoding="utf-8")
        return sherpa.OfflineRecognizer.from_transducer(
            tokens=str(base / "tokens.txt"), encoder=str(base / "encoder.int8.onnx"),
            decoder=str(base / "decoder.int8.onnx"), joiner=str(base / "joiner.int8.onnx"),
            model_type="nemo_transducer", num_threads=4, decoding_method="modified_beam_search",
            hotwords_file=str(words), hotwords_score=1.5, modeling_unit="bpe", bpe_vocab=str(base / "bpe.vocab"))

    def load_cleaner(self) -> None:
        base = MODELS_DIR / CLEANER
        if not self.voice.ready or not base.exists():
            self._cleaner = None
            return
        config = sherpa.OfflineSpeechDenoiserVoxLockModelConfig(
            enroll_model=str(base / "enroll.onnx"), chunk_model=str(base / "chunk_int8.onnx"),
            voice_sample=str(self.voice.sample_path))
        self._cleaner = sherpa.OnlineSpeechDenoiser(
            sherpa.OnlineSpeechDenoiserConfig(model=sherpa.OfflineSpeechDenoiserModelConfig(voxlock=config, num_threads=1)))

    def _transcribe(self, audio: np.ndarray) -> str:
        stream = self._speech.create_stream()
        stream.accept_waveform(RATE, np.concatenate([audio, np.zeros(RATE // 5, np.float32)]))
        self._speech.decode_stream(stream)
        return stream.result.text.strip()

    def _scrub(self, piece: np.ndarray, last: bool = False) -> None:
        run = self._cleaner if callable(self._cleaner) else self._cleaner.run
        self._cleaned.append(np.asarray(run(piece, RATE).samples, dtype=np.float32))
        if last:
            self._cleaned.append(np.asarray(self._cleaner.flush().samples, dtype=np.float32))
            self._cleaner.reset()

    # One command: start, feed while the user speaks, then finish or cancel

    def start(self) -> None:
        self.cancel()
        self._partials = asyncio.create_task(self._live_words()) if self.on_partial else None

    def feed(self, pcm: bytes) -> None:
        piece = to_float(pcm)
        self._raw.append(piece)
        if self._cleaner:
            self._waiting = np.concatenate([self._waiting, piece])
            while len(self._waiting) >= PIECE:
                ready, self._waiting = self._waiting[:PIECE], self._waiting[PIECE:]
                self._cleaning.append(asyncio.get_running_loop().run_in_executor(self._clean, self._scrub, ready))

    def heard_seconds(self) -> float:
        return sum(map(len, self._raw)) / RATE

    async def _live_words(self) -> None:
        """Reads what was said so far, again and again, so words appear while speaking."""
        loop, last, size = asyncio.get_running_loop(), "", 0
        while True:
            await asyncio.sleep(0.45)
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
        for job in self._cleaning:
            job.cancel()
        if self._cleaner and self._raw:
            self._clean.submit(self._cleaner.reset)
        self._raw, self._cleaned, self._cleaning, self._waiting = [], [], [], np.empty(0, np.float32)

    def take_raw(self) -> np.ndarray | None:
        """The untouched recording, used to learn the owner's voice."""
        raw = np.concatenate(self._raw) if self._raw else np.empty(0, np.float32)
        log.info("recording: %s", describe(raw))
        self.cancel()
        return raw if loud_enough(raw) else None

    async def finish(self) -> Heard:
        if self._partials:
            self._partials.cancel()
            self._partials = None
        loop = asyncio.get_running_loop()
        raw = np.concatenate(self._raw) if self._raw else np.empty(0, np.float32)
        log.info("recording: %s", describe(raw))
        if not loud_enough(raw):
            self.cancel()
            return Heard("", True, 0, raw)
        jobs, rest = self._cleaning, self._waiting
        score = await loop.run_in_executor(None, self.voice.score, raw)
        best = raw
        if self._cleaner and score < self.voice.clear:
            # Other voices may be mixed in, so it is worth waiting for the cleaned recording.
            last = loop.run_in_executor(self._clean, self._scrub, np.concatenate([rest, np.zeros(RATE // 10, np.float32)]), True)
            await asyncio.gather(*jobs, last)
            cleaned = np.concatenate(self._cleaned)
            self._raw = []  # the cleaner has already been reset
            if loud_enough(cleaned):
                cleaned_score = await loop.run_in_executor(None, self.voice.score, cleaned)
                if cleaned_score > score:
                    best, score = cleaned, cleaned_score
        self.cancel()
        if self.voice.ready and score < self.voice.limit:
            log.info("not the owner: %.2f under %.2f", score, self.voice.limit)
            return Heard("", False, score, best)
        text = await loop.run_in_executor(self._read, self._transcribe, best)
        return Heard(text, True, score, best)

    async def learn(self, clips: list[np.ndarray]) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._clean, self.voice.learn, clips)
        await loop.run_in_executor(self._clean, self.load_cleaner)
