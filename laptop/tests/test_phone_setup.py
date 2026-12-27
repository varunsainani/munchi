import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from munchi import __main__ as main
from munchi.config import Settings

APK = Path(main.__file__).resolve().parents[2] / "Munchi.apk"


@pytest.fixture
def cable(monkeypatch):
    """A pretend phone on the cable. `says` holds its answers, `asked` what it was asked."""
    says, asked = {"devices": "List of devices attached\nabc123\tdevice"}, []

    def run(command, **_):
        words = " ".join(command[1:])
        asked.append(words)
        answer = next((text for start, text in says.items() if words.startswith(start)), "")
        return SimpleNamespace(returncode=int(answer.startswith("!")), stdout=answer.removeprefix("!"), stderr="")

    monkeypatch.setattr(main.subprocess, "run", run)
    monkeypatch.setattr(main, "pair_link", lambda settings: "munchi://pair?x")
    monkeypatch.setattr(Path, "exists", lambda self: True)
    monkeypatch.setattr(Path, "read_bytes", lambda self: b"the app")
    return SimpleNamespace(says=says, asked=asked)


def go(relay="wss://relay.example"):
    main.phone(Settings({"RELAY_URL": relay}, []))


@pytest.mark.parametrize("devices,hint", [
    ("List of devices attached", "USB debugging"), ("List of devices attached\nabc\tunauthorized", "Allow"), ("List of devices attached\na\tdevice\nb\tdevice", "More than one"),
])
def test_says_what_is_wrong_with_the_cable(cable, devices, hint):
    cable.says["devices"] = devices
    with pytest.raises(SystemExit, match=hint):
        go()
    assert not any(a.startswith("install") for a in cable.asked)


def test_installs_and_pairs(cable, capsys):
    go()
    kinds = [a.split()[0] for a in cable.asked]
    assert kinds.index("install") < kinds.index("reverse") and "am start" in cable.asked[-1]
    assert "pull out the cable" in capsys.readouterr().out


def test_does_not_install_the_same_app_again(cable):
    cable.says |= {"shell pm path": "package:/data/app/base.apk", "shell sha256sum": hashlib.sha256(b"the app").hexdigest() + "  /data/app/base.apk"}
    go()
    assert not any(a.startswith("install") for a in cable.asked)


def test_updates_an_older_app(cable):
    cable.says |= {"shell pm path": "package:/data/app/base.apk", "shell sha256sum": "0000  /data/app/base.apk"}
    go()
    assert any(a.startswith("install -r") for a in cable.asked)


@pytest.mark.parametrize("error,hint", [("INSTALL_FAILED_USER_RESTRICTED: Install canceled by user", "Install via USB"), ("INSTALL_FAILED_UPDATE_INCOMPATIBLE", "Uninstall")])
def test_explains_a_refused_app(cable, error, hint):
    cable.says["install"] = "!" + error
    with pytest.raises(SystemExit, match=hint):
        go()
