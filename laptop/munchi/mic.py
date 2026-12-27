"""The laptop's own microphone in place of the phone: for trying things out, and as a spare when the phone fails."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid

from websockets.asyncio.client import connect

from . import secure
from .config import LOCAL_PORT, pairing_key

PIECE = 3200
SOURCE = os.environ.get("MUNCHI_MIC", "default")
CLIPS = [
    "Munchi, open YouTube and play my favourite song.", "Send a message to my friend saying I will be there in ten minutes.",
    "Set the volume to fifty percent and turn on dark mode.", "Remind me to call the supplier tomorrow morning at nine.",
    "Take a screenshot, then open the calculator on my laptop.",
]


class Remote:
    """Speaks to Munchi exactly as the phone does."""

    def __init__(self, port: int = LOCAL_PORT):
        self.key, self.port = pairing_key(), port
        self.session, self.ready = None, asyncio.Event()
        self.heard: asyncio.Queue[dict] = asyncio.Queue()

    async def __aenter__(self):
        self.socket = await connect(f"ws://127.0.0.1:{self.port}/r/{secure.room_for(self.key)}?role=phone", open_timeout=5)
        hello, self.nonce = secure.make_hello(self.key, secure.PHONE)
        await self.socket.send(hello)
        self.reader = asyncio.create_task(self._read())
        await asyncio.wait_for(self.ready.wait(), 5)
        return self

    async def __aexit__(self, *_):
        self.reader.cancel()
        await self.socket.close()

    async def _read(self):
        async for frame in self.socket:
            if isinstance(frame, str):
                continue
            if frame[0] == secure.HELLO:
                other = secure.read_hello(self.key, frame, secure.LAPTOP)
                self.session = secure.Session(self.key, self.nonce, other, secure.PHONE)
                await self.say({"t": "hi", "device": "Laptop microphone", "now": time.time() * 1000})
                self.ready.set()
                continue
            _, body = self.session.open(frame)
            await self.heard.put(json.loads(body))

    async def say(self, message: dict) -> None:
        await self.socket.send(self.session.seal_json(message))

    async def sound(self, pcm: bytes) -> None:
        await self.socket.send(self.session.seal(secure.KIND_AUDIO, pcm))

    async def listen(self, learn: bool = False) -> None:
        await self.say({"t": "listen", "id": uuid.uuid4().hex, "ts": time.time() * 1000, **({"mode": "learn"} if learn else {})})


async def record(remote: Remote, stop: asyncio.Event) -> None:
    recorder = await asyncio.create_subprocess_exec(
        "ffmpeg", "-loglevel", "error", "-f", "pulse", "-fragment_size", str(PIECE * 3), "-i", SOURCE, "-ar", "16000", "-ac", "1", "-f", "s16le", "-flush_packets", "1", "-",
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        while not stop.is_set():
            await remote.sound(await recorder.stdout.readexactly(PIECE))
    except asyncio.IncompleteReadError:
        print("  The microphone stopped.")
    finally:
        if recorder.returncode is None:
            recorder.terminate()
        await recorder.wait()


async def enter(prompt: str) -> str:
    print(prompt, end="", flush=True)
    return (await asyncio.get_running_loop().run_in_executor(None, sys.stdin.readline)).strip()


async def one_command(remote: Remote, learn: bool = False) -> None:
    stop = asyncio.Event()
    await remote.listen(learn)
    job = asyncio.create_task(record(remote, stop))
    await enter("  Listening. Press Enter when you're done. ")
    stop.set()
    await job
    await remote.say({"t": "done"})


async def show(remote: Remote) -> None:
    """Prints what Munchi understood and did. The bar on the screen shows the same."""
    while True:
        event = await remote.heard.get()
        kind = event["t"]
        if kind == "heard":
            print(f"\n  heard: {event['text']}")
        elif kind == "ask":
            print(f"\n  {event['q']} " + "  ".join(f"[{i + 1}] {o}" for i, o in enumerate(event["options"])))
        elif kind in ("result", "missed"):
            print(f"\n  {'done' if event.get('ok') else 'no'}: {event['text']}")
        elif kind == "learn":
            remote.learned = event


async def main() -> None:
    try:
        remote = await Remote().__aenter__()
    except (OSError, asyncio.TimeoutError):
        sys.exit("Munchi isn't running. Start it first with: munchi")
    remote.learned = None
    shower = asyncio.create_task(show(remote))
    print("\nThe laptop's microphone is Munchi's ear now.\n  Enter   speak, then Enter again\n  learn   teach Munchi your voice\n  stop    stop what it is doing\n  quit    leave\nYou can also type a command.\n")
    try:
        while True:
            words = await enter("> ")
            if words in ("quit", "exit", "q"):
                break
            if words == "learn":
                have = 0
                while have < len(CLIPS):
                    remote.learned = None
                    await enter(f"\n  {have + 1} of {len(CLIPS)}. Press Enter, then read: “{CLIPS[have]}” ")
                    await one_command(remote, learn=True)
                    while remote.learned is None:
                        await asyncio.sleep(0.1)
                    if remote.learned.get("again"):
                        print("  " + remote.learned.get("why", "Once more, please."))
                    have = remote.learned["have"]
                print("\n  Munchi knows your voice now.")
            elif words == "stop":
                await remote.say({"t": "stop"})
            elif words:
                await remote.say({"t": "text", "id": uuid.uuid4().hex, "ts": time.time() * 1000, "text": words})
                await asyncio.sleep(0.3)
            else:
                await one_command(remote)
                await asyncio.sleep(0.3)
    finally:
        shower.cancel()
        await remote.__aexit__()
