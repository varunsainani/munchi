"""Joins the phone, the ear, the runner and the bar."""

from __future__ import annotations

import asyncio
import logging
import platform
import time
from collections.abc import Callable

import numpy as np

from . import __version__
from .brain import Brain
from .browser import Browser
from .config import DATA_DIR, LOCAL_PORT, Settings, pairing_key
from .desktop import Desktop, launch
from .hear import Ear, to_float
from .link import Link
from .runner import Runner
from .store import Store

log = logging.getLogger("munchi")

LONGEST_COMMAND = 30
QUIET_SECONDS = 3.0
MOUSE_NUDGE = 80
CLIPS_TO_LEARN = 5
ALARM_SOUND = "/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga"


class Munchi:
    def __init__(self, settings: Settings, show: Callable[[dict], None] = lambda event: None, port: int = LOCAL_PORT):
        self.settings = settings
        self.show = show
        self.store = Store(DATA_DIR / "munchi.db")
        self.desktop = Desktop()
        self.browser = Browser()
        self.link = Link(pairing_key(), settings.get("RELAY_URL"), port, self.on_message, self.on_audio, self.on_status)
        self.runner = Runner(settings, self.store, self.desktop, self.browser, self.emit, Brain(settings), lambda: self.link.via)
        self.ear: Ear | None = None
        self.listening = False
        self.learning: list[np.ndarray] | None = None
        self._finishing = False
        self._quiet = Quiet()
        self._outbox: asyncio.Queue[dict] = asyncio.Queue()
        self._jobs: set[asyncio.Task] = set()

    async def run(self) -> None:
        names = [n for c in self.settings.contacts for n in (c.name, *c.also)]
        self.emit({"t": "state", "s": "starting"})
        link = asyncio.create_task(self.link.run())
        self.ear = await asyncio.to_thread(Ear, names, self.on_partial)
        self.emit({"t": "state", "s": "idle"})
        await self._welcome()
        log.info("ready")
        await asyncio.gather(link, self._post(), self._alarms(), self._watch_mouse())

    # Sending

    def emit(self, event: dict) -> None:
        self.show(event)
        self._outbox.put_nowait(event)

    async def _post(self) -> None:
        while True:
            await self.link.send(await self._outbox.get())

    async def _welcome(self) -> None:
        if not self.link.connected or not self.ear:
            return
        self.emit({
            "t": "welcome", "laptop": platform.node(), "version": __version__, "via": self.link.via,
            "voice": self.ear.voice.ready, "brain": self.runner.brain.ready,
            "whatsapp": self.settings.has("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID"),
            "email": self.settings.has("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD"),
            "busy": self.runner.busy, "history": self.store.recent()})

    # From the phone

    async def on_status(self, connected: bool, via: str) -> None:
        self.show({"t": "phone", "on": connected, "via": via})
        if not connected and self.listening:
            # Half a sentence is worse than none, so a cut-off command is thrown away.
            self._stop_listening()
            self.show({"t": "state", "s": "idle"})

    async def on_message(self, message: dict) -> None:
        kind = message.get("t")
        if kind == "hi":
            await self._welcome()
        elif self.ear is None:
            await self.link.send({"t": "note", "text": "Munchi is still waking up"})
        elif kind == "listen":
            self._listen(learn=message.get("mode") == "learn")
        elif kind == "done":
            self._finish()
        elif kind == "stop":
            if self.listening:
                self._stop_listening()
                self.emit({"t": "state", "s": "idle"})
            else:
                self.runner.stop()
        elif kind == "pick":
            self.runner.answer(int(message["id"]), int(message["n"]))
        elif kind == "text":
            self.runner.begin(str(message.get("text", ""))[:2000])
        elif kind == "history":
            await self.link.send({"t": "history", "items": self.store.recent()})
        elif kind == "learn_cancel":
            self.learning = None
        elif kind == "forget_voice":
            self.ear.voice.forget()
            self.ear.load_cleaner()
            await self._welcome()

    async def on_audio(self, pcm: bytes) -> None:
        if not self.listening or not self.ear:
            return
        self.ear.feed(pcm)
        self._quiet.add(to_float(pcm))
        if self.ear.heard_seconds() > LONGEST_COMMAND or self._quiet.seconds > QUIET_SECONDS:
            self._finish()

    async def on_partial(self, words: str) -> None:
        if self.listening:
            self.emit({"t": "partial", "text": words})

    # Listening

    def _listen(self, learn: bool) -> None:
        if self.runner.busy and not self.runner.asking:
            return
        self.learning = (self.learning or []) if learn else None
        self._quiet = Quiet()
        self.listening = True
        self.ear.start()
        self.emit({"t": "state", "s": "listening"})

    def _stop_listening(self) -> None:
        self.listening = False
        self.ear.cancel()

    def _finish(self) -> None:
        if not self.listening:
            return
        self.listening = False
        job = asyncio.create_task(self._understand())
        self._jobs.add(job)
        job.add_done_callback(self._jobs.discard)

    async def _understand(self) -> None:
        self.emit({"t": "state", "s": "thinking"})
        if self.learning is not None:
            return await self._learn()
        heard = await self.ear.finish()
        if not heard.is_owner:
            self._no("That didn't sound like you, so I ignored it.")
        elif not heard.text:
            self._no("I didn't hear anything. Tap and speak again.")
        else:
            log.info("heard: %s", heard.text)
            self.emit({"t": "heard", "text": heard.text})
            self.runner.begin(heard.text, heard.audio)

    def _no(self, why: str) -> None:
        if self.runner.asking:
            self.emit({"t": "note", "text": why})
        else:
            self.emit({"t": "result", "ok": False, "text": why, "secs": 0})

    async def _learn(self) -> None:
        clip = self.ear.take_raw()
        if clip is None or len(clip) < 16000 * 1.2:
            self.emit({"t": "learn", "have": len(self.learning), "need": CLIPS_TO_LEARN, "again": True})
            return
        self.learning.append(clip)
        if len(self.learning) >= CLIPS_TO_LEARN:
            clips, self.learning = self.learning, None
            await self.ear.learn(clips)
            self.emit({"t": "learn", "have": CLIPS_TO_LEARN, "need": CLIPS_TO_LEARN, "done": True})
            await self._welcome()
        else:
            self.emit({"t": "learn", "have": len(self.learning), "need": CLIPS_TO_LEARN})
        self.emit({"t": "state", "s": "idle"})

    # In the background

    async def _alarms(self) -> None:
        while True:
            for alarm in self.store.due_alarms():
                self.store.drop_alarm(alarm["id"])
                self.emit({"t": "alarm", "kind": alarm["kind"], "text": alarm["label"]})
                launch("pw-play", ALARM_SOUND)
            await asyncio.sleep(0.5)

    async def _watch_mouse(self) -> None:
        """Moving the mouse always takes the laptop back."""
        start = None
        while True:
            await asyncio.sleep(0.1)
            if not self.runner.busy or self.runner.asking or time.monotonic() - self.desktop.moved_by_us < 1:
                start = None
                continue
            at = self.desktop.pointer()
            start = start or at
            if abs(at[0] - start[0]) + abs(at[1] - start[1]) > MOUSE_NUDGE:
                self.runner.stop("You moved the mouse, so I stopped")
                start = None


class Quiet:
    """Notices when the user has finished, in case they forget the second tap."""

    def __init__(self):
        self.peak, self.floor, self.seconds = 0.0, 1.0, 0.0
        self._spoke = 0.0

    def add(self, audio: np.ndarray) -> None:
        if not len(audio):
            return
        level, length = float(np.sqrt((audio**2).mean())), len(audio) / 16000
        self.peak, self.floor = max(self.peak * 0.995, level), min(self.floor * 1.01, max(level, 1e-4))
        if level > max(0.008, self.floor * 3, self.peak * 0.22):
            self._spoke += length
            self.seconds = 0.0
        elif self._spoke > 0.3:
            self.seconds += length
