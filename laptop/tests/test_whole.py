"""Every part of Munchi has to load. The other tests use its parts one by one, so they can miss a broken one."""

import importlib
import pkgutil
import sys

import pytest

import munchi

OTHER = "munchi.ubuntu" if sys.platform == "win32" else "munchi.windows"
PARTS = [m.name for m in pkgutil.walk_packages(munchi.__path__, "munchi.") if not m.name.startswith(OTHER)]


@pytest.mark.parametrize("part", PARTS)
def test_loads(part):
    importlib.import_module(part)


def test_the_important_parts_are_covered():
    assert {"munchi.app", "munchi.__main__", "munchi.mic", "munchi.ready", "munchi.hear", "munchi.eyes"} <= set(PARTS)


@pytest.mark.parametrize("on,via,said", [(True, "USB", "phone connected by cable"), (True, "internet", "phone connected by internet"), (False, "", "phone gone")])
async def test_the_log_says_how_the_phone_is_connected(caplog, on, via, said):
    from types import SimpleNamespace

    from munchi.app import Munchi

    caplog.set_level("INFO", "munchi")
    await Munchi.on_status(SimpleNamespace(show=lambda event: None, listening=False), on, via)
    assert said in caplog.text


async def test_the_whole_program_starts_and_answers(monkeypatch, tmp_path):
    """Built from its real parts, only without a desktop, a phone and the internet."""
    import asyncio

    from munchi import app, config

    class Ear:
        can_read = True

        def __init__(self, *_):
            pass

    class Link:
        connected, via = True, "USB"

        def __init__(self, *_):
            self.sent = []

        async def run(self):
            await asyncio.sleep(60)

        async def send(self, message):
            self.sent.append(message)

    async def nothing(*_):
        await asyncio.sleep(60)

    monkeypatch.setattr(app, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app, "Desktop", lambda: None)
    monkeypatch.setattr(app, "Ear", Ear)
    monkeypatch.setattr(app, "Link", Link)
    monkeypatch.setattr(app, "pairing_key", lambda: bytes(32))
    monkeypatch.setattr(app, "keep_addresses_ready", nothing)
    monkeypatch.setattr(app.host, "stay_awake", lambda: None)
    made = app.Munchi(config.Settings({"LIVE": "no"}, []))
    running = asyncio.create_task(made.run())
    async with asyncio.timeout(10):
        while not any(m["t"] == "welcome" for m in made.link.sent):
            await asyncio.sleep(0.02)
            assert not running.done(), running.exception()
        await made.on_message({"t": "text", "text": "what is 6 times 7"})
        while not any(m["t"] == "result" for m in made.link.sent):
            await asyncio.sleep(0.02)
    running.cancel()
    assert next(m for m in made.link.sent if m["t"] == "result")["text"] == "6 × 7 = 42"
