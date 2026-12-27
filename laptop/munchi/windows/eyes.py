"""What is in a window, by name, from the description Windows apps give to screen readers (UI Automation)."""

from __future__ import annotations

import ctypes
import re
import sys
import time

import comtypes
import comtypes.client

from ..screen import Item
from ..words import same_title
from .desktop import Desktop

sys.coinit_flags = 0
comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as UIA  # noqa: E402

MOST_SECONDS = 3.0
KINDS = {
    50000: "button", 50031: "button", 50005: "link", 50011: "menu", 50002: "checkbox", 50013: "option", 50019: "tab", 50003: "list", 50007: "item", 50024: "item", 50029: "item", 50004: "field",
}
BUTTON, EDIT, LINK, LIST_ITEM, TEXT, DOCUMENT, TAB, GROUP = 50000, 50004, 50005, 50007, 50020, 50030, 50019, 50026
NAME, KIND, BOX, OFF, PASSWORD, VALUE, SELECTED, READ_ONLY = 30005, 30003, 30001, 30022, 30019, 30045, 30079, 30046
CHILDREN, DESCENDANTS = 2, 4

_uia = None
_desk = Desktop()


def _start():
    global _uia
    if _uia is None:
        _uia = comtypes.client.CreateObject(UIA.CUIAutomation8, interface=UIA.IUIAutomation)
    return _uia


def _cache(*wanted: int):
    cache = _start().CreateCacheRequest()
    for one in wanted or (NAME, KIND, BOX, OFF, PASSWORD, VALUE, READ_ONLY):
        cache.AddProperty(one)
    return cache


def _window(pid: int, title: str):
    """The window with this title that belongs to this program."""
    front = _desk.active()  # a question such as "save?" belongs to another window and is not in the list
    windows = [w for w in [*_desk.windows(), *([front] if front else [])] if w.pid == pid or not pid]
    best = next((w for w in windows if w.title == title), None) or next((w for w in windows if same_title(w.title, title)), None)
    return _start().ElementFromHandle(ctypes.c_void_p(best.id)) if best else None


def _all(element, condition, cache, scope=DESCENDANTS) -> list:
    found = element.FindAllBuildCache(scope, condition, cache)
    return [found.GetElement(i) for i in range(found.Length)] if found else []


def _is(prop: int, value):
    return _start().CreatePropertyCondition(prop, value)


def _get(element, prop: int):
    try:
        return element.GetCachedPropertyValue(prop)
    except comtypes.COMError:
        return None


def _page(window):
    """The web page that is showing in a browser window."""
    here = _start().CreateAndCondition(_is(KIND, DOCUMENT), _is(OFF, False))
    try:
        return window.FindFirst(DESCENDANTS, here)
    except comtypes.COMError:
        return None


def look(pid: int, title: str, screen: tuple[int, int], whole: bool = False) -> tuple[list[Item], str]:
    """Everything in a window that can be pressed or filled in, and its readable text."""
    window = _window(pid, title)
    if window is None:
        return [], ""
    browser = re.search(r"Google Chrome|Mozilla Firefox|Microsoft.? Edge", title)
    root = (_page(window) if browser else None) or window
    shown = _start().CreateAndCondition(_start().ControlViewCondition, _is(OFF, False))
    condition = _start().ControlViewCondition if whole else shown
    items, words, seen, size, began, most = [], [], set(), 0, time.monotonic(), 90000 if whole else 9000
    try:
        elements = _all(root, condition, _cache())
    except comtypes.COMError:
        return [], ""
    for element in elements:
        if time.monotonic() - began > (6.5 if whole else MOST_SECONDS):
            break
        kind, name = _get(element, KIND), re.sub(r"\s+", " ", _get(element, NAME) or "").strip()
        box = _get(element, BOX) or (0, 0, 0, 0)
        box = tuple(int(v) for v in box)
        known = KINDS.get(kind)
        value = str(_get(element, VALUE) or "") if kind in (EDIT, 50003) else ""
        if known == "field" and _get(element, PASSWORD):
            known, value = "password", ""
        elif known == "field" and _get(element, READ_ONLY):
            known = None
        middle = box[0] + box[2] // 2, box[1] + box[3] // 2
        on_screen = box[2] > 3 and box[3] > 3 and 0 <= middle[0] < screen[0] and 0 <= middle[1] < screen[1]
        if known and on_screen and (name or known in ("field", "password")) and (known, name, box) not in seen:
            seen.add((known, name, box))
            items.append(Item(known, name[:160], box, element, value[:80]))
        if kind in (TEXT, LINK, LIST_ITEM, 50029, 50034, 50035) and len(name) > 1 and size < most and (not words or words[-1] != name):
            words.append(name)
            size += len(name)
    return items, "\n".join(words)


def _pattern(element, number: int, kind):
    try:
        found = element.GetCurrentPattern(number)
        return found.QueryInterface(kind) if found else None
    except (comtypes.COMError, ValueError):
        return None


def _do(element) -> bool:
    """Presses without the mouse, in the way the thing itself offers."""
    for number, kind, act in (
        (10000, UIA.IUIAutomationInvokePattern, "Invoke"), (10015, UIA.IUIAutomationTogglePattern, "Toggle"),
        (10010, UIA.IUIAutomationSelectionItemPattern, "Select"), (10018, UIA.IUIAutomationLegacyIAccessiblePattern, "DoDefaultAction"),
    ):
        if pattern := _pattern(element, number, kind):
            try:
                getattr(pattern, act)()
                return True
            except comtypes.COMError:
                continue
    return False


def press(item: Item) -> bool:
    return _do(item.ref)


def focus(item: Item) -> bool:
    try:
        item.ref.SetFocus()
        return True
    except comtypes.COMError:
        return False


# Chrome's own tabs


def _tab_items(window) -> list:
    """The tabs from left to right. Pages can hold things that look like tabs, but those are inside the page."""
    page, top = _page(window), 10**6
    if page is not None:
        top = page.CurrentBoundingRectangle.top
    found = _all(window, _is(KIND, TAB), _cache(NAME, BOX, SELECTED))
    strip = [t for t in found if (_get(t, BOX) or (0, 0, 0, 0))[1] < top]
    return sorted(strip, key=lambda t: _get(t, BOX)[0])


def tabs(pid: int, title: str) -> tuple[int, str, list[str]]:
    """How many tabs a Chrome window has, the address it shows, and the names of its toolbar buttons, one of which is the profile."""
    window = _window(pid, title)
    if window is None:
        return 0, "", []
    try:
        count, page = len(_tab_items(window)), _page(window)
        top = page.CurrentBoundingRectangle.top if page is not None else 10**6
        above = lambda e: (_get(e, BOX) or (0, 0, 0, 0))[1] < top  # noqa: E731
        fields = [e for e in _all(window, _is(KIND, EDIT), _cache(NAME, VALUE, BOX)) if above(e)]
        buttons = [_get(e, NAME) or "" for e in _all(window, _is(KIND, BUTTON), _cache(NAME, BOX)) if above(e)]
        return count, str(_get(fields[0], VALUE) or "") if fields else "", [b[:60] for b in buttons if b][:60]
    except comtypes.COMError:
        return 0, "", []


def tab_names(pid: int, title: str) -> tuple[list[str], int]:
    window = _window(pid, title)
    if window is None:
        return [], -1
    try:
        items = _tab_items(window)
        return [_get(t, NAME) or "" for t in items], next((i for i, t in enumerate(items) if _get(t, SELECTED)), -1)
    except comtypes.COMError:
        return [], -1


def tab_do(pid: int, title: str, index: int, what: str) -> bool:
    """Shows or closes one tab, without the mouse."""
    window = _window(pid, title)
    if window is None:
        return False
    try:
        tab = _tab_items(window)[index]
        if what == "close":
            buttons = _all(tab, _is(KIND, BUTTON), _cache(NAME))
            tab = next((b for b in buttons if (_get(b, NAME) or "").lower().startswith("close")), buttons[-1] if buttons else None)
        return tab is not None and _do(tab)
    except (comtypes.COMError, IndexError):
        return False
