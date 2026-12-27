"""Reading and pressing what is on the screen, by name.

Apps describe their buttons, links and fields to assistive tools. Munchi uses the
same description, so it presses "Compose" because it is called that, not because of
where it is. No pictures are taken.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib  # noqa: E402

from .words import likeness  # noqa: E402

MOST_NODES, MOST_SECONDS = 6000, 3.0
PRESSABLE = {
    "push button": "button", "button": "button", "toggle button": "button", "link": "link", "menu item": "menu", "check menu item": "menu",
    "radio menu item": "menu", "menu": "menu", "check box": "checkbox", "switch": "switch", "radio button": "option", "page tab": "tab", "combo box": "list",
    "list item": "item", "table row": "item", "table cell": "item", "tree item": "item", "icon": "item", "heading": "heading",
}
FIELDS = {"entry": "field", "text": "field", "password text": "password", "spin button": "field", "search box": "field", "autocomplete": "field", "editbar": "field"}
QUIET_ROLES = {"scroll bar", "separator", "tool tip", "status bar", "image"}
_LOCK = threading.RLock()
_ready = False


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


def _start() -> None:
    global _ready
    if not _ready:
        Atspi.init()
        Atspi.set_timeout(900, 3000)
        _ready = True


def _frame(pid: int, title: str):
    """The window with this title that belongs to this program."""
    desk, best = Atspi.get_desktop(0), None
    for i in range(desk.get_child_count()):
        try:
            app = desk.get_child_at_index(i)
            if not app or app.get_process_id() != pid:
                continue
            app.clear_cache()
            for k in range(app.get_child_count()):
                frame = app.get_child_at_index(k)
                if frame is None:
                    continue
                name = frame.get_name() or ""
                if name == title or (name and (title.startswith(name) or name.startswith(title))):
                    return frame
                if frame.get_state_set().contains(Atspi.StateType.ACTIVE):
                    best = frame
                best = best or frame
        except GLib.Error:
            continue
    return best


def _pages(frame) -> list:
    """The web page that is showing in a browser window, and any question on top of it."""
    queue, found, count = [(frame, 0)], [], 0
    while queue and count < 400:
        node, depth = queue.pop(0)
        count += 1
        try:
            role = node.get_role_name()
            if role in ("document web", "document frame"):
                if node.get_state_set().contains(Atspi.StateType.SHOWING):
                    found.append(node)
                continue
            if depth < 14:
                queue += [(c, depth + 1) for c in (node.get_child_at_index(i) for i in range(min(node.get_child_count(), 60))) if c]
        except GLib.Error:
            continue
    return found


def _label(node, name: str) -> str:
    name = re.sub(r"\s+", " ", name or "").strip()
    if name:
        return name
    try:
        about = re.sub(r"\s+", " ", node.get_description() or "").strip()
        if about:
            return about
        hint = (node.get_attributes() or {}).get("placeholder-text", "")
        if hint:
            return hint
        for i in range(min(node.get_child_count(), 4)):  # an unnamed button often holds a named label
            inner = node.get_child_at_index(i)
            if inner and (inner.get_name() or "").strip():
                return re.sub(r"\s+", " ", inner.get_name()).strip()
    except GLib.Error:
        pass
    return ""


def look(pid: int, title: str, screen: tuple[int, int]) -> tuple[list[Item], str]:
    """Everything in a window that can be pressed or filled in, and its readable text."""
    with _LOCK:
        _start()
        frame = _frame(pid, title)
        if frame is None:
            return [], ""
        items, words, seen, count, began = [], [], set(), 0, time.monotonic()
        # In a browser only the page matters. Its address bar and menus would mislead the brain.
        queue = _pages(frame) or [frame]
        while queue and count < MOST_NODES and time.monotonic() - began < MOST_SECONDS:
            node = queue.pop(0)
            count += 1
            try:
                states, role = node.get_state_set(), node.get_role_name()
                if node is not frame and count > 1 and not states.contains(Atspi.StateType.SHOWING) and role not in ("document web", "section", "panel", "filler"):
                    continue
                kind = PRESSABLE.get(role) or FIELDS.get(role)
                raw = node.get_name() or ""
                if kind in ("field", "password") and not states.contains(Atspi.StateType.EDITABLE) and role == "text":
                    kind = None
                if kind and role not in QUIET_ROLES:
                    name = _label(node, raw)
                    ext = node.get_extents(Atspi.CoordType.SCREEN)
                    box = (ext.x, ext.y, ext.width, ext.height)
                    on_screen = box[2] > 3 and box[3] > 3 and 0 <= box[0] + box[2] // 2 < screen[0] and 0 <= box[1] + box[3] // 2 < screen[1]
                    if on_screen and (name or kind in ("field", "password")) and (kind, name, box) not in seen:
                        seen.add((kind, name, box))
                        items.append(Item(kind, name[:160], box, node, _text(node)[:80] if kind == "field" else ""))
                if role in ("paragraph", "heading", "label", "static", "text", "link", "table cell", "list item") and sum(map(len, words)) < 9000:
                    said = re.sub(r"[\s\ufffc]+", " ", raw or _text(node)).strip()
                    if len(said) > 1 and (not words or words[-1] != said):
                        words.append(said)
                for i in range(min(node.get_child_count(), 250)):
                    inner = node.get_child_at_index(i)
                    if inner is not None:
                        queue.append(inner)
            except GLib.Error:
                continue
        return items, "\n".join(words)


def _text(node) -> str:
    try:
        text = node.get_text_iface()
        return Atspi.Text.get_text(text, 0, min(Atspi.Text.get_character_count(text), 2000)) if text else ""
    except (GLib.Error, AttributeError, TypeError):
        return ""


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


def press(item: Item) -> bool:
    """Presses without the mouse, where the app allows it."""
    with _LOCK:
        try:
            act = item.ref.get_action_iface()
            if not act:
                return False
            names = [(Atspi.Action.get_action_name(act, i) or "").lower() for i in range(Atspi.Action.get_n_actions(act))]
            wanted = next((i for i, n in enumerate(names) if n in ("click", "press", "activate", "jump", "toggle", "open", "select", "do default", "dodefault")), None)
            return bool(wanted is not None and Atspi.Action.do_action(act, wanted))
        except (GLib.Error, AttributeError):
            return False


def focus(item: Item) -> bool:
    with _LOCK:
        try:
            part = item.ref.get_component_iface()
            return bool(part and Atspi.Component.grab_focus(part))
        except (GLib.Error, AttributeError):
            return False


def fingerprint(items: list[Item], text: str) -> int:
    return hash((tuple((i.kind, i.name, i.value) for i in items), text[:4000]))
