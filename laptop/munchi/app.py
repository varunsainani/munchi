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

from . import host
from .actions.apps import app_names
from .actions.core import Failed, check_args
from .actions.pages import keep_addresses_ready
from .actions.system import players, volume_now
from .actions.web import FINDS
from .brain import Brain
from .browser import Browser
from .config import DATA_DIR, LOCAL_PORT, Settings, pairing_key
from .desktop import Desktop
from .hear import ALWAYS_LISTEN_FOR, Ear, fetch_model, to_float
from .invites import watch as watch_requests
from .link import Link
from .live import ANSWER_SECONDS, LiveEar, Turns
from .online_ears import OnlineEars
from .profiles import profiles
from .rules import keep_back, only_a_scrap, patience, tidy
from .report import version
from .runner import STOP_WORDS, TRY_AGAIN, Runner
from .store import Store

log = logging.getLogger("munchi")

LONGEST_COMMAND = 30
OFTEN_SAID = ("Munchi", "Slack", "Telegram", "Gmail", "WhatsApp", "YouTube", "Chrome", "tab", "Wikipedia", "Daraz", "GitHub", "Claude Code", "Karachi", "Lahore", "Islamabad", "Coke Studio")
QUIET_SECONDS = 3.0
MOUSE_NUDGE = 80
HUSHED = 8
REST_WORDS = re.compile(r"(?:munchi )?(?:stop listening|go to sleep|that'?s all(?: for now)?|you can (?:rest|sleep)|good ?bye(?: munchi)?|bye(?: bye)?(?: munchi)?)(?: munchi)?", re.I)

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
        self.staying = False  # listening until the user ends it, not just for one command
        self.live: LiveEar | None = None
        self._turns: Turns | None = None
        self._speech, self._stopped_at = 0, -60.0
        self._quiet = Quiet()
        self._sound, self._loud = asyncio.Lock(), None
        self._outbox: asyncio.Queue[dict] = asyncio.Queue()
        self._jobs: set[asyncio.Task] = set()

    async def run(self) -> None:
        names = [n for c in self.settings.contacts for n in (c.name, *c.also)]
        names += [n for p in profiles() for n in (re.sub(r"\.\w+$", "", p.name), p.person, p.full) if n]
        spoken = [*names, *OFTEN_SAID, *await asyncio.to_thread(app_names)]
        self.emit({"t": "state", "s": "starting"})
        self._awake = await asyncio.to_thread(host.stay_awake)
        link = asyncio.create_task(self.link.run())
        self.ear = await asyncio.to_thread(Ear, names, self.on_partial, OnlineEars(self.settings, [*names, *ALWAYS_LISTEN_FOR]))
        self.live = LiveEar(self.settings, spoken, self.on_request, self.on_live_words, self.on_live_lost, self.on_unasked, lambda: self.runner.situation("it"))
        self.emit({"t": "state", "s": "idle"})
        await self._welcome()
        if not self.ear.can_read:
            self._background(self._bring_model())
        self._background(watch_requests(self.settings))
        log.info("ready: Munchi %s on %s", version(), platform.platform())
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
            "t": "welcome", "laptop": platform.node(), "version": version(), "via": self.link.via,
            "brain": self.runner.brain.ready,
            "whatsapp": self.settings.has("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID"),
            "email": self.settings.has("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD"),
            "jobs": [{"j": job.id, "words": job.words} for job in self.runner.jobs.values()], "history": self.store.recent()})

    # From the phone

    async def on_status(self, connected: bool, via: str) -> None:
        log.info("phone %s", f"connected by {'cable' if via == 'USB' else 'internet'}" if connected else "gone")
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
            self._stay() if message.get("mode") == "stay" else self._listen()
        elif kind == "done":
            self._finish()
        elif kind == "rest":
            self._stop_listening()
            self.emit({"t": "state", "s": "idle"})
        elif kind == "stop":
            if self.listening and not self.staying:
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
        if self.staying and self._turns:
            return self._hear_on(pcm)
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

    # Listening until the user ends it

    def _stay(self) -> None:
        self.listening = self.staying = True
        self._turns = Turns(self._sentence_begins, self._sentence_goes_on, self._sentence_ends, self.ear.so_far, self._wait)
        self.ear.cancel()
        if self.live.wanted:
            self.live.start()
        self.emit({"t": "state", "s": "listening"})

    def _wait(self, words: str) -> float:
        try:
            usual = min(max(float(self.settings.get("LISTEN_PATIENCE", "1.5")), 0.4), 4)
        except ValueError:
            usual = 1.5
        if not self.ear.can_read:
            return usual  # without the speech model only the silence tells
        if keep_back(words):
            self._keep_back()
        return patience(words, usual, answering=self.runner.asking)

    async def _bring_model(self) -> None:
        """Munchi already works through the internet. With the speech model it also reads along by itself."""
        try:
            await asyncio.to_thread(fetch_model, lambda part: self.show({"t": "model", "part": part}))
            await asyncio.to_thread(self.ear.load)
            log.info("the speech model is here")
        except Exception as error:  # noqa: BLE001  no reason to stop working
            log.warning("the speech model could not be fetched: %s", type(error).__name__)

    def _keep_back(self) -> bool:
        """The laptop has read "stop" itself. That can't wait for an answer from the internet."""
        if self.runner.busy and self.runner.stop():
            log.info("stopped by voice")
            self._stopped_at = time.monotonic()
        return time.monotonic() - self._stopped_at < 5

    def on_unasked(self, words: str) -> None:
        """The voice service took these words for chatting. For "stop" that would be a mistake."""
        if keep_back(words):
            self._keep_back()
        elif self.runner.asking:
            self.runner.choose(words)

    def _hear_on(self, pcm: bytes) -> None:
        self._turns.take(pcm)

    def _sentence_begins(self) -> None:
        self.runner.somebody_speaks = True
        self._speech += 1
        self._background(self._hush())
        self.ear.start(live_words=not self.live.running)
        if self.live.running:
            self.live.begin()

    def _sentence_goes_on(self, pcm: bytes) -> None:
        self.ear.feed(pcm)  # the laptop reads along, to know when the sentence is over
        if self.live.running:
            self.live.feed(pcm)

    async def _speech_over(self, number: int) -> None:
        await asyncio.sleep(ANSWER_SECONDS)  # by then its answer is there
        if number == self._speech:
            self.runner.somebody_speaks = False

    def _sentence_ends(self) -> None:
        self._background(self._speech_over(self._speech))
        self._background(self._unhush())
        if self.live.running:
            self.live.end()
            self.ear.cancel()
        else:
            self._background(self._one_sentence())

    async def _one_sentence(self) -> None:
        """Without the live voice service, each sentence is understood on its own, as with a single tap."""
        heard = await self.ear.finish()
        if REST_WORDS.fullmatch(tidy(heard.text)):
            await self.on_request(heard.text, [])
        elif len(heard.text.split()) > 1 or tidy(heard.text).lower() in STOP_WORDS or self.runner.asking:
            log.info("heard: %s", heard.text)
            self.emit({"t": "partial", "text": heard.text})
            self.runner.begin(heard.text, heard.audio)

    def on_live_words(self, words: str) -> None:
        self.emit({"t": "partial", "text": words})

    def on_live_lost(self, why: str) -> None:
        if self.staying:
            self.emit({"t": "note", "text": "Listening another way now. It may be a little slower"})

    async def on_request(self, words: str, calls: list[tuple[str, str, dict]]) -> None:
        """What the live voice service understood: the words of one sentence and the actions for it."""
        log.info("heard: %s -> %s", words, ", ".join(name for _, name, _ in calls))
        self.emit({"t": "partial", "text": ""})  # from here on the job itself shows the words
        await self._unhush()  # before the command runs, because it may be about the volume
        said = tidy(words).lower()
        if REST_WORDS.fullmatch(said) or [name for _, name, _ in calls] == ["rest"]:
            self._stop_listening()
            self.emit({"t": "state", "s": "idle"})
            return
        if keep_back(words) and self._keep_back():
            return
        if said in STOP_WORDS or said in TRY_AGAIN:
            self.runner.begin(words)
            return
        if self.runner.asking and (self.runner.choose(words) or any(name == "choose" and self.runner.choose(str(args.get("option", ""))) for _, name, args in calls)):
            return
        if self.runner.asking and any(name in ("send_chat", "send_email", "send_whatsapp") for _, name, _ in calls):
            await self.runner.drop_question()  # "no, tell him six o'clock" replaces the message that was read out
        if only_a_scrap(words):
            log.info("only a scrap, so nothing is done")
            for number, name, _ in calls:
                await self.live.reply(number, name, {"error": "Not done. That was only a piece of a sentence. Wait for the rest."})
            return
        good = []
        for number, name, args in calls:
            try:
                if name != "choose" and (name, args) not in [(n, a) for _, n, a in good]:
                    good.append((number, name, check_args(name, args)))
            except Failed as error:
                await self.live.reply(number, name, {"error": str(error)})
        if not good:
            return
        first = good[0]
        job = self.runner.begin_calls(
            words, [(name, args) for _, name, args in good],
            lambda question, options: self._background(self.live.reply(first[0], first[1], {"question": question, "options": options})))
        if job:
            self._background(self._report(job, good))

    async def _report(self, job, calls: list[tuple[str, str, dict]]) -> None:
        await asyncio.wait([job.task])
        for number, name, _ in calls:
            await self.live.reply(number, name, {"result" if job.ok else "error": job.result or "stopped", "windows": self.runner.windows_now().strip()})

    def _stop_listening(self) -> None:
        self.listening = False
        if self.staying:
            self.staying, self._turns, self.runner.somebody_speaks = False, None, False
            self._background(self.live.stop())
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
                await asyncio.to_thread(host.set_level, HUSHED)

    async def _unhush(self) -> None:
        async with self._sound:
            if self._loud is not None:
                level, self._loud = self._loud, None
                await asyncio.to_thread(host.set_level, level)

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
                host.play_sound()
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
