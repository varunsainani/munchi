"""New versions for the packed Windows program: look, fetch, check, install.

The website says which version is the newest. What it says is signed with a key that is not on the website or in
this repo, and the installer has to match it to the last byte. So nobody can slip in another program, not even
somebody who gets into the website. Nothing is installed before the user presses the button.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import config
from .report import version

log = logging.getLogger("munchi.update")

SITE = "https://munchi-app.pages.dev"
SIGNED_BY = "ESBoRE9/PZa9UmAqnDm+N3ns+b9nGdrzZ/7tmJXipg8="
BIGGEST = 400_000_000
EVERY = 6 * 3600


class NoUpdate(Exception):
    """It could not be fetched or is not the real one. The text is shown to the user."""


@dataclass(frozen=True)
class Newer:
    version: str
    size: int
    sha256: str


def possible() -> bool:
    """Only the installed Windows program can replace itself."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False)) and number(version()) > (0, 1, 0)


def number(words: str) -> tuple[int, ...]:
    return tuple(int(part) for part in words.split(".")) if re.fullmatch(r"\d{1,6}(?:\.\d{1,6}){1,3}", words) else ()


def signed_words(name: str, size: int, sha256: str) -> bytes:
    """What the signature stands for. site/build.py signs the same words."""
    return f"munchi-setup {name} {size} {sha256}".encode()


def read(facts: object, here: str) -> Newer | None:
    """The newer version the website speaks of. None if this one is the newest, NoUpdate if the words are not from us."""
    try:
        newer = Newer(str(facts["version"]), int(facts["size"]), str(facts["sha256"]))
        Ed25519PublicKey.from_public_bytes(base64.b64decode(SIGNED_BY)).verify(base64.b64decode(facts["signature"], validate=True), signed_words(newer.version, newer.size, newer.sha256))
    except (KeyError, TypeError, ValueError, InvalidSignature):
        raise NoUpdate("The website's answer isn't signed by Munchi, so I left everything as it is.") from None
    if not number(newer.version) or not 0 < newer.size < BIGGEST or number(newer.version) <= number(here):
        return None
    return newer


def look(site: str = SITE) -> Newer | None:
    try:
        reply = httpx.get(f"{site}/version.json", timeout=15)
        reply.raise_for_status()
        facts = reply.json()
    except (httpx.HTTPError, ValueError):
        raise NoUpdate("I couldn't reach the website. Try again in a moment.") from None
    return read(facts, version())


def folder() -> Path:
    place = config.DATA_DIR / "update"
    place.mkdir(parents=True, exist_ok=True)
    return place


def tidy() -> None:
    """An installer that has done its work is only in the way."""
    for old in folder().glob("Munchi-Setup*"):
        try:
            old.unlink(missing_ok=True)
        except OSError:
            pass  # it is still finishing, so next time


def fetch(newer: Newer, told=lambda part: None, site: str = SITE) -> Path:
    """The installer, but only if it is exactly the signed one."""
    tidy()
    target, seen, length = folder() / f"Munchi-Setup-{newer.version}.part", hashlib.sha256(), 0
    try:
        with httpx.stream("GET", f"{site}/download/Munchi-Setup.exe", timeout=30) as reply, target.open("wb") as file:
            reply.raise_for_status()
            for piece in reply.iter_bytes(1 << 18):
                length += len(piece)
                if length > newer.size:
                    break
                seen.update(piece)
                file.write(piece)
                told(length / newer.size)
    except (httpx.HTTPError, OSError) as error:
        target.unlink(missing_ok=True)
        log.warning("the update could not be fetched: %s", type(error).__name__)
        raise NoUpdate("The update could not be fetched. Try again in a moment.") from None
    if length != newer.size or seen.hexdigest() != newer.sha256:
        target.unlink(missing_ok=True)
        raise NoUpdate("The file that arrived isn't the real one, so I threw it away. Try again later.")
    return target.rename(target.with_suffix(".exe"))


def install(setup: Path) -> None:
    """Starts the installer, which shows how far it is and brings Munchi back. Munchi itself has to end now."""
    log.info("installing %s", setup.name)
    env = {name: value for name, value in os.environ.items() if name != "MUNCHI_GUARDED" and not name.startswith("_PYI")}
    subprocess.Popen([str(setup), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE=1"], env=env, close_fds=True, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
