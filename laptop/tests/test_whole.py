"""Every part of Munchi has to load. The other tests use its parts one by one, so they can miss a broken one."""

import importlib
import pkgutil

import pytest

import munchi

PARTS = [m.name for m in pkgutil.walk_packages(munchi.__path__, "munchi.")]


@pytest.mark.parametrize("part", PARTS)
def test_loads(part):
    importlib.import_module(part)


def test_the_important_parts_are_covered():
    assert {"munchi.app", "munchi.__main__", "munchi.mic", "munchi.ready", "munchi.hear", "munchi.eyes"} <= set(PARTS)
