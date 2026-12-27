"""The ear that never stops listening.

The sound of the phone goes to Google's live voice service, which hears when a sentence
is over, leaves talk alone that isn't meant for Munchi, and answers with the actions to
take. It keeps listening while those are carried out.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable

import numpy as np
import websockets

from .actions import tools
from .brain import RULES, _clean
from .config import Settings
from .hear import RATE, to_float

log = logging.getLogger("munchi.live")

ADDRESS = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
MODEL = "gemini-4-live"
SETUP_SECONDS = 9
REST_SECONDS = 120  # after a refusal the backup takes over for this long
LONGEST_WAIT = 300  # pieces of sound kept while connecting, 30 seconds

LISTENING = """

You are listening all the time through a phone, in a room where people also talk to each other. Act only when somebody asks the laptop for something. For chatting, song words, noise, half sentences or talk about something else: call nothing and say nothing.
People speak English with a Pakistani or Indian accent. Think about what makes sense for a laptop: "that Chrome tab", not "date chrome tape".
Call the functions at once, without asking first and without announcing it. Call each one only once per request. For a request with several parts, call all the functions together in the right order. Pages open as tabs in one Chrome window. Use another=window only when they want a separate window or a page on one side of the screen next to another; then open it first and place it after that. "Open Chrome" is `open_app`, "open a Chrome profile" is `open_chrome_profile`. To play a song or video always use `play_video`, never `open_website` or `operate`. "The first video" or "the second result" on a page is `click` with those words. Stay silent afterwards: the laptop shows the result.
If a function result holds a question with options, the next words are probably the answer to it: call `choose`."""

CHOOSE = {
    "name": "choose", "description": "Answer the question Munchi has just asked, when a function result holds a question with options.",
    "parameters": {"type": "object", "properties": {"option": {"type": "string", "description": "the option the user means, word for word from the list"}}, "required": ["option"]},
}

REST = {
    "name": "rest", "description": "Stop listening, only when the user tells Munchi itself to: stop listening, go to sleep, that's all for now, bye Munchi. Not for stopping a task or music.",
    "parameters": {"type": "object", "properties": {}},
}

Call = tuple[str, str, dict]  # id, name, arguments


class Gate:
    """Lets the voice near the phone through. Everything quieter, such as a song in the room, becomes silence."""

    HOLD = 6  # pieces of 100 ms kept open after the last loud one

    def __init__(self):
        self._levels: deque[float] = deque(maxlen=40)
        self._before: deque[bytes] = deque(maxlen=3)
        self._left = 0

    @property
    def open(self) -> bool:
        return self._left > 0

    def take(self, pcm: bytes) -> list[bytes]:
        sound = to_float(pcm)
        level = float(np.sqrt((sound**2).mean())) if len(sound) else 0.0
        around = float(np.percentile(self._levels, 20)) if len(self._levels) >= 10 else 0.0
        self._levels.append(level)
        was_open = self.open
        self._left = self.HOLD if level > max(0.006, 2.2 * around) else max(self._left - 1, 0)
        if not self.open:
            self._before.append(pcm)
            return [bytes(len(pcm))]
        early = [] if was_open else list(self._before)
        self._before.clear()
        return [*early, pcm]


class LiveEar:
    """One long conversation. `act` gets each request, `heard` the words while they are spoken, `lost` the reason if it ends by itself."""

    def __init__(self, settings: Settings, words: list[str], act: Callable[[str, list[Call]], Awaitable[None]],
                 heard: Callable[[str], None], lost: Callable[[str], None], situation: Callable[[], str] = lambda: "", address: str = ADDRESS):
        self.settings, self.words, self.address = settings, list(dict.fromkeys(words))[:150], address
        self.act, self.heard, self.lost, self.situation = act, heard, lost, situation
        self.ready = False
        self._rest_until = 0.0
        self._task: asyncio.Task | None = None
        self._sound: asyncio.Queue[bytes] = asyncio.Queue(LONGEST_WAIT)
        self._socket = None
        self._handle = ""
        self._new_turn()

    @property
    def wanted(self) -> bool:
        return (self.settings.get("HEAR_ONLINE", "yes").lower() != "no" and self.settings.get("LIVE", "yes").lower() != "no"
                and self.settings.has("GEMINI_API_KEY") and time.monotonic() >= self._rest_until)

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        if not self.running:
            self._sound = asyncio.Queue(LONGEST_WAIT)
            self._handle = ""
            self._task = asyncio.create_task(self._stay_connected())

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task:
            task.cancel()
            await asyncio.wait([task], timeout=2)

    def feed(self, pcm: bytes) -> None:
        if self._sound.full():
            self._sound.get_nowait()
        self._sound.put_nowait(pcm)

    async def reply(self, number: str, name: str, result: dict) -> None:
        """Tells the service how it went. SILENT means: know this, but don't start talking about it."""
        if self._socket and self.ready:
            try:
                await self._send(toolResponse={"functionResponses": [{"id": number, "name": name, "response": result, "scheduling": "SILENT"}]})
            except websockets.ConnectionClosed:
                pass

    # The connection

    async def _stay_connected(self) -> None:
        while True:
            began = time.monotonic()
            try:
                again = await self._talk()
            except (OSError, asyncio.TimeoutError, websockets.WebSocketException, ValueError) as error:
                why = _plain(error)
                if self._handle and time.monotonic() - began > 20:  # it worked until now, so go on where it stopped
                    log.info("live voice broke off, connecting again: %s", why)
                    continue
                self._rest_until = time.monotonic() + REST_SECONDS
                log.warning("live voice is not available: %s", why)
                self.lost(why)
                return
            finally:
                self.ready, self._socket = False, None
            if not again:
                return
            log.info("live voice moves to a new connection")

    def _setup(self) -> dict:
        functions = [{"name": t["name"], "description": t["description"], "parameters": t["parameters"], "behavior": "NON_BLOCKING"} for t in tools()]
        return {
            "model": f"models/{self.settings.get('LIVE_MODEL', MODEL)}", "generationConfig": {"responseModalities": ["AUDIO"]},
            "systemInstruction": {"parts": [{"text": RULES + LISTENING + self.situation()}]},
            "tools": [{"functionDeclarations": [*functions, *({**extra, "behavior": "NON_BLOCKING"} for extra in (CHOOSE, REST))]}],
            "inputAudioTranscription": {}, "contextWindowCompression": {"slidingWindow": {}},
            "sessionResumption": {"handle": self._handle} if self._handle else {},
            "realtimeInputConfig": {"automaticActivityDetection": {"silenceDurationMs": 550}, "activityHandling": "NO_INTERRUPTION"},
        }

    async def _talk(self) -> bool:
        """One connection. True means the service wants to go on over a new one."""
        began = time.monotonic()
        async with websockets.connect(f"{self.address}?key={self.settings.get('GEMINI_API_KEY')}", max_size=None, open_timeout=SETUP_SECONDS) as socket:
            self._socket = socket
            await self._send(setup=self._setup())
            first = json.loads(await asyncio.wait_for(socket.recv(), SETUP_SECONDS))
            if "setupComplete" not in first:
                raise ValueError("it didn't accept the start")
            self.ready = True
            log.info("live voice ready after %.1f s", time.monotonic() - began)
            speaking = asyncio.create_task(self._send_sound())
            try:
                async for message in socket:
                    if await self._take(json.loads(message)):
                        return True
            finally:
                speaking.cancel()
        return False

    async def _send(self, **message) -> None:
        await self._socket.send(json.dumps(message))

    async def _send_sound(self) -> None:
        while True:
            pcm = await self._sound.get()
            while len(pcm) < RATE // 2 and not self._sound.empty():  # catching up after connecting
                pcm += self._sound.get_nowait()
            await self._send(realtimeInput={"audio": {"data": base64.b64encode(pcm).decode(), "mimeType": f"audio/pcm;rate={RATE}"}})

    # What comes back

    def _new_turn(self) -> None:
        self._words, self._calls, self._flush = "", [], None

    async def _take(self, message: dict) -> bool:
        if update := message.get("sessionResumptionUpdate"):
            self._handle = update.get("newHandle") or self._handle
        content = message.get("serverContent", {})
        if text := content.get("inputTranscription", {}).get("text"):
            self._words += text
            self.heard(self._words.strip())
        if asked := message.get("toolCall", {}).get("functionCalls"):
            self._calls += [(str(call.get("id", "")), call["name"], _clean(call.get("args") or {})) for call in asked]
            self._later()
        if content.get("turnComplete"):
            if self._calls:
                self._later(0.05)
            elif self._words.strip():
                log.info("not for me: %s words", len(self._words.split()))
                self._new_turn()
                self.heard("")
        return "goAway" in message

    def _later(self, seconds: float = 0.25) -> None:
        """Calls for one sentence come in several messages, and its words sometimes just after them."""
        if self._flush:
            self._flush.cancel()
        self._flush = asyncio.create_task(self._hand_over(seconds))

    async def _hand_over(self, seconds: float) -> None:
        await asyncio.sleep(seconds)
        for _ in range(8):
            if self._words.strip():
                break
            await asyncio.sleep(0.05)
        words, calls = self._words.strip(), self._calls
        self._new_turn()
        await self.act(words, calls)


def _plain(error: Exception) -> str:
    """The reason without the address, because the address holds the key."""
    import re

    return re.sub(r"key=[\w.-]+", "key=...", f"{type(error).__name__}: {error}")[:200]
