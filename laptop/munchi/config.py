"""Where Munchi keeps its settings, keys and data. Nothing here lives in the repo."""

from __future__ import annotations

import json
import os
import re
import secrets
import sys
from dataclasses import dataclass, field
from pathlib import Path


def host_paths() -> tuple[Path, Path]:
    """The folders for settings and for everything bigger."""
    if sys.platform == "win32":
        return Path(os.environ["APPDATA"]) / "Munchi", Path(os.environ["LOCALAPPDATA"]) / "Munchi"
    return Path.home() / ".config/munchi", Path.home() / ".local/share/munchi"


CONFIG_DIR = Path(os.environ.get("MUNCHI_CONFIG", host_paths()[0]))
DATA_DIR = Path(os.environ.get("MUNCHI_DATA", host_paths()[1]))
MODELS_DIR = Path(os.environ.get("MUNCHI_MODELS", host_paths()[1] / "models"))

LOCAL_PORT = int(os.environ.get("MUNCHI_PORT", "8737"))

SETTINGS_TEMPLATE = """\
# Munchi settings. Keep this file private. It is never uploaded.

# Brain: free key from https://aistudio.google.com/apikey
GEMINI_API_KEY=
# Instead of a key: a code from the person who runs the server
INVITE_CODE=
# Tried in this order. The next one starts when one is busy or slow
GEMINI_MODELS=gemini-3.1-flash-lite,gemini-3.5-flash-lite,gemini-2.5-flash-lite
# A sharper ear: the recording of each command goes to Groq or Google. "no" keeps all sound on the laptop
HEAR_ONLINE=yes
# Munchi reads every message to you and sends it after your spoken yes. "no" only leaves SEND_DELAY seconds to say stop
CONFIRM_SENDING=yes
SEND_DELAY=4
# Seconds of silence after a complete sentence before Munchi acts. More gives you time to go on, less is quicker
LISTEN_PATIENCE=1.5
# "what do you see?" sends a picture of the screen to Google. "no" keeps it to the words of the window in front
SEE_SCREEN=yes
# "yes" also sends the recording of hard commands, which helps with names
SEND_VOICE_TO_BRAIN=no
# Backup brain: free key from https://console.groq.com/keys
GROQ_API_KEY=
GROQ_MODEL=openai/gpt-oss-120b

# Relay address after deploying it, for example wss://munchi.yourname.workers.dev
RELAY_URL=

# Always open websites in this Chrome profile of yours. Empty means Munchi's own Chrome
CHROME_PROFILE=

# Your Chrome profiles in which Munchi may press things and read pages, separated by |
HANDS_PROFILES=

# WhatsApp test number from Meta
WHATSAPP_TOKEN=
WHATSAPP_PHONE_ID=

# Email: a Gmail address and a 16 letter app password
GMAIL_ADDRESS=
GMAIL_APP_PASSWORD=

# The name used in messages, for example "Varun: hi"
OWNER_NAME=
"""


def _private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def _write_private(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)


def parse_env(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        match = re.match(r"\s*([A-Z_]+)\s*=\s*(.*?)\s*$", line)
        if match:
            values[match[1]] = match[2].strip("\"'")
    return values


@dataclass
class Contact:
    name: str
    whatsapp: str = ""
    email: str = ""
    also: list[str] = field(default_factory=list)


@dataclass
class Settings:
    values: dict[str, str]
    contacts: list[Contact]

    def get(self, key: str, default: str = "") -> str:
        return os.environ.get(key) or self.values.get(key) or default

    def has(self, *keys: str) -> bool:
        return all(self.get(key) for key in keys)


def settings_path() -> Path:
    return CONFIG_DIR / "munchi.env"


def contacts_path() -> Path:
    return CONFIG_DIR / "contacts.json"


def _relay_inside() -> str:
    """The downloadable Munchi brings the address of its relay along."""
    inside = Path(__file__).with_name("relay.txt")
    return inside.read_text().strip() if inside.exists() else ""


def load() -> Settings:
    _private_dir(CONFIG_DIR)
    _private_dir(DATA_DIR)
    if not settings_path().exists():
        _write_private(settings_path(), SETTINGS_TEMPLATE.encode())
    if not contacts_path().exists():
        _write_private(contacts_path(), b"[]\n")
    values = parse_env(settings_path().read_text(encoding="utf-8"))
    values["RELAY_URL"] = values.get("RELAY_URL") or _relay_inside()
    contacts = [
        Contact(
            name=str(row["name"]),
            whatsapp=re.sub(r"\D", "", str(row.get("whatsapp", ""))),
            email=str(row.get("email", "")).strip(),
            also=[str(a) for a in row.get("also", [])],
        )
        for row in json.loads(contacts_path().read_text(encoding="utf-8") or "[]")
        if row.get("name")
    ]
    return Settings(values, contacts)


def save_value(key: str, value: str) -> None:
    """Changes one line of the private settings file and leaves the rest alone."""
    if "\n" in value or "\r" in value:
        raise ValueError("A setting must be a single line.")
    lines, line = settings_path().read_text(encoding="utf-8").splitlines(), f"{key}={value}"
    spots = [i for i, old in enumerate(lines) if re.match(rf"\s*{key}\s*=", old)]
    if spots:
        lines[spots[0]] = line
    else:
        lines.append(line)
    _write_private(settings_path(), ("\n".join(lines) + "\n").encode())


def save_contact(contact: Contact) -> None:
    rows = json.loads(contacts_path().read_text(encoding="utf-8") or "[]")
    rows = [r for r in rows if r.get("name", "").lower() != contact.name.lower()]
    rows.append(
        {"name": contact.name, "whatsapp": contact.whatsapp, "email": contact.email, "also": contact.also}
    )
    _write_private(contacts_path(), (json.dumps(rows, indent=2, ensure_ascii=False) + "\n").encode())


def pairing_key(renew: bool = False) -> bytes:
    """The secret shared with the phone. A new one unpairs every old phone."""
    path = _private_dir(CONFIG_DIR) / "pair.key"
    if renew or not path.exists():
        _write_private(path, secrets.token_bytes(32))
    key = path.read_bytes()
    if len(key) != 32:
        raise ValueError(f"{path} is damaged. Delete it and pair the phone again.")
    return key
