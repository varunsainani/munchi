import sys
import os
import stat

import pytest

from munchi import config


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    config.load()
    return tmp_path


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps the user's own folder private by itself")
def test_saving_a_key_keeps_everything_else_private_and_unchanged(home):
    config.save_value("RELAY_URL", "wss://example.workers.dev")
    config.save_value("GEMINI_API_KEY", "first")
    config.save_value("GEMINI_API_KEY", "se=cond#1")
    settings = config.load()
    assert settings.get("GEMINI_API_KEY") == "se=cond#1" and settings.get("RELAY_URL") == "wss://example.workers.dev"
    assert settings.get("GEMINI_MODELS").startswith("gemini-3.1-flash-lite")
    text = config.settings_path().read_text()
    assert text.count("GEMINI_API_KEY=") == 1 and text.startswith("# Munchi settings")
    assert stat.S_IMODE(os.stat(config.settings_path()).st_mode) == 0o600


def test_a_key_cannot_add_other_settings(home):
    with pytest.raises(ValueError):
        config.save_value("GEMINI_API_KEY", "x\nRELAY_URL=wss://bad")


def test_contacts_are_saved_once_per_name(home):
    config.save_contact(config.Contact("Zohaib Khan", "923001111111"))
    config.save_contact(config.Contact("zohaib khan", "923002222222"))
    assert [(c.name, c.whatsapp) for c in config.load().contacts] == [("zohaib khan", "923002222222")]
