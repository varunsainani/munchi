"""The user's own Chrome profiles, so one can be opened by name.

Munchi only opens pages in them. It never reads or controls them.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from rapidfuzz import fuzz

from .host import CHROME_DATA
from .words import likeness, skeleton

CHROME = CHROME_DATA


@dataclass(frozen=True)
class Profile:
    folder: str
    name: str
    person: str
    label: str
    full: str = ""  # the person's whole name


def profiles(chrome: Path | None = None) -> list[Profile]:
    try:
        known = json.loads(((chrome or CHROME) / "Local State").read_text())["profile"]["info_cache"]
    except (OSError, ValueError, KeyError):
        return []
    rows = [(folder, str(p.get("name", folder)), str(p.get("gaia_given_name") or p.get("gaia_name") or "")) for folder, p in known.items()]
    shared = Counter(name for _, name, _ in rows)
    return [Profile(f, n, who, f"{n} ({who or f})" if shared[n] > 1 else n, str(known[f].get("gaia_name") or "")) for f, n, who in rows]


def _clean(said: str) -> str:
    said = re.sub(r"\b(?:my|the|google|chrome|profile|account|window|browser|dot pk|dot com|dot)\b", " ", said.lower())
    return re.sub(r"\s+", " ", said).strip()


def closest(said: str, known: list[Profile], most: int = 4) -> list[Profile]:
    """For a name that fits nothing: the profiles it might have been, most likely first."""
    said = _clean(said)
    return sorted(known, key=lambda p: -max(fuzz.partial_ratio(said, p.name.lower()), fuzz.partial_ratio(said, p.person.lower())))[:most]


def matching(said: str, known: list[Profile]) -> list[Profile]:
    """The best match, or several when the words fit more than one."""
    said = _clean(said)
    if not said:
        return []
    sound = skeleton(said.replace(" ", ""))
    inside = [p for p in known if any(len(skeleton(part)) > 2 and skeleton(part) in sound for part in p.name.lower().split())]
    short = {p.folder: re.sub(r"\.(?:com|pk|org|net|edu)\b", "", p.name) for p in known}
    # The profile's own name counts first. The person behind it only helps when no name fits.
    by_name = [(max(likeness(said, short[p.folder]), likeness(said, p.name)), p) for p in known]
    by_both = [(max(likeness(said, p.person) - 1, likeness(said, p.full) - 1, likeness(said, f"{short[p.folder]} {p.person}")), p) for p in known]
    scored = by_name if max((score for score, _ in by_name), default=0) >= 78 else by_both
    best = max((score for score, _ in scored), default=0)
    found = [profile for score, profile in scored if score >= 78 and score >= best - 3]
    return found or inside  # "my Varun" is sometimes heard as one word, like "Navaran"


def seen_in(buttons: list[str], known: list[Profile]) -> list[Profile]:
    """Whose window it is, told from the profile button in Chrome's toolbar. Several if they share a name."""
    names = {b.strip().lower() for b in buttons}
    return [p for p in known if {p.name.lower(), p.person.lower(), p.label.lower()} & names - {""}]


def may_work_in(allowed: str, label: str) -> bool:
    """Whether Munchi may press things in this profile. The user lists the allowed ones, separated by |."""
    return any(label.lower() == one.strip().lower() for one in allowed.split("|") if one.strip())
