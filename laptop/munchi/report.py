"""A report for when something doesn't work: what was asked, what Munchi did, and which apps it found.

It is one readable text file on the desktop. Nothing is sent anywhere. Messages, addresses, numbers and keys are left out.
"""

from __future__ import annotations

import logging
import platform
import re
import sys
from datetime import datetime
from pathlib import Path

from . import __version__, config
from .store import Store

MESSAGES = ("send_whatsapp", "send_email", "send_chat")
ABOUT_MESSAGES = re.compile(r"\b(?:message|msg|e-?mail|mail|gmail|slack|telegram|whats ?app|tell (?!me\b)|say to|reply|send)\b", re.I)
SECRETS = [
    (re.compile(r"MUNCHI(?:-[0-9A-Z]{4}){2}", re.I), "(code)"), (re.compile(r"\b(?:AIza|AQ\.|gsk_|xox)[\w.-]{8,}"), "(key)"), (re.compile(r"[\w.+-]+ ?@ ?[\w-]+(?:\.[\w-]+)+"), "(address)"),
    (re.compile(r"(?<![\d.])\+?\d(?:[ -]?\d){8,}"), "(number)"), (re.compile(r"wss?://\S+|/r/[0-9a-f]{32}"), "(server)"),
]


def version() -> str:
    """The installer writes its number into the packed program."""
    built = Path(__file__).with_name("build.txt")
    return built.read_text().strip() if built.exists() else __version__


def clean(words: str) -> str:
    for pattern, instead in SECRETS:
        words = pattern.sub(instead, words)
    return words.replace(str(Path.home()), "~")


def clean_line(line: str) -> str:
    """A line of the log. What somebody wrote to somebody else is nobody's business."""
    found = re.match(r"(?P<at>\S+ )(?P<what>heard|done|NOT DONE)(?P<how>[^:]*): (?P<words>.*?)(?P<then> -> [\w, ]+)?$", line)
    if found and (ABOUT_MESSAGES.search(found["words"]) or any(name in (found["then"] or found["how"]) for name in MESSAGES)):
        return f"{found['at']}{found['what']}{found['how']}: (about a message){found['then'] or ''}"
    return clean(line)


def text() -> str:
    from .actions.apps import app_names

    log = config.DATA_DIR / "munchi.log"
    lines = [f"Munchi {version()} on {platform.platform()}, {datetime.now():%d %B %Y, %H:%M}", ""]
    try:
        names = sorted(app_names(), key=str.lower)
    except Exception as error:  # noqa: BLE001  that is worth knowing too
        names = [f"the list could not be read: {type(error).__name__}"]
    lines += [f"Apps it can open ({len(names)}): " + "; ".join(names), "", "The last tasks, newest first:"]
    try:
        for row in Store(config.DATA_DIR / "munchi.db").latest(40):
            private = row["action"] in MESSAGES
            asked = "(about a message)" if private or ABOUT_MESSAGES.search(row["heard"]) else clean(row["heard"])
            ended = clean(row["result"]) if not private else "sent" if row["ok"] else "not sent"
            lines.append(f"  {datetime.fromtimestamp(row['at']):%d %b %H:%M:%S}  {'ok ' if row['ok'] else 'NO '} {asked} -> {row['action']} -> {ended}")
    except Exception as error:  # noqa: BLE001
        lines.append(f"  could not be read: {type(error).__name__}")
    lines += ["", "The log:"]
    if log.exists():
        lines += [f"  {clean_line(line)}" for line in log.read_text("utf-8", "replace").splitlines()[-300:]]
    else:
        lines.append("  there is none, because Munchi was started from a terminal")
    return "\n".join(lines) + "\n"


def save() -> Path:
    """Writes it to the desktop, or to the home folder if there is no desktop."""
    desktop = Path.home() / "Desktop"
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders") as key:
                desktop = Path(winreg.QueryValueEx(key, "Desktop")[0])  # OneDrive likes to move it
        except OSError:
            pass
    place = (desktop if desktop.is_dir() else Path.home()) / "Munchi report.txt"
    place.write_text(text(), encoding="utf-8")
    logging.getLogger("munchi").info("a report was saved")
    return place
