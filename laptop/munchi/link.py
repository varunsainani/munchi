"""Keeps the laptop reachable from the phone, over the relay or a USB cable.

The laptop never opens a port to the network. The relay path is an outgoing
connection, and the USB path listens on this machine only.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable

import websockets
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from . import secure

log = logging.getLogger("munchi.link")

STALE_SECONDS = 20
MAX_FRAME = 256 * 1024

OnMessage = Callable[[dict], Awaitable[None]]
OnAudio = Callable[[bytes], Awaitable[None]]
OnStatus = Callable[[bool, str], Awaitable[None]]


class Link:
    def __init__(self, key: bytes, relay_url: str, port: int, on_message: OnMessage, on_audio: OnAudio, on_status: OnStatus):
        self.key = key
        self.room = secure.room_for(key)
        self.relay_url = relay_url.rstrip("/")
        self.port = port
        self.on_message, self.on_audio, self.on_status = on_message, on_audio, on_status
        self.via = ""
        self.relay_online = False
        self._active: tuple[object, secure.Session] | None = None
        self._clock_offset = 0.0
        self._ids: deque[str] = deque(maxlen=200)
        self._send_lock = asyncio.Lock()

    @property
    def connected(self) -> bool:
        return self._active is not None

    async def run(self) -> None:
        jobs = [self._serve_usb()]
        if self.relay_url:
            jobs.append(self._stay_on_relay())
        await asyncio.gather(*jobs)

    async def send(self, message: dict) -> bool:
        async with self._send_lock:
            if not self._active:
                return False
            socket, session = self._active
            try:
                await socket.send(session.seal_json(message))
                return True
            except websockets.ConnectionClosed:
                return False

    # Transports

    async def _serve_usb(self) -> None:
        async def accept(socket):
            if socket.request.path.partition("?")[0] != f"/r/{self.room}":
                await socket.close(1008, "unknown room")
                return
            await self._listen(socket, "USB")

        async with serve(accept, "127.0.0.1", self.port, max_size=MAX_FRAME, ping_interval=10, ping_timeout=10):
            log.info("USB path ready on port %s", self.port)
            await asyncio.Future()

    async def _stay_on_relay(self) -> None:
        wait = 1
        while True:
            try:
                url = f"{self.relay_url}/r/{self.room}?role=laptop"
                async with connect(url, max_size=MAX_FRAME, ping_interval=20, ping_timeout=15, open_timeout=10) as socket:
                    log.info("relay connected")
                    self.relay_online, wait = True, 1
                    await self._listen(socket, "internet")
            except (OSError, websockets.WebSocketException, asyncio.TimeoutError) as error:
                log.warning("relay unavailable: %s", error)
            self.relay_online = False
            await asyncio.sleep(wait)
            wait = min(wait * 2, 15)

    # One connection

    async def _listen(self, socket, via: str) -> None:
        session: secure.Session | None = None
        try:
            async for frame in socket:
                if isinstance(frame, str):
                    if _peer_left(frame):
                        await self._drop(socket)
                        session = None
                    continue
                if frame[:1] == bytes([secure.HELLO]):
                    try:
                        phone_nonce = secure.read_hello(self.key, frame, secure.PHONE)
                    except secure.BadFrame as error:
                        log.warning("refused a phone: %s", error)
                        continue
                    hello, laptop_nonce = secure.make_hello(self.key, secure.LAPTOP)
                    session = secure.Session(self.key, phone_nonce, laptop_nonce, secure.LAPTOP)
                    await socket.send(hello)
                    continue
                if session is None:
                    continue
                try:
                    kind, body = session.open(frame)
                except secure.BadFrame as error:
                    log.warning("ignored a frame: %s", error)
                    continue
                await self._handle(socket, session, via, kind, body)
        except websockets.ConnectionClosed:
            pass
        finally:
            await self._drop(socket)

    async def _handle(self, socket, session, via, kind, body) -> None:
        if kind == secure.KIND_AUDIO:
            if self._active and self._active[1] is session:
                await self.on_audio(body)
            return
        message = json.loads(body)
        if message.get("t") == "hi":
            self._clock_offset = time.time() - float(message.get("now", time.time() * 1000)) / 1000
            previous = self._active
            self._active, self.via = (socket, session), via
            if previous and previous[0] is not socket:
                # The old path may be dead, so never wait for it to say goodbye.
                self._closing = asyncio.create_task(previous[0].close(1000, "another path took over"))
            await self.on_status(True, via)
            await self.on_message(message)
            return
        if not self._active or self._active[1] is not session:
            return
        if not self._fresh(message):
            log.warning("dropped an old or repeated command")
            return
        await self.on_message(message)

    def _fresh(self, message: dict) -> bool:
        """A command runs once, and only close to the moment it was spoken."""
        command = message.get("id")
        if message.get("t") not in ("listen", "text") or not command:
            return True
        if command in self._ids:
            return False
        self._ids.append(command)
        age = time.time() - (float(message.get("ts", 0)) / 1000 + self._clock_offset)
        return age < STALE_SECONDS

    async def _drop(self, socket) -> None:
        if self._active and self._active[0] is socket:
            self._active, self.via = None, ""
            await self.on_status(False, "")


def _peer_left(text: str) -> bool:
    try:
        return json.loads(text).get("peer") == "down"
    except (ValueError, AttributeError):
        return False
