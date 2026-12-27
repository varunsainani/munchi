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
