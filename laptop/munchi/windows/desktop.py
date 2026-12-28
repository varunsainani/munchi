"""Windows, keys, mouse and clipboard on Windows. Only what Windows itself offers, called directly."""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import threading
import time
import winreg
from ctypes import wintypes
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import psutil

from ..refused import Refused

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # so every position is in real pixels
except (AttributeError, OSError):
    user32.SetProcessDPIAware()

HWND, LONG_PTR = wintypes.HWND, ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
WINDOW_CALL = ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, wintypes.LPARAM)
SCREEN_CALL = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
user32.GetForegroundWindow.restype = user32.GetAncestor.restype = user32.WindowFromPoint.restype = user32.GetWindow.restype = HWND
user32.GetAncestor.argtypes, user32.GetWindow.argtypes = [HWND, wintypes.UINT], [HWND, wintypes.UINT]
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.GetWindowLongPtrW.restype, user32.GetWindowLongPtrW.argtypes = LONG_PTR, [HWND, ctypes.c_int]
user32.SetWindowPos.argtypes = [HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.PostMessageW.argtypes = [HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageTimeoutW.argtypes = [HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT, wintypes.UINT, ctypes.POINTER(ULONG_PTR)]
user32.MonitorFromWindow.restype, user32.MonitorFromWindow.argtypes = wintypes.HMONITOR, [HWND, wintypes.DWORD]
user32.GetClipboardData.restype = user32.SetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes, user32.GetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE], [wintypes.UINT]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalLock.restype, kernel32.GlobalLock.argtypes = ctypes.c_void_p, [wintypes.HGLOBAL]
kernel32.GlobalUnlock.argtypes, kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL], [wintypes.HGLOBAL]
kernel32.GlobalSize.restype = ctypes.c_size_t
for call in (user32.IsWindowVisible, user32.IsIconic, user32.GetWindowTextLengthW, user32.SetForegroundWindow, user32.BringWindowToTop, user32.IsWindow):
    call.argtypes = [HWND]
user32.ShowWindow.argtypes = [HWND, ctypes.c_int]
user32.GetWindowTextW.argtypes = user32.GetClassNameW.argtypes = [HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowRect.argtypes = [HWND, ctypes.POINTER(wintypes.RECT)]
dwmapi.DwmGetWindowAttribute.argtypes = [HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]


@dataclass(frozen=True)
class Window:
    id: int
    title: str
    app: str  # the name the rest of Munchi knows it by, and its program, lower case
    pid: int


# Starting programs

# The names the rest of Munchi uses, and what they are here.
KNOWN = {
    "chrome": "google-chrome", "firefox": "firefox", "msedge": "microsoft-edge", "slack": "slack", "telegram": "telegram", "code": "code visual studio code",
    "windowsterminal": "terminal", "cmd": "terminal", "powershell": "terminal", "pwsh": "terminal", "conhost": "terminal", "openconsole": "terminal",
}
QUIETLY = subprocess.CREATE_NO_WINDOW


def clean_env() -> dict[str, str]:
    env = dict(os.environ)
    for key in ("PYTHONNOUSERSITE", "PYTHONPATH", "VIRTUAL_ENV", "_MEIPASS2"):
        env.pop(key, None)
    return env


def run(*command: str, timeout: float = 8, stdin: str | None = None) -> str:
    done = subprocess.run(command, capture_output=True, text=True, timeout=timeout, input=stdin, env=clean_env(), creationflags=QUIETLY, encoding="utf-8", errors="replace")
    if done.returncode:
        raise RuntimeError((done.stderr or done.stdout).strip() or f"{command[0]} failed")
    return done.stdout.strip()


@lru_cache
def program(name: str) -> str:
    """Where a program is, the way Windows itself finds it."""
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}.exe") as key:
                path = winreg.QueryValueEx(key, "")[0].strip('"')
                if path and Path(path).exists():
                    return path
        except OSError:
            continue
    office = [rf"Microsoft Office\{root}Office{n}\{name}.exe" for root in ("root\\", "") for n in (16, 15, 14)] if name in ("winword", "excel", "powerpnt") else []
    places = {"chrome": [r"Google\Chrome\Application\chrome.exe"], "firefox": [r"Mozilla Firefox\firefox.exe"], "soffice": [r"LibreOffice\program\soffice.exe"],
              "code": [r"Microsoft VS Code\Code.exe", r"Programs\Microsoft VS Code\Code.exe"]}
    for base in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        for place in places.get(name) or office or [f"{name}.exe"]:
            path = Path(os.environ.get(base, "C:\\")) / place
            if path.exists():
                return str(path)
    return shutil.which(name) or ""


def launch(*command: str) -> None:
    first, *rest = command
    if first == "xdg-open":
        os.startfile(rest[0])
        return
    if first in ("google-chrome", "firefox", "libreoffice"):
        path = program({"google-chrome": "chrome", "libreoffice": "soffice"}.get(first, first))
        if not path:
            name = {"google-chrome": "Google Chrome", "firefox": "Firefox", "libreoffice": "LibreOffice"}[first]
            raise Refused(f"{name} isn't installed on this laptop.")
        extra = ["--force-renderer-accessibility"] if first == "google-chrome" and "--force-renderer-accessibility" not in rest else []
        first, rest = path, [*extra, *rest]
    subprocess.Popen([first, *rest], env=clean_env(), close_fds=True, creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


@lru_cache(maxsize=512)
def _program_of(pid: int, started: float) -> str:
    try:
        process = psutil.Process(pid)
        stem = Path(process.name()).stem.lower()
        if stem == "chrome" and any("user-data-dir" in part and "munchi" in part.lower() for part in process.cmdline()):
            return "munchi-chrome"
    except (psutil.Error, OSError):
        return ""
    return stem


# Keys

KEYS = {
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "super": 0x5B, "return": 0x0D, "enter": 0x0D, "escape": 0x1B, "tab": 0x09, "backspace": 0x08, "delete": 0x2E, "space": 0x20,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "home": 0x24, "end": 0x23, "prior": 0x21, "next": 0x22, "plus": 0xBB, "minus": 0xBD,
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
}
FAR = {0x25, 0x26, 0x27, 0x28, 0x24, 0x23, 0x21, 0x22, 0x2E, 0x5B}  # keys that exist twice on a keyboard


class _Key(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ULONG_PTR)]


class _Mouse(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ULONG_PTR)]


class _Either(ctypes.Union):
    _fields_ = [("key", _Key), ("mouse", _Mouse)]


class _Input(ctypes.Structure):
    _fields_ = [("kind", wintypes.DWORD), ("what", _Either)]


def _send(*inputs: _Input) -> None:
    ready = (_Input * len(inputs))(*inputs)
    user32.SendInput(len(inputs), ready, ctypes.sizeof(_Input))


def _key(vk: int, up: bool = False) -> _Input:
    return _Input(1, _Either(key=_Key(vk, user32.MapVirtualKeyW(vk, 0), (2 if up else 0) | (1 if vk in FAR else 0), 0, 0)))


def _letter(unit: int, up: bool = False) -> _Input:
    return _Input(1, _Either(key=_Key(0, unit, 4 | (2 if up else 0), 0, 0)))


def _button(flags: int, data: int = 0) -> _Input:
    return _Input(0, _Either(mouse=_Mouse(0, 0, data & 0xFFFFFFFF, flags, 0, 0)))


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("whole", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


TEXT, PICTURE = 13, 8  # CF_UNICODETEXT, CF_DIB


class Desktop:
    def __init__(self):
        self._lock = threading.RLock()
        self.moved_by_us = 0.0

    # Windows

    def windows(self) -> list[Window]:
        """Normal windows, the front one first."""
        found: list[Window] = []

        def one(hwnd, _):
            if self._normal(hwnd):
                found.append(self._window(hwnd))
            return True

        user32.EnumWindows(WINDOW_CALL(one), 0)
        return found

    @staticmethod
    def _normal(hwnd: int) -> bool:
        if not user32.IsWindowVisible(hwnd) or not user32.GetWindowTextLengthW(hwnd):
            return False
        cloaked = wintypes.DWORD()
        dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)  # windows of sleeping apps and other desktops
        style = user32.GetWindowLongPtrW(hwnd, -20)
        if cloaked.value or style & 0x80 or (user32.GetWindow(hwnd, 4) and not style & 0x40000):  # tool windows and pop-ups of others
            return False
        return _class(hwnd) not in ("Progman", "WorkerW", "Shell_TrayWnd")

    @staticmethod
    def _window(hwnd: int) -> Window:
        title = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, title, 512)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        try:
            started = psutil.Process(pid.value).create_time()
        except (psutil.Error, OSError):
            started = 0
        stem = _program_of(pid.value, started)
        if stem == "applicationframehost":  # Settings, Calculator and other store apps share one frame
            name = title.value.lower()
        elif stem == "explorer":
            name = "files file explorer"
        else:
            name = KNOWN.get(stem, "")
        # Chrome writes "Page - Google Chrome - Person" here when there are several profiles.
        shown = re.sub(r"( - Google Chrome)(?: - [^-]+| – [^–]+)$", r"\1", title.value) if stem in ("chrome", "munchi-chrome") else title.value
        return Window(int(hwnd), shown, f"{name} {stem}".strip(), pid.value)

    def active(self) -> Window | None:
        hwnd = user32.GetForegroundWindow()
        if not hwnd or _class(hwnd) in ("Progman", "WorkerW", "Shell_TrayWnd"):
            return None
        return self._window(user32.GetAncestor(hwnd, 2) or hwnd)

    def activate(self, wid: int) -> None:
        with self._lock:
            if user32.IsIconic(wid):
                user32.ShowWindow(wid, 9)
            if user32.GetForegroundWindow() == wid:
                return
            # Windows only lets the program in use bring another one forward. A tap on Alt makes that us.
            _send(_key(0x12), _key(0x12, True))
            user32.SetForegroundWindow(wid)
            if user32.GetForegroundWindow() != wid:
                user32.SetWindowPos(wid, -1, 0, 0, 0, 0, 0x13)
                user32.SetWindowPos(wid, -2, 0, 0, 0, 0, 0x53)
                user32.BringWindowToTop(wid)
                user32.SetForegroundWindow(wid)

    def close(self, wid: int) -> None:
        user32.PostMessageW(wid, 0x10, 0, 0)

    def minimise(self, wid: int) -> None:
        user32.ShowWindow(wid, 6)

    def maximise(self, wid: int, on: bool = True) -> None:
        user32.ShowWindow(wid, 3 if on else 9)

    def keep_above(self, wid: int) -> None:
        user32.SetWindowPos(wid, -1, 0, 0, 0, 0, 0x13)

    def move(self, wid: int, x: int, y: int) -> None:
        user32.SetWindowPos(wid, None, x, y, 0, 0, 0x15)

    def tile(self, wid: int, side: str) -> None:
        x, y, width, height = self._monitor(wid)[1]
        half = width // 2
        with self._lock:
            user32.ShowWindow(wid, 9)
            # The frame Windows counts is wider than the one people see, by a few invisible pixels.
            counted, seen = wintypes.RECT(), self.box(wid)
            user32.GetWindowRect(wid, ctypes.byref(counted))
            left, top = seen[0] - counted.left, seen[1] - counted.top
            right, bottom = counted.right - (seen[0] + seen[2]), counted.bottom - (seen[1] + seen[3])
            at = x if side == "left" else x + half
            user32.SetWindowPos(wid, None, at - left, y - top, half + left + right, height + top + bottom, 0x14)

    def box(self, wid: int) -> tuple[int, int, int, int]:
        """Where a window is, as people see it."""
        rect = wintypes.RECT()
        if dwmapi.DwmGetWindowAttribute(wid, 9, ctypes.byref(rect), ctypes.sizeof(rect)):
            user32.GetWindowRect(wid, ctypes.byref(rect))
        return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top

    def window_at(self, x: int, y: int) -> Window | None:
        hwnd = user32.WindowFromPoint(wintypes.POINT(x, y))
        top = user32.GetAncestor(hwnd, 2) if hwnd else None
        return self._window(top) if top and self._normal(top) else None

    def hidden(self, wid: int) -> bool:
        return bool(user32.IsIconic(wid))

    def framed(self, wid: int) -> bool:
        """The picture that Word and others show while they start has no frame, and goes away by itself."""
        return bool(user32.GetWindowLongPtrW(wid, -16) & (0x00C00000 | 0x00040000))

    def show_desktop(self, on: bool = True) -> None:
        self.keys("super+m" if on else "super+shift+m")

    def answers(self, wid: int, patience: float = 0.4) -> bool:
        """A window can be visible long before the program behind it is ready."""
        said = ULONG_PTR()
        return bool(user32.SendMessageTimeoutW(wid, 0, 0, 0, 2, int(patience * 1000), ctypes.byref(said)))

    # Screens

    def size(self) -> tuple[int, int]:
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)

    def name(self) -> str:
        return "screen"

    def _monitor(self, wid: int | None) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
        info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
        user32.GetMonitorInfoW(ctypes.c_void_p(user32.MonitorFromWindow(wid or 0, 1 if not wid else 2)), ctypes.byref(info))
        return tuple((r.left, r.top, r.right - r.left, r.bottom - r.top) for r in (info.whole, info.work))

    def monitor_of(self, wid: int | None) -> tuple[int, int, int, int]:
        return self._monitor(wid)[0]

    def workarea(self) -> tuple[int, int, int, int]:
        return self._monitor(None)[1]

    def monitors(self) -> list[tuple[int, int, int, int]]:
        found = []

        def one(_, __, rect, ___):
            r = rect.contents
            found.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
            return True

        user32.EnumDisplayMonitors(None, None, SCREEN_CALL(one), 0)
        return found or [(0, 0, *self.size())]

    # Clipboard

    @staticmethod
    def _clipboard(work):
        for _ in range(20):  # another program may be holding it for a moment
            if user32.OpenClipboard(None):
                try:
                    return work()
                finally:
                    user32.CloseClipboard()
            time.sleep(0.05)
        raise Refused("The clipboard is busy.")

    def _get(self, kind: int) -> bytes:
        def work():
            handle = user32.GetClipboardData(kind)
            if not handle:
                return b""
            size, at = kernel32.GlobalSize(handle), kernel32.GlobalLock(handle)
            try:
                return ctypes.string_at(at, size)
            finally:
                kernel32.GlobalUnlock(handle)

        return self._clipboard(work)

    def _put(self, data: bytes, kind: int) -> None:
        def work():
            user32.EmptyClipboard()
            if data:
                handle = kernel32.GlobalAlloc(2, len(data))
                ctypes.memmove(kernel32.GlobalLock(handle), data, len(data))
                kernel32.GlobalUnlock(handle)
                user32.SetClipboardData(kind, handle)

        self._clipboard(work)

    def copy(self, words: str, kind: str = "") -> None:
        self._put((words.replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le"), TEXT)

    def copied(self, kind: str = "") -> str:
        return self._get(TEXT).decode("utf-16-le", "replace").split("\0")[0].replace("\r\n", "\n")

    def keep_copied(self) -> tuple[int, bytes]:
        try:
            for kind in (TEXT, PICTURE):
                if user32.IsClipboardFormatAvailable(kind):
                    return kind, self._get(kind)
        except RuntimeError:
            pass
        return 0, b""

    def give_back(self, kept: tuple[int, bytes]) -> None:
        try:
            self._put(kept[1], kept[0] or TEXT)
        except RuntimeError:
            pass

    # Keys and mouse

    def pointer(self) -> tuple[int, int]:
        at = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(at))
        return at.x, at.y

    def keys(self, *combos: str) -> None:
        self.moved_by_us = time.monotonic()
        for combo in combos:
            codes = [KEYS.get(part.lower()) or ord(part.upper()) for part in combo.split("+")]
            _send(*(_key(code) for code in codes))
            _send(*(_key(code, True) for code in reversed(codes)))
            time.sleep(0.03)

    def type(self, text: str) -> None:
        self.moved_by_us = time.monotonic()
        for letter in text.replace("\r\n", "\n"):
            if letter == "\n":
                _send(_key(0x0D), _key(0x0D, True))
            else:
                raw = letter.encode("utf-16-le")
                units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
                _send(*(_letter(unit) for unit in units), *(_letter(unit, True) for unit in units))
            time.sleep(0.012)
        self.moved_by_us = time.monotonic()

    def click(self, x: int, y: int) -> None:
        """Presses at a place and puts the pointer back where the user had it."""
        self.moved_by_us = time.monotonic()
        was = self.pointer()
        user32.SetCursorPos(x, y)
        time.sleep(0.04)
        _send(_button(2), _button(4))
        time.sleep(0.06)
        user32.SetCursorPos(*was)
        self.moved_by_us = time.monotonic()

    def scroll(self, down: bool, amount: int = 6) -> None:
        self.moved_by_us = time.monotonic()
        was, front = self.pointer(), self.active()
        if front:  # the wheel turns what is under the pointer
            x, y, width, height = self.box(front.id)
            user32.SetCursorPos(x + width // 2, y + height // 2)
            time.sleep(0.04)
        for _ in range(amount):
            _send(_button(0x800, -120 if down else 120))
            time.sleep(0.02)
        user32.SetCursorPos(*was)
        self.moved_by_us = time.monotonic()


def _class(hwnd: int) -> str:
    name = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, name, 64)
    return name.value
