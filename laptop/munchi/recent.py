"""What Munchi did a moment ago, so "pause it", "close that" or "tell him" need no explanation."""

from __future__ import annotations

import re
import time
from collections import deque
from dataclasses import dataclass, field

from .words import likeness, plain_title

KEEP_SECONDS = 45 * 60
PAGES = ("site", "video")

IT = r"(?:it|that|this one|that one|this thing|that thing|the same(?: one| thing)?)"
CHROME_THING = r"(?:last |other |new )?(?:google )?chrome(?: (?:tab|window|page|profile|browser))?|(?:last |other |new )?(?:tab|browser|profile|chrome tape|tape)"
HIM = r"(?:him|her|them|that person|the same person)"

# Words people use for a thing instead of its name.
KIND_WORDS = {
    "video": ("video", "song", "music", "track", "movie", "clip", "youtube video"),
    "site": ("website", "site", "page", "web page", "tab"),
    "app": ("app", "application", "program"),
    "document": ("document", "letter", "application letter", "note", "file", "leave application"),
    "file": ("file", "document", "pdf"),
    "code": ("code", "program", "script", "code file", "python file", "vs code"),
}


@dataclass
class Thing:
    kind: str                # video, site, app, document, file, person, message, search
    name: str
    at: float = field(default_factory=time.time)
    window: int = 0
    details: dict = field(default_factory=dict)

    def said_as(self) -> str:
        where = f" in the user's {self.details['profile']} Chrome profile" if self.details.get("profile") else ""
        return f"{self.kind} “{self.name[:70]}”{where}"


class Recent:
    def __init__(self):
        self.things: deque[Thing] = deque(maxlen=40)
        self.beside = False  # the next page was opened next to another one
        self.place = ""  # the side of the screen that the next page takes over
        self.talk: deque[tuple[float, str, str, bool]] = deque(maxlen=14)

    def add(self, kind: str, name: str, window: int = 0, **details) -> Thing:
        """Newest first. Doing the same thing again moves it to the front."""
        thing = Thing(kind, name, window=window, details={k: v for k, v in details.items() if v})
        if self.place and kind in ("site", "video"):
            thing.details["place"], self.place = self.place, ""
        def same(t: Thing) -> bool:
            if kind in PAGES and window:  # one window can hold several pages
                return t.kind in PAGES and t.window == window and t.details.get("url", "") == details.get("url", "")
            return t.kind == kind and (t.window == window if window else t.name.lower() == name.lower())

        for old in [t for t in self.things if same(t)]:
            self.things.remove(old)
        self.things.appendleft(thing)
        return thing

    def drop(self, thing: Thing) -> None:
        """It is closed, or another page took its place."""
        if thing in self.things:
            self.things.remove(thing)

    def pages_in(self, window: int) -> list[Thing]:
        return [t for t in self.things if t.window == window and t.kind in PAGES]

    def touch(self, thing: Thing) -> None:
        """It is what the user is dealing with now."""
        self.things.remove(thing)
        thing.at = time.time()
        self.things.appendleft(thing)

    def said(self, words: str, result: str, ok: bool) -> None:
        self.talk.append((time.time(), words, result, ok))

    def last(self, *kinds: str, windows: set[int] | None = None) -> Thing | None:
        """The newest thing of these kinds. With `windows`, only one that is still open."""
        for thing in self.things:
            if time.time() - thing.at > KEEP_SECONDS or (kinds and thing.kind not in kinds):
                continue
            if windows is None or thing.window in windows:
                return thing
        return None

    def window_for(self, said: str, windows: set[int]) -> Thing | None:
        """The open window the user means by "it", "the music" or "the piano one"."""
        said = re.sub(r"^(?:the|my|that|this)\s+", "", said.lower().strip())
        if not said or re.fullmatch(IT, said) or said in ("one", "last one", "window you opened", "thing you opened"):
            return self.last(windows=windows)
        if re.fullmatch(CHROME_THING, said):
            return self.last("site", "video", windows=windows)
        for kind, names in KIND_WORDS.items():
            if said in names and (found := self.last(kind, windows=windows)):
                return found
        said = re.sub(r"\s+(?:one|window|video|song|page|tab|tabs|website|site|chrome tab|profile)$", "", said)
        named = [(self._fit(said, t), t) for t in self.things if t.window in windows]
        best = max(named, key=lambda row: row[0], default=(0, None))
        return best[1] if best[0] >= 84 else None

    def named(self, said: str) -> Thing | None:
        """Something from the last minutes by its name, open or closed."""
        said = re.sub(r"^(?:the|my|that|this)\s+|\s+(?:one|window|page|tab|website|site|app)$", "", said.lower().strip())
        best = max(((self._fit(said, t), t) for t in self.things), key=lambda row: row[0], default=(0, None))
        return best[1] if said and best[0] >= 84 else None

    @staticmethod
    def _fit(said: str, thing: Thing) -> float:
        names = [thing.name, thing.details.get("query", ""), thing.details.get("site", ""), plain_title(thing.details.get("title", ""))]
        said = re.sub(r"\s+-\s+google chrome$", "", said)
        whole = max(likeness(said, name) for name in names if name)
        words = set(re.findall(r"\w+", " ".join(names).lower()))
        asked = re.findall(r"\w+", said)
        return max(whole, 90 if asked and all(word in words for word in asked) else 0)

    def for_brain(self, words: str) -> str:
        """A few lines about the last minutes. Message texts are left out unless the user refers to them."""
        now = time.time()
        points_back = bool(re.search(r"\b(?:it|that|this|same|again|him|her|them|there|other|another|instead|also|too|last|previous|back|earlier)\b", words, re.I))
        lines = []
        for at, said, result, ok in self.talk:
            if now - at < 30 * 60:
                private = re.match(r"(?:.*\b)?(?:message|msg|text|mail|email|tell)\b", said, re.I) and not points_back
                lines.append(f"- user: {'(a message)' if private else said[:160]} -> {'done' if ok else 'failed'}: {result[:90]}")
        things = [t.said_as() for t in list(self.things)[:6] if now - t.at < KEEP_SECONDS]
        text = ("\n\nThe last commands, oldest first:\n" + "\n".join(lines)) if lines else ""
        return text + ("\nThings the user may call “it”, newest first: " + "; ".join(things) if things else "")
