"""Ubuntu's settings, sound, media controls and apps."""

from __future__ import annotations

import logging
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from .desktop import launch, run  # noqa: E402

LOOK = "org.gnome.desktop.interface"
PAPER = "org.gnome.desktop.background"
ACCENTS = ("orange", "bark", "sage", "olive", "viridian", "prussiangreen", "blue", "purple", "magenta", "red")
CHROME_DATA = Path.home() / ".config/google-chrome"
SETTINGS_WINDOW = "gnome-control-center"


def get(schema: str, key: str) -> str:
    return run("gsettings", "get", schema, key).strip("'")


def put(schema: str, key: str, value: str) -> None:
    run("gsettings", "set", schema, key, value)
    if get(schema, key) != value:
        raise RuntimeError("Ubuntu didn't accept that setting.")


# Looks. Each change gives back the way to undo it.


def _gtk_theme(accent: str, dark: bool) -> str:
    return "Yaru" + ("" if accent == "orange" else f"-{accent}") + ("-dark" if dark else "")


def _accent() -> str:
    found = re.fullmatch(r"Yaru(?:-([a-z]+?))??(?:-dark)?", get(LOOK, "gtk-theme"))
    return (found and found[1]) or "orange"


def is_dark() -> bool:
    return get(LOOK, "color-scheme") == "prefer-dark"


def set_dark(dark: bool):
    was, gtk = get(LOOK, "color-scheme"), get(LOOK, "gtk-theme")
    accent = _accent()
    put(LOOK, "color-scheme", "prefer-dark" if dark else "default")
    if gtk.startswith("Yaru"):
        put(LOOK, "gtk-theme", _gtk_theme(accent, dark))
    return lambda: (put(LOOK, "color-scheme", was), put(LOOK, "gtk-theme", gtk))


def set_accent(colour: str):
    old = get(LOOK, "gtk-theme"), get(LOOK, "icon-theme")
    dark = is_dark()
    put(LOOK, "gtk-theme", _gtk_theme(colour, dark))
    put(LOOK, "icon-theme", _gtk_theme(colour, dark) if colour != "orange" else "Yaru")
    return lambda: (put(LOOK, "gtk-theme", old[0]), put(LOOK, "icon-theme", old[1]))


def wallpapers() -> list[Path]:
    """Every picture Ubuntu has for the background, without the one that is up now."""
    now = get(PAPER, "picture-uri"), get(PAPER, "picture-uri-dark")
    return [p for p in Path("/usr/share/backgrounds").iterdir() if p.suffix.lower() in (".jpg", ".png", ".webp") and p.as_uri() not in now]


def set_wallpaper(picture: Path):
    old = get(PAPER, "picture-uri"), get(PAPER, "picture-uri-dark")
    put(PAPER, "picture-uri", picture.as_uri())
    put(PAPER, "picture-uri-dark", picture.as_uri())
    return lambda: (put(PAPER, "picture-uri", old[0]), put(PAPER, "picture-uri-dark", old[1]))


# Sound and light

SINK = "@DEFAULT_AUDIO_SINK@"


def volume_now() -> tuple[int, bool]:
    said = run("wpctl", "get-volume", SINK)
    return round(float(re.search(r"[\d.]+", said)[0]) * 100), "MUTED" in said


def set_level(percent: float) -> None:
    run("wpctl", "set-volume", SINK, f"{percent / 100:.2f}")


def set_mute(on: bool) -> None:
    run("wpctl", "set-mute", SINK, "1" if on else "0")


def play_sound() -> None:
    launch("pw-play", "/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga")


POWER = ("--session", "--dest", "org.gnome.SettingsDaemon.Power", "--object-path", "/org/gnome/SettingsDaemon/Power")


def brightness_now() -> int:
    said = run("gdbus", "call", *POWER, "--method", "org.freedesktop.DBus.Properties.Get",
               "org.gnome.SettingsDaemon.Power.Screen", "Brightness")
    return int(re.search(r"-?\d+", said)[0])


def set_light(level: int) -> None:
    run("gdbus", "call", *POWER, "--method", "org.freedesktop.DBus.Properties.Set",
        "org.gnome.SettingsDaemon.Power.Screen", "Brightness", f"<int32 {level}>")


SWITCHES = ("wifi", "bluetooth", "do_not_disturb", "night_light")


def flip(what: str, on: bool) -> None:
    if what == "wifi":
        run("nmcli", "radio", "wifi", "on" if on else "off")
    elif what == "bluetooth":
        run("bluetoothctl", "power", "on" if on else "off")
    elif what == "do_not_disturb":
        put("org.gnome.desktop.notifications", "show-banners", "false" if on else "true")
    else:
        put("org.gnome.settings-daemon.plugins.color", "night-light-enabled", "true" if on else "false")


def notifications_hidden() -> bool:
    return get("org.gnome.desktop.notifications", "show-banners") == "false"


PAGES = {
    "main": "", "appearance": "background", "wifi": "wifi", "bluetooth": "bluetooth", "sound": "sound", "display": "display",
    "power": "power", "keyboard": "keyboard", "mouse": "mouse", "background": "background", "apps": "applications",
    "notifications": "notifications", "privacy": "privacy", "network": "network", "about": "system",
}


def open_page(page: str) -> None:
    launch("gnome-control-center", *([page] if page else []))


def lock() -> None:
    run("loginctl", "lock-session")


def save_picture(target: Path, desktop) -> None:
    size = desktop.size()
    run("ffmpeg", "-loglevel", "error", "-f", "x11grab", "-video_size", f"{size[0]}x{size[1]}", "-i", desktop.name(), "-frames:v", "1", str(target))


def picture() -> bytes:
    """The whole screen as a small picture. Empty if it can't be taken."""
    import os

    try:
        return subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-f", "x11grab", "-i", os.environ.get("DISPLAY", ":0"), "-frames:v", "1", "-vf", "scale=1366:-1", "-q:v", "5", "-f", "mjpeg", "-"],
            capture_output=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return b""


def battery() -> tuple[int, bool, bool] | None:
    """Percent, charging, full. None without a battery."""
    for supply in Path("/sys/class/power_supply").glob("BAT*"):
        level, state = (supply / "capacity").read_text().strip(), (supply / "status").read_text().strip().lower()
        return int(level), state == "charging", state == "full"
    return None


# Media controls


@dataclass(frozen=True)
class Player:
    name: str
    playing: bool
    title: str


BUS = ("gdbus", "call", "--session", "--timeout", "2", "--dest")
PLAYER = ("--object-path", "/org/mpris/MediaPlayer2", "--method")


def players() -> list[Player]:
    """Everything that is playing or paused on the laptop, the playing ones first."""
    names = run(*BUS, "org.freedesktop.DBus", "--object-path", "/org/freedesktop/DBus", "--method", "org.freedesktop.DBus.ListNames")
    found = []
    for name in sorted(set(re.findall(r"org\.mpris\.MediaPlayer2\.[\w.\-]+", names))):
        try:
            state = run(*BUS, name, *PLAYER, "org.freedesktop.DBus.Properties.Get", "org.mpris.MediaPlayer2.Player", "PlaybackStatus")
            about = run(*BUS, name, *PLAYER, "org.freedesktop.DBus.Properties.Get", "org.mpris.MediaPlayer2.Player", "Metadata")
        except RuntimeError:
            continue  # it closed in the meantime
        title = re.search(r"'xesam:title': <(['\"])(.*?)\1>", about)
        found.append(Player(name, "Playing" in state, title[2] if title else ""))
    return sorted(found, key=lambda p: not p.playing)


def tell_player(player: Player, method: str) -> None:
    run(*BUS, player.name, *PLAYER, f"org.mpris.MediaPlayer2.Player.{method}")


def plays_in(player: Player, pid: int) -> bool:
    """Whether this player is the browser with this process. Chrome puts its process number into the name."""
    return bool(re.search(rf"instance_?{pid}\b", player.name))


# Apps


NICKNAMES = {
    "chrome": "google chrome", "browser": "google chrome", "vs code": "visual studio code", "vscode": "visual studio code",
    "code": "visual studio code", "file manager": "files", "word": "libreoffice writer", "writer": "libreoffice writer",
    "excel": "libreoffice calc", "powerpoint": "libreoffice impress", "calc": "libreoffice calc", "notepad": "text editor",
    "editor": "text editor", "command line": "terminal",
}


def installed() -> list[Gio.DesktopAppInfo]:
    return [a for a in Gio.AppInfo.get_all() if a.should_show()]


def windows_of(windows: list, app: Gio.DesktopAppInfo) -> list:
    own = {(app.get_startup_wm_class() or "").lower()} - {""}
    # Writer, Calc and Impress are all started by the same file, so the file only counts if the app doesn't say what its windows are called.
    marks = {*(own or {Path(app.get_executable() or "").name.lower()}), Path(app.get_id() or "").stem.lower(), app.get_name().lower()} - {"", "env", "flatpak", "snap", "sh", "bash"}
    return [w for w in windows if any(m in w.app.split() or m == w.app for m in marks)]


CHROME_APPS = ("google-chrome.desktop", "com.google.Chrome.desktop")
# These reopen the user's last files, so typing would land in them. Always start with a blank page instead.
BLANK_PAGE = {"org.gnome.TextEditor.desktop": ("gnome-text-editor", "--standalone")}


NEW_BY_KEYS: dict[str, str] = {}
NEW_WINDOW = ("newdocument", "newwindow", "newemptywindow")


def _new_window(app: Gio.DesktopAppInfo) -> list[str]:
    """What the app itself offers for a new window, the entry one sees after a right click on its picture."""
    action = next((name for name in app.list_actions() if re.sub(r"[\W_]", "", name).lower() in NEW_WINDOW), None)
    if not action:
        return []
    entry = GLib.KeyFile()
    entry.load_from_file(app.get_filename(), GLib.KeyFileFlags.NONE)
    return [part for part in shlex.split(entry.get_string(f"Desktop Action {action}", "Exec")) if not re.fullmatch(r"%\w", part)]


def start_app(app: Gio.DesktopAppInfo, new: bool = False) -> bool:
    """Starts it. With `new`, False means that it may only have brought its old window forward."""
    command = BLANK_PAGE.get(app.get_id()) or (_new_window(app) if new else None)
    launch(*(command or ("gio", "launch", app.get_filename())))
    return bool(command)


def editor() -> tuple[str, list[str], list[str]]:
    """What shows code here: its name, how it opens a file in a new window, and in the window that is in front."""
    for name, command in (("VS Code", "code"), ("VSCodium", "codium"), ("Cursor", "cursor")):
        if shutil.which(command):
            return name, [command, "--new-window"], [command, "--reuse-window"]
    return "Text Editor", ["gnome-text-editor", "--standalone"], []


def writer() -> str:
    """The kind of document that something here can open."""
    return "fodt" if shutil.which("libreoffice") else "txt"


def stay_awake():
    """Keeps the screen on while Munchi runs. The returned connection holds the request, so it ends with Munchi."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        bus.call_sync("org.gnome.SessionManager", "/org/gnome/SessionManager", "org.gnome.SessionManager", "Inhibit",
                      GLib.Variant("(susu)", ("Munchi", 0, "Munchi is listening", 4 | 8)), None, Gio.DBusCallFlags.NONE, 3000)
        return bus
    except GLib.Error as error:
        logging.getLogger("munchi").warning("the screen may turn off: %s", error.message)
        return None
