"""What is on the screen, by name.

Apps describe their buttons, links and fields to assistive tools. Munchi uses the
same description, so it presses "Compose" because it is called that, not because of
where it is. No pictures are taken. The looking itself happens in eyes.py.
"""

from __future__ import annotations

import json
import logging
import queue
import re
import subprocess
import sys
import threading
from dataclasses import dataclass

from .words import likeness

log = logging.getLogger("munchi.screen")
PATIENCE = 9


@dataclass
class Item:
    kind: str
    name: str
    box: tuple[int, int, int, int]
    ref: object = None
    value: str = ""

    @property
    def middle(self) -> tuple[int, int]:
        return self.box[0] + self.box[2] // 2, self.box[1] + self.box[3] // 2


class Eyes:
    """Talks to the helper, and starts a new one if it stops answering."""

    def __init__(self):
        self._helper: subprocess.Popen | None = None
        self._answers: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()

    def ask(self, **request) -> dict:
        with self._lock:
            if self._helper is None or self._helper.poll() is not None:
                self._start()
            try:
                self._helper.stdin.write(json.dumps(request) + "\n")
                self._helper.stdin.flush()
                return json.loads(self._answers.get(timeout=PATIENCE))
            except (OSError, ValueError, queue.Empty):
                pass
            log.warning("the screen helper stopped answering, starting it again")
            self.close()
            return {"error": "no answer"}

    def _start(self) -> None:
        # A packed Munchi has no "python" beside it, so it starts itself with another job.
        command = [sys.executable, "--eyes"] if getattr(sys, "frozen", False) else [sys.executable, "-m", "munchi.eyes"]
        quietly = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        self._helper = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", **quietly)
        self._answers = queue.Queue()
        threading.Thread(target=self._listen, args=(self._helper.stdout, self._answers), daemon=True, name="munchi-eyes").start()

    @staticmethod
    def _listen(source, answers: queue.Queue) -> None:
        for line in source:
            answers.put(line)
        answers.put("")  # it has ended

    def close(self) -> None:
        if self._helper:
            self._helper.kill()
            self._helper.wait()
            self._helper = None


EYES = Eyes()


def look(pid: int, title: str, screen: tuple[int, int], whole: bool = False) -> tuple[list[Item], str]:
    """Everything in a window that can be pressed or filled in, and its readable text."""
    for _ in range(2):  # a second try gets a fresh helper
        answer = EYES.ask(do="look", pid=pid, title=title, screen=list(screen), whole=whole)
        if "items" in answer:
            return [Item(kind, name, tuple(box), (answer["turn"], n), value) for n, (kind, name, box, value) in enumerate(answer["items"])], answer["text"]
    return [], ""


def tabs(pid: int, title: str) -> tuple[int, str]:
    """How many tabs a Chrome window has, and the address it shows. (0, "") if it can't be told for sure."""
    answer = EYES.ask(do="tabs", pid=pid, title=title)
    return answer.get("tabs", 0), answer.get("address", "")


def tab_names(pid: int, title: str) -> tuple[list[str], int]:
    """The tabs of a Chrome window from left to right, and which one is showing. ([], -1) if it can't be told."""
    answer = EYES.ask(do="tab_names", pid=pid, title=title)
    return answer.get("names", []), answer.get("showing", -1)


def tab_do(pid: int, title: str, index: int, what: str) -> bool:
    """`what` is "show" or "close"."""
    return bool(EYES.ask(do="tab_do", pid=pid, title=title, index=index, what=what).get("ok"))


def buttons(pid: int, title: str) -> list[str]:
    """The names on a Chrome window's toolbar. One of them is the profile."""
    return EYES.ask(do="tabs", pid=pid, title=title).get("buttons", [])


def picture() -> bytes:
    """The whole screen as a small picture. Empty if it can't be taken."""
    from . import host

    return host.picture()


def press(item: Item) -> bool:
    """Presses without the mouse, where the app allows it."""
    turn, number = item.ref
    return bool(EYES.ask(do="press", turn=turn, number=number).get("ok"))


def focus(item: Item) -> bool:
    turn, number = item.ref
    return bool(EYES.ask(do="focus", turn=turn, number=number).get("ok"))


def about(question: str, text: str, room: int = 9000) -> str:
    """The start of a long page and the parts that fit the question, so nothing important is cut off."""
    if len(text) <= room:
        return text
    lines = text.split("\n")
    asked = {w[:5] for w in re.findall(r"[a-z]{4,}", question.lower())} - {"what", "does", "this", "page", "about", "there", "tell", "say", "from", "accor", "with"}
    start, used = [], 0
    while lines and used < 2200:
        start.append(lines.pop(0))
        used += len(start[-1])
    scored = sorted(range(len(lines)), key=lambda i: -sum(w in " ".join(lines[max(i - 2, 0): i + 1]).lower() for w in asked))
    chosen = set()
    for i in scored:
        if used + len(lines[i]) > room:
            break
        chosen.add(i)
        used += len(lines[i])
    return "\n".join([*start, "...", *(lines[i] for i in sorted(chosen))])


def fingerprint(items: list[Item], text: str) -> int:
    return hash((tuple((i.kind, i.name, i.value) for i in items), text[:4000]))


KIND_WORDS = r"(?:button|link|tab|menu|item|option|checkbox|check box|switch|field|box|icon|result|video)"


def matching(said: str, items: list[Item], fields: bool = False) -> list[Item]:
    """The items the user most likely means, best first. Equal names stay in reading order."""
    said = re.sub(r"^(?:the|on|on the|my)\s+", "", said.lower().strip(" .\"'“”"))
    kind = (re.search(rf"\b{KIND_WORDS}$", said) or [""])[0]
    plain = re.sub(rf"\s*\b{KIND_WORDS}$", "", said).strip() or said
    scored = []
    for order, item in enumerate(items):
        if fields is not (item.kind in ("field", "password")):
            continue
        name = item.name.lower()
        score = max(likeness(plain, name), 93 if name.startswith(plain + " ") else 0, 88 if re.search(rf"\b{re.escape(plain)}\b", name) and len(plain) > 2 else 0)
        score += 2 if kind and kind in item.kind else 0
        score += {"button": 1.5, "tab": 1, "menu": 1, "link": 0.8, "heading": -2}.get(item.kind, 0)
        if score >= 82:
            scored.append((round(score, 1), -len(name) if score < 100 else 0, -order, item))
    scored.sort(key=lambda row: row[:3], reverse=True)
    return [row[3] for row in scored if row[0] >= scored[0][0] - 3]
