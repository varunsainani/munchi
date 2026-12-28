"""Windows, keys and settings on an X11 desktop."""

from __future__ import annotations

import os
import select
import subprocess
import threading
import time
from dataclasses import dataclass

from Xlib import X, Xatom, display
from Xlib.error import BadWindow, XError
from Xlib.protocol import event


@dataclass(frozen=True)
class Window:
    id: int
    title: str
    app: str  # WM_CLASS, lower case
    pid: int


def clean_env() -> dict[str, str]:
    """Programs Munchi opens must not inherit its own Python setup."""
    env = dict(os.environ)
    for key in ("PYTHONNOUSERSITE", "PYTHONPATH", "VIRTUAL_ENV", "GDK_BACKEND"):
        env.pop(key, None)
    return env


def run(*command: str, timeout: float = 8, stdin: str | None = None) -> str:
    done = subprocess.run(command, capture_output=True, text=True, timeout=timeout, input=stdin, env=clean_env())
    if done.returncode:
        raise RuntimeError((done.stderr or done.stdout).strip() or f"{command[0]} failed")
    return done.stdout.strip()


def launch(*command: str) -> None:
    subprocess.Popen(
        command, env=clean_env(), start_new_session=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


class Desktop:
    def __init__(self):
        self._x = display.Display()
        self._root = self._x.screen().root
        self._lock = threading.RLock()
        self.moved_by_us = 0.0

    def size(self) -> tuple[int, int]:
        screen = self._x.screen()
        return screen.width_in_pixels, screen.height_in_pixels

    def name(self) -> str:
        return self._x.get_display_name()

    def _atom(self, name: str) -> int:
        return self._x.intern_atom(name)

    def _prop(self, window, name: str, kind=X.AnyPropertyType):
        try:
            found = window.get_full_property(self._atom(name), kind)
            return found.value if found else None
        except XError:
            return None

    def _tell(self, window, message: str, *data: int) -> None:
        data = (list(data) + [0] * 5)[:5]
        body = event.ClientMessage(window=window, client_type=self._atom(message), data=(32, data))
        self._root.send_event(body, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
        self._x.flush()

    def windows(self) -> list[Window]:
        """Normal windows, most recently used first."""
        found = []
        with self._lock:
            normal = self._atom("_NET_WM_WINDOW_TYPE_NORMAL")
            for wid in reversed(self._prop(self._root, "_NET_CLIENT_LIST_STACKING") or []):
                window = self._x.create_resource_object("window", wid)
                try:
                    names = window.get_wm_class() or ("", "")
                    title = self._prop(window, "_NET_WM_NAME") or window.get_wm_name() or ""
                except (BadWindow, XError):
                    continue
                kinds = self._prop(window, "_NET_WM_WINDOW_TYPE")
                if kinds is not None and len(kinds) and normal not in kinds:
                    continue
                if isinstance(title, bytes):
                    title = title.decode("utf-8", "replace")
                pid = self._prop(window, "_NET_WM_PID")
                found.append(Window(wid, title, " ".join(names).lower(), int(pid[0]) if pid is not None and len(pid) else 0))
        return found

    def active(self) -> Window | None:
        """The window that has the keyboard, even if it is a pop-up question."""
        with self._lock:
            value = self._prop(self._root, "_NET_ACTIVE_WINDOW")
            wid = value[0] if value is not None and len(value) else 0
            if not wid:
                return None
            window = self._x.create_resource_object("window", wid)
            try:
                names = window.get_wm_class() or ("", "")
                title = self._prop(window, "_NET_WM_NAME") or window.get_wm_name() or ""
            except (BadWindow, XError):
                return None
        if isinstance(title, bytes):
            title = title.decode("utf-8", "replace")
        return Window(wid, title, " ".join(names).lower(), 0)

    def activate(self, wid: int) -> None:
        with self._lock:
            self._tell(self._x.create_resource_object("window", wid), "_NET_ACTIVE_WINDOW", 2, X.CurrentTime)

    def close(self, wid: int) -> None:
        with self._lock:
            self._tell(self._x.create_resource_object("window", wid), "_NET_CLOSE_WINDOW", X.CurrentTime, 2)

    def minimise(self, wid: int) -> None:
        with self._lock:
            self._tell(self._x.create_resource_object("window", wid), "WM_CHANGE_STATE", 3)

    def _state(self, wid: int, on: bool, *names: str) -> None:
        atoms = [self._atom(name) for name in names] + [0]
        self._tell(self._x.create_resource_object("window", wid), "_NET_WM_STATE", int(on), atoms[0], atoms[1], 2)

    def maximise(self, wid: int, on: bool = True) -> None:
        with self._lock:
            self._state(wid, on, "_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ")

    def keep_above(self, wid: int) -> None:
        with self._lock:
            self._state(wid, True, "_NET_WM_STATE_ABOVE", "_NET_WM_STATE_STICKY")

    def workarea(self) -> tuple[int, int, int, int]:
        with self._lock:
            area = self._prop(self._root, "_NET_WORKAREA", Xatom.CARDINAL)
        screen = self._x.screen()
        return tuple(area[:4]) if area is not None and len(area) >= 4 else (0, 0, screen.width_in_pixels, screen.height_in_pixels)

    def monitors(self) -> list[tuple[int, int, int, int]]:
        """Every screen as x, y, width, height. A projector may be a second one."""
        with self._lock:
            try:
                found = [(m.x, m.y, m.width_in_pixels, m.height_in_pixels) for m in self._root.xrandr_get_monitors().monitors]
            except (XError, AttributeError):
                found = []
        return found or [(0, 0, *self.size())]

    def monitor_of(self, wid: int | None) -> tuple[int, int, int, int]:
        """The screen a window is on, or the first one."""
        screens = self.monitors()
        if wid:
            with self._lock:
                try:
                    window = self._x.create_resource_object("window", wid)
                    size, at = window.get_geometry(), window.translate_coords(self._root, 0, 0)
                    x, y = -at.x + size.width // 2, -at.y + size.height // 2
                except (BadWindow, XError):
                    return screens[0]
            for screen in screens:
                if screen[0] <= x < screen[0] + screen[2] and screen[1] <= y < screen[1] + screen[3]:
                    return screen
        return screens[0]

    # The clipboard. What the user had copied is kept and given back.

    @staticmethod
    def copy(words: str | bytes, kind: str = "UTF8_STRING") -> None:
        subprocess.run(["xclip", "-selection", "clipboard", "-t", kind, "-i"], input=words if isinstance(words, bytes) else words.encode(),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)

    @staticmethod
    def copied(kind: str = "UTF8_STRING") -> str:
        done = subprocess.run(["xclip", "-selection", "clipboard", "-t", kind, "-o"], capture_output=True, timeout=3)
        return done.stdout.decode("utf8", "replace") if done.returncode == 0 else ""

    def keep_copied(self) -> tuple[str, bytes]:
        try:
            kinds = self.copied("TARGETS").split()
            kind = next((k for k in ("image/png", "UTF8_STRING") if k in kinds), "")
            held = subprocess.run(["xclip", "-selection", "clipboard", "-t", kind, "-o"], capture_output=True, timeout=5).stdout if kind else b""
            return kind, held
        except (OSError, subprocess.TimeoutExpired):
            return "", b""

    def give_back(self, kept: tuple[str, bytes]) -> None:
        try:
            self.copy(kept[1], kept[0] or "UTF8_STRING")
        except (OSError, subprocess.TimeoutExpired):
            pass

    def box(self, wid: int) -> tuple[int, int, int, int]:
        """Where a window is: x, y, width, height, without its shadow."""
        with self._lock:
            window = self._x.create_resource_object("window", wid)
            try:
                size, place = window.get_geometry(), window.translate_coords(self._root, 0, 0)
                left, right, top, bottom = (list(self._prop(window, "_GTK_FRAME_EXTENTS") or []) + [0] * 4)[:4]
            except (BadWindow, XError):
                return 0, 0, 0, 0
        return -place.x + left, -place.y + top, size.width - left - right, size.height - top - bottom

    def window_at(self, x: int, y: int) -> Window | None:
        """The window a click there would land in."""
        for window in self.windows():
            left, top, width, height = self.box(window.id)
            if left <= x < left + width and top <= y < top + height and not self.hidden(window.id):
                return window
        return None

    def hidden(self, wid: int) -> bool:
        with self._lock:
            state = self._prop(self._x.create_resource_object("window", wid), "_NET_WM_STATE") or []
            return self._atom("_NET_WM_STATE_HIDDEN") in state

    def tile(self, wid: int, side: str) -> None:
        area, screen = self.workarea(), self.monitor_of(wid)
        x, y = max(area[0], screen[0]), max(area[1], screen[1])
        width = min(area[0] + area[2], screen[0] + screen[2]) - x
        height = min(area[1] + area[3], screen[1] + screen[3]) - y
        half = width // 2
        with self._lock:
            self._state(wid, False, "_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ")
            window = self._x.create_resource_object("window", wid)
            flags = 0 | (0b1111 << 8) | (2 << 12)
            self._tell(window, "_NET_MOVERESIZE_WINDOW", flags, x if side == "left" else x + half, y, half, height)

    def move(self, wid: int, x: int, y: int) -> None:
        with self._lock:
            window = self._x.create_resource_object("window", wid)
            self._tell(window, "_NET_MOVERESIZE_WINDOW", 0 | (0b0011 << 8) | (2 << 12), x, y)

    def framed(self, wid: int) -> bool:
        """Start pictures say what they are here, so they are never in the list of windows."""
        return True

    def show_desktop(self, on: bool = True) -> None:
        with self._lock:
            self._tell(self._root, "_NET_SHOWING_DESKTOP", int(on))

    def answers(self, wid: int, patience: float = 0.4) -> bool:
        """Pings an app. A window can be visible long before the app behind it is ready."""
        line = display.Display()
        try:
            root, ping = line.screen().root, line.intern_atom("_NET_WM_PING")
            window = line.create_resource_object("window", wid)
            try:
                if ping not in window.get_wm_protocols():
                    return True  # this app can't be asked, so don't hold things up
            except XError:
                return False
            root.change_attributes(event_mask=X.SubstructureNotifyMask)
            stamp = int(time.monotonic() * 1000) & 0x7FFFFFFF
            window.send_event(event.ClientMessage(
                window=window, client_type=line.intern_atom("WM_PROTOCOLS"), data=(32, [ping, stamp, wid, 0, 0])))
            line.flush()
            until = time.monotonic() + patience
            while (left := until - time.monotonic()) > 0:
                if not line.pending_events():
                    select.select([line], [], [], left)
                    if not line.pending_events():
                        continue
                got = line.next_event()
                if got.type == X.ClientMessage and list(got.data[1][:3]) == [ping, stamp, wid]:
                    return True
            return False
        finally:
            line.close()

    def pointer(self) -> tuple[int, int]:
        with self._lock:
            at = self._root.query_pointer()
        return at.root_x, at.root_y

    def keys(self, *combos: str) -> None:
        self.moved_by_us = time.monotonic()
        run("xdotool", "key", "--clearmodifiers", *combos)

    def type(self, text: str) -> None:
        self.moved_by_us = time.monotonic()
        run("xdotool", "type", "--clearmodifiers", "--delay", "14", "--file", "-", stdin=text, timeout=20 + len(text) * 0.05)

    def click(self, x: int, y: int) -> None:
        """Presses at a place and puts the pointer back where the user had it."""
        self.moved_by_us = time.monotonic()
        was = self.pointer()
        run("xdotool", "mousemove", str(x), str(y), "click", "1")
        time.sleep(0.08)
        run("xdotool", "mousemove", str(was[0]), str(was[1]))
        self.moved_by_us = time.monotonic()

    def scroll(self, down: bool, amount: int = 6) -> None:
        self.moved_by_us = time.monotonic()
        run("xdotool", "click", "--repeat", str(amount), "--delay", "25", "5" if down else "4")
