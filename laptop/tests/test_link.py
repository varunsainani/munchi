import asyncio
import json
import os
import secrets
import time

import pytest
from phone import Phone
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from munchi import secure
from munchi.link import Link

RELAY = os.environ.get("MUNCHI_TEST_RELAY", "")


def test_sealed_frames_open_only_once_and_in_order():
    key = secrets.token_bytes(32)
    a, b = secrets.token_bytes(16), secrets.token_bytes(16)
    phone = secure.Session(key, a, b, secure.PHONE)
    laptop = secure.Session(key, a, b, secure.LAPTOP)
    first, second = phone.seal_json({"n": 1}), phone.seal_json({"n": 2})
    assert laptop.open(first)[1] == b'{"n": 1}'
    with pytest.raises(secure.BadFrame):
        laptop.open(first)
    assert laptop.open(second)[0] == secure.KIND_JSON
    with pytest.raises(secure.BadFrame):
        phone.open(phone.seal_json({"n": 3}))  # a frame cannot be reflected back


def test_damaged_frame_does_not_break_the_next_one():
    key, a, b = secrets.token_bytes(32), b"a" * 16, b"b" * 16
    phone, laptop = secure.Session(key, a, b, secure.PHONE), secure.Session(key, a, b, secure.LAPTOP)
    good = phone.seal_json({"n": 1})
    with pytest.raises(secure.BadFrame):
        laptop.open(good[:-1] + bytes([good[-1] ^ 1]))
    assert laptop.open(good)[1] == b'{"n": 1}'


def test_hello_needs_the_pairing_key():
    hello, _ = secure.make_hello(b"x" * 32, secure.PHONE)
    with pytest.raises(secure.BadFrame):
        secure.read_hello(b"y" * 32, hello, secure.PHONE)


class Laptop:
    def __init__(self, relay=""):
        self.key = secrets.token_bytes(32)
        self.got, self.pcm, self.status = [], b"", []
        self.port = 20000 + secrets.randbelow(20000)
        self.link = Link(self.key, relay, self.port, self.message, self.audio, self.changed)

    async def message(self, m):
        self.got.append(m)
        if m["t"] == "text":
            await self.link.send({"t": "echo", "text": m["text"]})

    async def audio(self, pcm):
        self.pcm += pcm

    async def changed(self, up, via):
        self.status.append((up, via))

    async def __aenter__(self):
        self.job = asyncio.create_task(self.link.run())
        await asyncio.sleep(0.2)
        return self

    async def __aexit__(self, *_):
        self.job.cancel()
        await asyncio.gather(self.job, return_exceptions=True)


PATHS = ["usb", pytest.param("relay", marks=pytest.mark.skipif(not RELAY, reason="needs MUNCHI_TEST_RELAY"))]


@pytest.mark.parametrize("path", PATHS)
async def test_command_and_audio_arrive(path):
    relayed = path == "relay"
    async with Laptop(RELAY if relayed else "") as laptop:
        base = RELAY if relayed else f"ws://127.0.0.1:{laptop.port}"
        async with Phone(laptop.key, base, relayed) as phone:
            await asyncio.wait_for(phone.ready.wait(), 10)
            await phone.text("open chrome")
            assert (await phone.until(lambda m: m["t"] == "echo"))["text"] == "open chrome"
            for i in range(20):
                await phone.audio(bytes([i]) * 3200)
            await phone.text("done")
            await phone.until(lambda m: m.get("text") == "done")
            assert laptop.pcm == b"".join(bytes([i]) * 3200 for i in range(20))
            assert laptop.status[-1] == (True, "internet" if path == "relay" else "USB")
        await asyncio.sleep(1.5 if relayed else 0.4)
        assert laptop.status[-1] == (False, "")
        async with Phone(laptop.key, base, relayed) as phone:
            await asyncio.wait_for(phone.ready.wait(), 10)
            await phone.text("back again")
            await phone.until(lambda m: m.get("text") == "back again")


class SlowRelay:
    """Behaves like the real relay, on a network with a long delay."""

    def __init__(self, delay: float):
        self.delay, self.sockets = delay, {}

    async def accept(self, socket):
        role = socket.request.path.rpartition("=")[2]
        other = {"phone": "laptop", "laptop": "phone"}[role]
        self.sockets[role] = socket
        self.later(socket, json.dumps({"peer": "up" if other in self.sockets else "down"}))
        if other in self.sockets:
            self.later(self.sockets[other], json.dumps({"peer": "up"}))
        async for frame in socket:
            if other in self.sockets:
                self.later(self.sockets[other], frame)

    def later(self, socket, frame):
        asyncio.get_running_loop().call_later(self.delay, lambda: asyncio.ensure_future(socket.send(frame)))


async def test_first_command_is_not_lost_on_a_slow_network():
    relay = SlowRelay(0.15)
    async with serve(relay.accept, "127.0.0.1", 0) as server:
        base = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        async with Laptop(base) as laptop:
            await asyncio.sleep(0.4)
            async with Phone(laptop.key, base, relayed=True) as phone:
                await asyncio.wait_for(phone.ready.wait(), 5)
                await phone.text("spoken straight away")
                await phone.until(lambda m: m.get("text") == "spoken straight away", 3)
                assert [m["t"] for m in laptop.got] == ["hi", "text"], "exactly one greeting"


async def test_wrong_room_is_refused():
    async with Laptop() as laptop:
        async with connect(f"ws://127.0.0.1:{laptop.port}/r/{'0' * 32}") as stranger:
            with pytest.raises(ConnectionClosed):
                await stranger.recv()


async def test_right_room_but_wrong_key_gets_no_answer():
    async with Laptop() as laptop:
        stranger = Phone(secrets.token_bytes(32), f"ws://127.0.0.1:{laptop.port}")
        stranger.url = f"ws://127.0.0.1:{laptop.port}/r/{laptop.link.room}"
        async with stranger:
            await asyncio.sleep(0.3)
            assert stranger.session is None
        assert laptop.got == [] and not laptop.link.connected


async def test_old_and_repeated_commands_are_dropped():
    async with Laptop() as laptop:
        async with Phone(laptop.key, f"ws://127.0.0.1:{laptop.port}") as phone:
            await asyncio.sleep(0.2)
            now = time.time() * 1000
            await phone.say({"t": "text", "id": "a", "ts": now, "text": "once"})
            await phone.say({"t": "text", "id": "a", "ts": now, "text": "twice"})
            await phone.say({"t": "text", "id": "b", "ts": now - 60_000, "text": "late"})
            await phone.raw(phone.sent_frames[-3])  # a captured frame played again
            await phone.text("last")
            await phone.until(lambda m: m.get("text") == "last")
            assert [m["text"] for m in laptop.got if m["t"] == "text"] == ["once", "last"]


async def test_newest_phone_connection_wins():
    async with Laptop() as laptop:
        base = f"ws://127.0.0.1:{laptop.port}"
        async with Phone(laptop.key, base) as old:
            await asyncio.sleep(0.2)
            async with Phone(laptop.key, base) as new:
                await asyncio.sleep(0.3)
                await new.text("from new")
                await new.until(lambda m: m.get("text") == "from new")
                assert old.socket.close_code is not None
                assert laptop.link.connected
