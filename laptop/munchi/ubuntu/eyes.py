"""The helper that looks at windows. It runs as a process of its own.

The library behind it shares one connection with everything else in a program and can
bring the whole program down when the bar on the screen uses it at the same moment.
Out here the worst that can happen is that this helper is started again.

It reads one JSON request per line and answers with one line.
"""

from __future__ import annotations

import json
import re
import sys
import threading
import time
from collections import deque

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib  # noqa: E402

from ..screen import Item  # noqa: E402
from ..words import same_title  # noqa: E402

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
                if same_title(name, title):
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


def tabs(pid: int, title: str) -> tuple[int, str, list[str]]:
    """How many tabs a Chrome window has, the address it shows, and the names of its toolbar buttons, one of which is the profile."""
    with _LOCK:
        _start()
        frame = _frame(pid, title)
        try:
            name = (frame.get_name() or "") if frame else ""
            if not same_title(name, title):
                return 0, "", []
            queue, found, address, count, buttons = deque([frame]), 0, "", 0, []
            while queue and count < 3000:
                node = queue.popleft()
                count += 1
                role = node.get_role_name()
                if role.startswith("document"):
                    continue
                found += role == "page tab"
                if role in ("push button", "button") and not (node.get_description() or "") and (node.get_name() or ""):
                    buttons.append(node.get_name()[:60])
                if role in ("entry", "text") and not address:
                    address = _text(node).strip()
                queue += [c for c in (node.get_child_at_index(i) for i in range(min(node.get_child_count(), 300))) if c]
            return found, address, buttons[:60]
        except GLib.Error:
            return 0, "", []


def _tab_nodes(pid: int, title: str) -> list:
    frame = _frame(pid, title)
    if frame is None or not same_title(frame.get_name() or "", title):
        return []
    queue, found, count = deque([frame]), [], 0
    while queue and count < 3000:
        node = queue.popleft()
        count += 1
        role = node.get_role_name()
        if role == "page tab":
            found.append(node)
        elif not role.startswith("document"):
            queue += [c for c in (node.get_child_at_index(i) for i in range(min(node.get_child_count(), 300))) if c]
    return found


def tab_names(pid: int, title: str) -> tuple[list[str], int]:
    """The tabs of a Chrome window from left to right, and which one is showing."""
    with _LOCK:
        _start()
        try:
            nodes = _tab_nodes(pid, title)
            showing = next((i for i, node in enumerate(nodes) if node.get_state_set().contains(Atspi.StateType.SELECTED)), -1)
            return [node.get_name() or "" for node in nodes], showing
        except GLib.Error:
            return [], -1


def tab_do(pid: int, title: str, index: int, what: str) -> bool:
    """Shows or closes one tab, without the mouse and without bringing the window forward."""
    with _LOCK:
        _start()
        try:
            node = _tab_nodes(pid, title)[index]
            if what == "close":
                parts = [node.get_child_at_index(i) for i in range(node.get_child_count())]
                node = next(part for part in parts if part and (part.get_name() or "") == "Close")
            return bool(Atspi.Action.do_action(node.get_action_iface(), 0))
        except (GLib.Error, IndexError, StopIteration, AttributeError, TypeError):
            return False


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


def look(pid: int, title: str, screen: tuple[int, int], whole: bool = False) -> tuple[list[Item], str]:
    """Everything in a window that can be pressed or filled in, and its readable text."""
    with _LOCK:
        _start()
        frame = _frame(pid, title)
        if frame is None:
            return [], ""
        items, words, seen, count, began, size = [], [], set(), 0, time.monotonic(), 0
        most_nodes, most_seconds, most_words = (40000, 6.5, 90000) if whole else (MOST_NODES, MOST_SECONDS, 9000)
        # In a browser only the page matters. Its address bar and menus would mislead the brain.
        queue = deque(_pages(frame) or [frame])
        while queue and count < most_nodes and time.monotonic() - began < most_seconds:
            node = queue.popleft()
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
                if role in ("paragraph", "heading", "label", "static", "text", "link", "table cell", "list item") and size < most_words:
                    said = re.sub(r"[\s\ufffc]+", " ", raw or _text(node)).strip()
                    if len(said) > 1 and (not words or words[-1] != said):
                        words.append(said)
                        size += len(said)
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


def serve() -> None:
    kept: dict[int, list[Item]] = {}
    turn = 0
    for line in sys.stdin:
        try:
            ask = json.loads(line)
            if ask["do"] == "look":
                turn += 1
                items, words = look(ask["pid"], ask["title"], tuple(ask["screen"]), ask.get("whole", False))
                kept[turn] = items
                kept.pop(turn - 4, None)
                answer = {"items": [[i.kind, i.name, i.box, i.value] for i in items], "text": words, "turn": turn}
            elif ask["do"] == "tab_names":
                answer = dict(zip(("names", "showing"), tab_names(ask["pid"], ask["title"])))
            elif ask["do"] == "tab_do":
                answer = {"ok": tab_do(ask["pid"], ask["title"], ask["index"], ask["what"])}
            elif ask["do"] == "tabs":
                answer = dict(zip(("tabs", "address", "buttons"), tabs(ask["pid"], ask["title"])))
            else:
                item = kept[ask["turn"]][ask["number"]]
                answer = {"ok": press(item) if ask["do"] == "press" else focus(item)}
        except Exception as error:  # noqa: BLE001  the other side decides what to do about it
            answer = {"error": f"{type(error).__name__}: {error}"}
        print(json.dumps(answer), flush=True)


if __name__ == "__main__":
    serve()
