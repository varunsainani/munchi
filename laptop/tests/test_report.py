"""The report a friend sends when something doesn't work must help, and must not give anything away."""

import pytest

from munchi import config, report
from munchi.actions import apps
from munchi.store import Store


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(apps, "app_names", lambda: ["Word", "Calculator"])
    store = Store(tmp_path / "munchi.db")
    store.remember("Open MS Word blank document", "open_app", {"name": "LibreOffice Writer"}, False, "I can't find LibreOffice Writer on this laptop.")
    store.remember("send Zohaib a message saying the door is open", "send_chat", {"to": "Zohaib", "message": "the door is open"}, True, "Sent to Zohaib on Slack")
    store.remember("nadia at gmail", "answer", {}, True, "I will write to nadia.k@example.com or call 0300 1234567")
    (tmp_path / "munchi.log").write_text(
        "10:00:01 ready: Munchi 0.1.9 on Windows-11\n10:00:02 heard: Open Word -> open_app\n10:00:03 NOT DONE in 0.1 s by open_app: I can't find Word on this laptop.\n"
        "10:00:04 heard: Tell Zohaib the door is open -> send_chat\n10:00:05 done in 2.0 s by send_chat: Sent to Zohaib on Slack\n10:00:06 heard: Email Sara that I am ill\n"
        "10:00:07 code MUNCHI-7K2P-M9QX and key AIzaSyA1234567890abcdef at wss://munchi.example.workers.dev\n", encoding="utf-8")
    return report.text()


def test_says_what_went_wrong(saved):
    assert "Apps it can open (2): Calculator; Word" in saved
    assert "NO  Open MS Word blank document -> open_app -> I can't find LibreOffice Writer on this laptop." in saved
    assert "heard: Open Word -> open_app" in saved and "NOT DONE in 0.1 s by open_app: I can't find Word on this laptop." in saved


def test_gives_nothing_away(saved):
    for private in ("Zohaib", "door is open", "Sara", "ill\n", "nadia.k@example.com", "1234567", "MUNCHI-7K2P", "AIzaSy", "workers.dev"):
        assert private not in saved, private
    assert "(about a message) -> send_chat -> sent" in saved


def test_works_without_any_log(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(apps, "app_names", lambda: (_ for _ in ()).throw(TimeoutError()))
    assert "the list could not be read: TimeoutError" in report.text() and "there is none" in report.text()
