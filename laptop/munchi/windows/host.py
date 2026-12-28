"""Windows' settings, sound, media controls and apps."""

from __future__ import annotations

import asyncio
import ctypes
import io
import logging
import os
import re
import threading
import time
import winreg
import winsound
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from ..refused import Refused
from .desktop import launch, program, run, user32

log = logging.getLogger("munchi.windows")

ACCENTS = ("orange", "blue", "purple", "red", "green")
CHROME_DATA = Path(os.environ.get("LOCALAPPDATA", "C:\\")) / "Google/Chrome/User Data"
SETTINGS_WINDOW = "settings"
LOOK = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
TOASTS = r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings"


def _read(path: str, name: str, otherwise=None):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return otherwise


def _write(path: str, name: str, value: int) -> None:
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)


def _tell_everyone(what: str) -> None:
    said = ctypes.c_size_t()
    user32.SendMessageTimeoutW(wintypes.HWND(0xFFFF), 0x1A, 0, ctypes.cast(ctypes.c_wchar_p(what), ctypes.c_void_p).value, 2, 300, ctypes.byref(said))


# Looks. Each change gives back the way to undo it.


def is_dark() -> bool:
    return _read(LOOK, "AppsUseLightTheme", 1) == 0


def set_dark(dark: bool):
    old = _read(LOOK, "AppsUseLightTheme", 1), _read(LOOK, "SystemUsesLightTheme", 1)

    def put(apps: int, system: int) -> None:
        _write(LOOK, "AppsUseLightTheme", apps)
        _write(LOOK, "SystemUsesLightTheme", system)
        _tell_everyone("ImmersiveColorSet")

    put(int(not dark), int(not dark))
    return lambda: put(*old)


def set_accent(colour: str):
    raise Refused("Windows doesn't let me change the accent colour. I can open its settings page for you.")


def wallpapers() -> list[Path]:
    now = str(_read(r"Control Panel\Desktop", "WallPaper", "")).lower()
    folder = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Web"
    return [p for p in folder.rglob("*") if p.suffix.lower() in (".jpg", ".png") and str(p).lower() != now and p.stat().st_size > 100_000]


def set_wallpaper(picture: Path):
    old = str(_read(r"Control Panel\Desktop", "WallPaper", ""))
    put = lambda path: user32.SystemParametersInfoW(20, 0, ctypes.c_wchar_p(path), 3)  # noqa: E731
    if not put(str(picture)):
        raise Refused("Windows didn't accept that picture.")
    return lambda: put(old)


# Sound and light


def _speaker():
    import comtypes
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    comtypes.CoInitialize()
    try:
        device = AudioUtilities.GetSpeakers()
        if hasattr(device, "EndpointVolume"):
            return device.EndpointVolume
        return device.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(IAudioEndpointVolume)
    except (OSError, AttributeError, comtypes.COMError):
        raise Refused("I can't find a speaker on this laptop.") from None


def volume_now() -> tuple[int, bool]:
    speaker = _speaker()
    return round(speaker.GetMasterVolumeLevelScalar() * 100), bool(speaker.GetMute())


def set_level(percent: float) -> None:
    _speaker().SetMasterVolumeLevelScalar(max(0.0, min(1.0, percent / 100)), None)


def set_mute(on: bool) -> None:
    _speaker().SetMute(int(on), None)


def play_sound() -> None:
    sound = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Media/Alarm01.wav"
    winsound.PlaySound(str(sound) if sound.exists() else "SystemExclamation", (winsound.SND_FILENAME if sound.exists() else winsound.SND_ALIAS) | winsound.SND_ASYNC)
    threading.Timer(6, lambda: winsound.PlaySound(None, 0)).start()


def _powershell(command: str, timeout: float = 12) -> str:
    return run("powershell", "-NoProfile", "-NonInteractive", "-Command", f"[Console]::OutputEncoding=[Text.Encoding]::UTF8; {command}", timeout=timeout)


def brightness_now() -> int:
    try:
        return int(_powershell("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop | Select-Object -First 1).CurrentBrightness") or -1)
    except (RuntimeError, ValueError):
        return -1  # an outside screen or a computer without a panel


def set_light(level: int) -> None:
    _powershell(f"Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={int(level)}}} | Out-Null")


# Windows' newer controls answer later, so they get a thread of their own to wait in


class _Waiting:
    def __init__(self):
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()

    def __call__(self, job, seconds: float = 6):
        with self._lock:
            if self._loop is None:
                self._loop = asyncio.new_event_loop()
                threading.Thread(target=self._loop.run_forever, daemon=True, name="munchi-winrt").start()
        return asyncio.run_coroutine_threadsafe(job, self._loop).result(seconds)


_wait = _Waiting()
SWITCHES = ("wifi", "bluetooth", "do_not_disturb", "night_light")


def flip(what: str, on: bool) -> None:
    if what in ("wifi", "bluetooth"):
        async def work():
            from winrt.windows.devices.radios import Radio, RadioKind, RadioState

            await Radio.request_access_async()
            wanted = RadioKind.WI_FI if what == "wifi" else RadioKind.BLUETOOTH
            radios = [r for r in await Radio.get_radios_async() if r.kind == wanted]
            for radio in radios:
                await radio.set_state_async(RadioState.ON if on else RadioState.OFF)
            return bool(radios)

        if not _wait(work()):
            raise Refused(f"This laptop has no {'Wi-Fi' if what == 'wifi' else 'Bluetooth'} that I can switch.")
    elif what == "do_not_disturb":
        _write(TOASTS, "NOC_GLOBAL_SETTING_TOASTS_ENABLED", int(not on))
        _write(r"Software\Microsoft\Windows\CurrentVersion\PushNotifications", "ToastEnabled", int(not on))
    else:
        raise Refused("Windows doesn't let me switch the night light. Say “open the display settings” and I'll take you there.")


def notifications_hidden() -> bool:
    return _read(r"Software\Microsoft\Windows\CurrentVersion\PushNotifications", "ToastEnabled", 1) == 0


PAGES = {
    "main": "", "appearance": "personalization-colors", "wifi": "network-wifi", "bluetooth": "bluetooth", "sound": "sound", "display": "display", "power": "powersleep", "keyboard": "typing",
    "mouse": "mousetouchpad", "background": "personalization-background", "apps": "appsfeatures", "notifications": "notifications", "privacy": "privacy", "network": "network", "about": "about",
}


def open_page(page: str) -> None:
    os.startfile(f"ms-settings:{page}")


def lock() -> None:
    user32.LockWorkStation()


def save_picture(target: Path, desktop) -> None:
    from PIL import ImageGrab

    ImageGrab.grab().save(target)


def picture() -> bytes:
    """The main screen as a small picture. Empty if it can't be taken."""
    from PIL import ImageGrab

    try:
        shot = ImageGrab.grab()
        shot = shot.resize((1366, round(shot.height * 1366 / shot.width))).convert("RGB")
        out = io.BytesIO()
        shot.save(out, "JPEG", quality=80)
        return out.getvalue()
    except OSError:
        return b""  # the screen is locked


class _Power(ctypes.Structure):
    _fields_ = [("line", ctypes.c_byte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte), ("saver", ctypes.c_byte), ("left", wintypes.DWORD), ("full", wintypes.DWORD)]


def battery() -> tuple[int, bool, bool] | None:
    """Percent, charging, full. None without a battery."""
    power = _Power()
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(power))
    if power.flag & 128 or power.percent > 100:
        return None
    return power.percent, bool(power.flag & 8), power.percent == 100 and power.line == 1


# Media controls


@dataclass(frozen=True)
class Player:
    name: str
    playing: bool
    title: str


async def _sessions() -> list:
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager

    return list((await Manager.request_async()).get_sessions())


def players() -> list[Player]:
    """Everything that is playing or paused on the laptop, the playing ones first."""
    async def work():
        found = []
        for session in await _sessions():
            try:
                about = await session.try_get_media_properties_async()
                found.append(Player(session.source_app_user_model_id, int(session.get_playback_info().playback_status) == 4, about.title or ""))
            except OSError:
                continue  # it closed in the meantime
        return found

    try:
        return sorted(_wait(work()), key=lambda p: not p.playing)
    except (OSError, TimeoutError, ImportError):
        return []


def tell_player(player: Player, method: str) -> None:
    async def work():
        for session in await _sessions():
            if session.source_app_user_model_id == player.name:
                await {"Play": session.try_play_async, "Pause": session.try_pause_async, "Next": session.try_skip_next_async, "Previous": session.try_skip_previous_async}[method]()
                return

    _wait(work())


def plays_in(player: Player, pid: int) -> bool:
    """Whether this player is the browser with this process. Windows only tells the program's name."""
    return "chrome" in player.name.lower()


# Apps

NICKNAMES = {
    "chrome": "google chrome", "browser": "google chrome", "vs code": "visual studio code", "vscode": "visual studio code", "code": "visual studio code", "files": "file explorer",
    "file manager": "file explorer", "explorer": "file explorer", "my computer": "file explorer", "text editor": "notepad", "editor": "notepad", "command line": "terminal", "powerpoint": "powerpoint",
    "camera": "camera", "photos": "photos",
}
CHROME_APPS = ("Chrome",)
BLANK_PAGE: dict[str, tuple] = {}
# Programs that are found even if the Start menu doesn't tell, by the name of their file.
BY_FILE = {"winword": "Word", "powerpnt": "PowerPoint", "excel": "Excel", "code": "Visual Studio Code", "soffice": "LibreOffice"}
# How they start with an empty page. Without this Word and PowerPoint show a page of templates, where nobody can type.
EMPTY = {"winword": ("/w",), "powerpnt": ("/B",), "code": ("--new-window",)}
NEW_BY_KEYS = {"excel": "ctrl+n"}


@dataclass(frozen=True)
class App:
    name: str
    id: str

    def get_name(self) -> str:
        return self.name

    def get_id(self) -> str:
        return self.id

    @property
    def file(self) -> str:
        """The name of its program file, such as winword. Empty if Windows doesn't say."""
        found = re.search(r"([^\\/.]+)\.exe(?:\.\d+)?$", self.id, re.I)
        return found[1].lower() if found else next((file for file, name in BY_FILE.items() if name == self.name), "")


_apps: tuple[float, list[App]] = (0.0, [])
_looking = threading.Lock()


def _start_menu() -> dict[str, str]:
    """The list behind the Start menu, asked for directly. In a thread of its own, because Windows ties such a question to its thread."""
    found: dict[str, str] = {}

    def ask():
        import comtypes
        import comtypes.client

        try:
            comtypes.CoInitializeEx(2)
        except OSError:
            pass  # this thread is ready already
        rows = comtypes.client.CreateObject("Shell.Application", dynamic=True).NameSpace("shell:AppsFolder").Items()
        for n in range(rows.Count):
            row = rows.Item(n)
            found[str(row.Name)] = str(row.Path)

    def safely():
        try:
            ask()
        except Exception as error:  # noqa: BLE001  there is a second way
            log.warning("Windows didn't give its list of apps: %s", type(error).__name__)

    asking = threading.Thread(target=safely, daemon=True)
    asking.start()
    asking.join(15)
    return dict(found)


def _shortcuts() -> dict[str, str]:
    """The same from the shortcuts on the disk."""
    menus = [Path(os.environ.get(base, "C:\\")) / r"Microsoft\Windows\Start Menu\Programs" for base in ("PROGRAMDATA", "APPDATA")]
    return {file.stem: str(file) for menu in menus if menu.exists() for file in menu.rglob("*.lnk")}


def _look() -> list[App]:
    global _apps
    with _looking:
        began, how = time.monotonic(), "Windows"
        rows = _start_menu()
        if len(rows) < 8:
            rows, how = {**_shortcuts(), **rows}, "the shortcuts"
        known = {name: App(name, where) for name, where in rows.items() if name and not re.search(r"uninstall|readme|https?:", f"{name} {where}", re.I)}
        known.setdefault("File Explorer", App("File Explorer", "Microsoft.Windows.Explorer"))
        known.setdefault("Settings", App("Settings", "ms-settings:"))
        if program("chrome"):
            known.setdefault("Google Chrome", App("Google Chrome", "Chrome"))
        files = {app.file for app in known.values()}
        for file, name in BY_FILE.items():
            if file not in files and (path := program(file)):
                known.setdefault(name, App(name, path))
        _apps = (time.monotonic(), list(known.values()))
        log.info("found %s apps through %s in %.1f s, among them: %s", len(known), how, time.monotonic() - began,
                 ", ".join(name for file, name in BY_FILE.items() if any(app.file == file for app in known.values())) or "no Office and no VS Code")
        return _apps[1]


def installed() -> list[App]:
    """Every app. Looking again happens on the side, so nobody has to wait for it."""
    if not _apps[1]:
        return _look()
    if time.monotonic() - _apps[0] > 600 and not _looking.locked():
        threading.Thread(target=_look, daemon=True).start()
    return _apps[1]


def windows_of(windows: list, app: App) -> list:
    name = re.escape(app.name.lower())
    close = app.name.lower().replace(" ", "")
    return [w for w in windows if (app.file and app.file in w.app.split()) or re.search(rf"\b{name}(?!\w)", w.app) or close in w.app.split()
            or w.title.lower() == app.name.lower() or re.search(rf"[-–—|] {name}$", w.title.lower())]


def start_app(app: App, new: bool = False) -> bool:
    """Starts it, with an empty page where that is possible. With `new`, False means that it may only have brought its old window forward."""
    path = program(app.file) if app.file in EMPTY else ""
    if path:
        launch(path, *(EMPTY[app.file] if new or app.file != "code" else ()))
        return True
    if app.id.startswith("ms-settings:") or app.id.lower().endswith(".lnk"):
        os.startfile(app.id)
    elif Path(app.id).is_absolute() and Path(app.id).exists():
        launch(app.id)
    else:
        launch("explorer.exe", rf"shell:AppsFolder\{app.id}")
    return False


def editor() -> tuple[str, list[str], list[str]]:
    """What shows code here: its name, how it opens a file in a new window, and in the window that is in front."""
    if path := program("code"):
        return "VS Code", [path, "--new-window"], [path, "--reuse-window"]
    return "Notepad", ["notepad.exe"], []


def writer() -> str:
    """The kind of document that something here can open: Word, LibreOffice, or at least Notepad."""
    return "rtf" if program("winword") else "fodt" if program("soffice") else "txt"


def stay_awake():
    """Keeps the screen on while Munchi runs. Windows holds it for the thread that asked, so that one stays."""
    stop = threading.Event()

    def hold():
        ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(0x80000000 | 1 | 2))
        stop.wait()

    threading.Thread(target=hold, daemon=True, name="munchi-awake").start()
    return stop
