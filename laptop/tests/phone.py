"""A stand-in phone that speaks the same protocol as the Android app."""

from __future__ import annotations

import asyncio
import json
import time
import uuid

from websockets.asyncio.client import connect

from munchi import secure


class Phone:
    def __init__(self, key: bytes, base: str, relayed: bool = False):
        self.key = key
        self.relayed = relayed
        self.ready = asyncio.Event()
        self.url = f"{base}/r/{secure.room_for(key)}?role=phone"
        self.inbox: list[dict] = []
        self.new = asyncio.Event()
        self.sent_frames: list[bytes] = []
        self.session = None

    async def __aenter__(self):
        for left in (2, 1, 0):  # bad Wi-Fi happens, and the real app tries again too
            try:
                self.socket = await connect(self.url, open_timeout=5)
                break
            except TimeoutError:
                if not left:
                    raise
        self.reader = asyncio.create_task(self._read())
        if not self.relayed:  # the relay says when to greet
            await self.greet()
        return self

    async def __aexit__(self, *_):
        self.reader.cancel()
        await self.socket.close()

    async def greet(self):
        hello, self.nonce = secure.make_hello(self.key, secure.PHONE)
        await self.socket.send(hello)

    async def _read(self):
        async for frame in self.socket:
            if isinstance(frame, str):
                if json.loads(frame).get("peer") == "up":
                    await self.greet()
                continue
            if frame[0] == secure.HELLO:
                other = secure.read_hello(self.key, frame, secure.LAPTOP)
                self.session = secure.Session(self.key, self.nonce, other, secure.PHONE)
                await self.say({"t": "hi", "device": "Test phone", "now": time.time() * 1000})
                self.ready.set()
                continue
            _, body = self.session.open(frame)
            self.inbox.append(json.loads(body))
            self.new.set()

    async def raw(self, frame: bytes):
        self.sent_frames.append(frame)
        await self.socket.send(frame)

    async def say(self, message: dict):
        await self.raw(self.session.seal_json(message))

    async def audio(self, pcm: bytes):
        await self.raw(self.session.seal(secure.KIND_AUDIO, pcm))

    async def text(self, words: str, **extra) -> str:
        command = uuid.uuid4().hex
        await self.say({"t": "text", "id": command, "ts": time.time() * 1000, "text": words, **extra})
        return command

    async def until(self, check, timeout: float = 5):
        async with asyncio.timeout(timeout):
            while True:
                for message in self.inbox:
                    if check(message):
                        return message
                self.new.clear()
                await self.new.wait()
