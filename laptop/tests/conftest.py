import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def nothing_real_opens(monkeypatch):
    """No test may start a program or press a key on the real desktop."""
    from munchi import app, browser
    from munchi.actions import apps, notes, web
    if sys.platform == "win32":
        from munchi.windows import host as system
    else:
        from munchi.ubuntu import host as system

    def refuse(*command):
        raise AssertionError(f"a test tried to start {command[0]}")

    for module in (app, browser, apps, notes, web, system):
        if hasattr(module, "launch"):
            monkeypatch.setattr(module, "launch", refuse)
