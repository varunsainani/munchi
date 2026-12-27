"""The user's own Chrome profiles, so one can be opened by name.

Munchi only opens pages in them. It never reads or controls them.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .words import likeness

CHROME = Path.home() / ".config/google-chrome"


@dataclass(frozen=True)
class Profile:
    folder: str
    name: str
    person: str
    label: str


def profiles(chrome: Path | None = None) -> list[Profile]:
    try:
        known = json.loads(((chrome or CHROME) / "Local State").read_text())["profile"]["info_cache"]
    except (OSError, ValueError, KeyError):
        return []
    rows = [(folder, str(p.get("name", folder)), str(p.get("gaia_given_name") or p.get("gaia_name") or "")) for folder, p in known.items()]
    shared = Counter(name for _, name, _ in rows)
    return [Profile(f, n, who, f"{n} ({who or f})" if shared[n] > 1 else n) for f, n, who in rows]


def matching(said: str, known: list[Profile]) -> list[Profile]:
    """The best match, or several when the words fit more than one."""
    said = re.sub(r"\b(?:my|the|google|chrome|profile|account|dot pk|dot com|dot)\b", " ", said.lower())
    said = re.sub(r"\s+", " ", said).strip()
    if not said:
        return []
    scored = []
    for profile in known:
        short = re.sub(r"\.(?:com|pk|org|net|edu)\b", "", profile.name)
        both = f"{short} {profile.person}"
        scored.append((max(likeness(said, short), likeness(said, profile.name), likeness(said, profile.person) - 1, likeness(said, both)), profile))
    best = max((score for score, _ in scored), default=0)
    return [profile for score, profile in scored if score >= 78 and score >= best - 3]
