"""Invite codes for friends, made on the computer of the one who runs the server.

    munchi invite "Zohaib"          make a code
    munchi invite list              who has one
    munchi invite remove "Zohaib"   it stops working within a few minutes

Only a fingerprint of each code is kept, here and on the server. A lost code can't be looked up, only replaced.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import subprocess
import sys
import time
from pathlib import Path

from . import config, google

LETTERS = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # without 0 and O, 1 and I and L, which look alike


def _file() -> Path:
    return config.CONFIG_DIR / "invites.json"


def known() -> dict[str, str]:
    return json.loads(_file().read_text(encoding="utf-8")) if _file().exists() else {}


def fingerprint(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def new_code() -> str:
    letters = "".join(secrets.choice(LETTERS) for _ in range(8))
    return f"MUNCHI-{letters[:4]}-{letters[4:]}"


def to_server(invites: dict[str, str]) -> None:
    relay = Path(__file__).resolve().parents[2] / "relay"
    if not (relay / "wrangler.toml").exists():
        sys.exit("Codes can only be made from the project folder that holds the server.")
    done = subprocess.run(["npx", "wrangler", "secret", "put", "INVITES"], cwd=relay, input=json.dumps(invites), capture_output=True, text=True, timeout=120)
    if done.returncode:
        sys.exit("The server didn't take the change. Is wrangler signed in?\n" + (done.stderr or done.stdout)[-400:])


def spread(code: str, works: bool, seconds: float = 90) -> bool:
    """Cloudflare's computers learn of a change one after the other. Waits until eight answers in a row agree."""
    settings, until, agreed = config.load(), time.monotonic() + seconds, 0
    if not settings.has("RELAY_URL"):
        return False
    while time.monotonic() < until and agreed < 8:
        problem, _ = google.code_problem(settings, code)
        agreed = agreed + 1 if bool(problem) is not works else 0
        time.sleep(0.4 if agreed else 2)
    return agreed >= 8


def save(invites: dict[str, str]) -> None:
    """The server first: a code that isn't there must not look as if it worked."""
    to_server(invites)
    config._write_private(_file(), json.dumps(invites, indent=2, ensure_ascii=False).encode())


def invite(words: list[str]) -> None:
    now, what = known(), (words or [""])[0].lower()
    if what == "list":
        print("\n".join(f"  {name}" for name in now.values()) or "Nobody has a code yet.")
    elif what == "remove":
        name = " ".join(words[1:]).strip()
        left = {mark: who for mark, who in now.items() if who.lower() != name.lower()}
        if left == now:
            sys.exit(f"Nobody called {name or '...'} has a code. See: munchi invite list")
        save(left)
        print(f"{name}'s code stops working within a few minutes. A conversation that is open right now can last up to ten.")
    elif words:
        name = " ".join(words).strip()
        if name.lower() in (who.lower() for who in now.values()):
            sys.exit(f"{name} already has a code. Take it back first: munchi invite remove \"{name}\"")
        code = new_code()
        print("Making the code. This takes up to a minute.", flush=True)
        save({**now, fingerprint(code): name})
        done = spread(code, works=True)
        print(f"\n  {code}\n\nThis is {name}'s code. Send it only to them. It is shown just this once." + ("" if done else "\nIt may need a few more minutes before it works."))
    else:
        sys.exit(__doc__)
