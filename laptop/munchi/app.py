"""Joins the phone, the ear, the runner and the bar."""

from __future__ import annotations

import asyncio
import logging
import platform
import re
import time
from collections.abc import Callable
from urllib.parse import urlsplit

import numpy as np

from . import __version__
from .actions.pages import keep_addresses_ready
from .actions.system import SINK, players, volume_now
from .actions.web import FINDS
from .brain import Brain
from .browser import Browser
from .config import DATA_DIR, LOCAL_PORT, Settings, pairing_key
from .desktop import Desktop, launch, run
from .hear import ALWAYS_LISTEN_FOR, Ear, to_float
from .link import Link
from .online_ears import OnlineEars
from .profiles import profiles
from .runner import Runner
from .store import Store

log = logging.getLogger("munchi")

LONGEST_COMMAND = 30
QUIET_SECONDS = 3.0
MOUSE_NUDGE = 80
HUSHED = 8
ALARM_SOUND = "/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga"

OFTEN_NEEDED = sorted({urlsplit(url).netloc for url in FINDS.values()} | {"api.groq.com", "generativelanguage.googleapis.com", "www.google.com", "i.ytimg.com"})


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
        self._quiet = Quiet()
        self._sound, self._loud = asyncio.Lock(), None
        self._outbox: asyncio.Queue[dict] = asyncio.Queue()
        self._jobs: set[asyncio.Task] = set()

    async def run(self) -> None:
        names = [n for c in self.settings.contacts for n in (c.name, *c.also)]
        names += [n for p in profiles() for n in (re.sub(r"\.\w+$", "", p.name), p.person) if n]
        self.emit({"t": "state", "s": "starting"})
        self._awake = await asyncio.to_thread(stay_awake)
        link = asyncio.create_task(self.link.run())
        self.ear = await asyncio.to_thread(Ear, names, self.on_partial, OnlineEars(self.settings, [*names, *ALWAYS_LISTEN_FOR]))
        self.emit({"t": "state", "s": "idle"})
        await self._welcome()
        log.info("ready")
        try:
            await asyncio.gather(link, self._post(), self._alarms(), self._watch_mouse(), keep_addresses_ready(OFTEN_NEEDED))
        finally:
            await self._unhush()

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
            "brain": self.runner.brain.ready,
            "whatsapp": self.settings.has("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID"),
            "email": self.settings.has("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD"),
            "jobs": [{"j": job.id, "words": job.words} for job in self.runner.jobs.values()], "history": self.store.recent()})

    # From the phone

    async def on_status(self, connected: bool, via: str) -> None:
        log.info("phone %s", f"connected by {'cable' if via == 'usb' else 'internet'}" if connected else "gone")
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
            if kind in ("listen", "text"):
                await self.link.send({"t": "missed", "text": "I'm just waking up. Try again in a moment."})
        elif kind == "listen":
            self._listen()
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

    def _listen(self) -> None:
        self._quiet = Quiet()
        self.listening = True
        self._background(self._hush())
        self.ear.start()
        self.emit({"t": "state", "s": "listening"})

    def _stop_listening(self) -> None:
        self.listening = False
        self.ear.cancel()
        self._background(self._unhush())

    def _background(self, job) -> None:
        task = asyncio.create_task(job)
        self._jobs.add(task)
        task.add_done_callback(self._jobs.discard)

    async def _hush(self) -> None:
        """Music from the laptop would go straight into the phone's microphone, so it is turned down for a moment."""
        async with self._sound:
            if self._loud is not None:
                return
            level, muted = await asyncio.to_thread(volume_now)
            if not muted and level > HUSHED and any(p.playing for p in await asyncio.to_thread(players)):
                self._loud = level
                await asyncio.to_thread(run, "wpctl", "set-volume", SINK, f"{HUSHED / 100:.2f}")

    async def _unhush(self) -> None:
        async with self._sound:
            if self._loud is not None:
                level, self._loud = self._loud, None
                await asyncio.to_thread(run, "wpctl", "set-volume", SINK, f"{level / 100:.2f}")

    def _finish(self) -> None:
        if not self.listening:
            return
        self.listening = False
        self._background(self._understand())

    async def _understand(self) -> None:
        self.emit({"t": "state", "s": "thinking"})
        await self._unhush()  # before the command runs, because it may be about the volume
        heard = await self.ear.finish()
        if not heard.text:
            self._no("I didn't hear anything. Tap and speak again.")
        else:
            log.info("heard: %s", heard.text)
            self.emit({"t": "heard", "text": heard.text})
            self.runner.begin(heard.text, heard.audio)

    def _no(self, why: str) -> None:
        # Not tied to a job, so it never looks as if a running job had failed.
        self.emit({"t": "missed", "text": why})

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
            if not self.runner.on_screen or time.monotonic() - self.desktop.moved_by_us < 1:
                start = None
                continue
            at = self.desktop.pointer()
            start = start or at
            if abs(at[0] - start[0]) + abs(at[1] - start[1]) > MOUSE_NUDGE:
                self.runner.stop("You moved the mouse, so I stopped", only_screen=True)
                start = None


def stay_awake():
    """Keeps the screen on while Munchi runs. The returned connection holds the request, so it ends with Munchi."""
    from gi.repository import Gio, GLib

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        bus.call_sync("org.gnome.SessionManager", "/org/gnome/SessionManager", "org.gnome.SessionManager", "Inhibit",
                      GLib.Variant("(susu)", ("Munchi", 0, "Munchi is listening", 4 | 8)), None, Gio.DBusCallFlags.NONE, 3000)
        return bus
    except GLib.Error as error:
        log.warning("the screen may turn off: %s", error.message)
        return None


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
