"""Laptop settings: theme, sound, brightness, Wi-Fi and so on."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..desktop import run
from .core import QUIET, Failed, action, choice, number, text

LOOK = "org.gnome.desktop.interface"
PAPER = "org.gnome.desktop.background"
ACCENTS = ("orange", "bark", "sage", "olive", "viridian", "prussiangreen", "blue", "purple", "magenta", "red")
PICTURES = Path("/usr/share/backgrounds")


def get(schema: str, key: str) -> str:
    return run("gsettings", "get", schema, key).strip("'")


def put(schema: str, key: str, value: str) -> None:
    run("gsettings", "set", schema, key, value)
    if get(schema, key) != value:
        raise Failed("Ubuntu didn't accept that setting.")


def _gtk_theme(accent: str, dark: bool) -> str:
    return "Yaru" + ("" if accent == "orange" else f"-{accent}") + ("-dark" if dark else "")


def _accent() -> str:
    found = re.fullmatch(r"Yaru(?:-([a-z]+?))??(?:-dark)?", get(LOOK, "gtk-theme"))
    return (found and found[1]) or "orange"


@action(
    "Change the desktop theme between dark and light. Opens Settings so people can see it change.",
    mode=choice("dark", "light", "switch", about="'switch' changes to the opposite of the current theme"),
)
async def set_theme(ctx, mode: str) -> str:
    was_dark = get(LOOK, "color-scheme") == "prefer-dark"
    dark = not was_dark if mode == "switch" else mode == "dark"
    accent, old_gtk = _accent(), get(LOOK, "gtk-theme")
    async with ctx.step("Open Settings"):
        await ctx.show_settings("background")
    async with ctx.step(f"Switch to {'dark' if dark else 'light'}"):
        put(LOOK, "color-scheme", "prefer-dark" if dark else "default")
        if old_gtk.startswith("Yaru"):
            put(LOOK, "gtk-theme", _gtk_theme(accent, dark))

    def back():
        put(LOOK, "color-scheme", "prefer-dark" if was_dark else "default")
        put(LOOK, "gtk-theme", old_gtk)

    ctx.can_undo("theme", back)
    return f"Your desktop is {'dark' if dark else 'light'} now"


@action("Change the accent colour of the desktop.", colour=choice(*ACCENTS))
async def set_accent(ctx, colour: str) -> str:
    old = get(LOOK, "gtk-theme"), get(LOOK, "icon-theme")
    dark = get(LOOK, "color-scheme") == "prefer-dark"
    async with ctx.step("Open Settings"):
        await ctx.show_settings("background")
    async with ctx.step(f"Change the accent to {colour}"):
        put(LOOK, "gtk-theme", _gtk_theme(colour, dark))
        put(LOOK, "icon-theme", _gtk_theme(colour, dark) if colour != "orange" else "Yaru")
    ctx.can_undo("accent colour", lambda: (put(LOOK, "gtk-theme", old[0]), put(LOOK, "icon-theme", old[1])))
    return f"The accent colour is {colour} now"


@action("Change the wallpaper: puts a new background picture on the desktop straight away.", about=text("words to look for in the picture name", optional=True))
async def change_wallpaper(ctx, about: str = "") -> str:
    old = get(PAPER, "picture-uri"), get(PAPER, "picture-uri-dark")
    pictures = [p for p in PICTURES.iterdir() if p.suffix.lower() in (".jpg", ".png", ".webp")]
    wanted = [p for p in pictures if about and any(w in p.stem.lower() for w in about.lower().split())]
    choices = [p for p in wanted or pictures if p.as_uri() not in old]
    if not choices:
        raise Failed("I couldn't find another wallpaper.")
    picked = random.choice(choices)
    async with ctx.step("Show the desktop"):
        ctx.desktop.show_desktop()
    async with ctx.step("Change the wallpaper"):
        put(PAPER, "picture-uri", picked.as_uri())
        put(PAPER, "picture-uri-dark", picked.as_uri())
    ctx.can_undo("wallpaper", lambda: (put(PAPER, "picture-uri", old[0]), put(PAPER, "picture-uri-dark", old[1])))
    return "New wallpaper is up"


SINK = "@DEFAULT_AUDIO_SINK@"


def volume_now() -> tuple[int, bool]:
    said = run("wpctl", "get-volume", SINK)
    return round(float(re.search(r"[\d.]+", said)[0]) * 100), "MUTED" in said


@action(
    "Set, raise, lower, mute or unmute the sound.", QUIET,
    change=choice("set", "up", "down", "mute", "unmute"),
    percent=number("the level for 'set', or how much to go up or down", optional=True),
)
async def set_volume(ctx, change: str, percent: int | None = None) -> str:
    level, muted = volume_now()
    if change == "set" and percent is None:
        raise Failed("What volume should I set?")
    async with ctx.step("Change the volume"):
        if change in ("mute", "unmute"):
            run("wpctl", "set-mute", SINK, "1" if change == "mute" else "0")
        else:
            step = percent or 10
            new = {"set": percent, "up": level + step, "down": level - step}[change]
            new = max(0, min(100, new))
            run("wpctl", "set-mute", SINK, "0")
            run("wpctl", "set-volume", SINK, f"{new / 100:.2f}")
    ctx.can_undo("volume", lambda: (
        run("wpctl", "set-volume", SINK, f"{level / 100:.2f}"), run("wpctl", "set-mute", SINK, "1" if muted else "0")))
    now, silent = volume_now()
    return "Sound is off" if silent else f"Volume is {now}%"


SCREEN = ("--session", "--dest", "org.gnome.SettingsDaemon.Power", "--object-path", "/org/gnome/SettingsDaemon/Power")


def brightness_now() -> int:
    said = run("gdbus", "call", *SCREEN, "--method", "org.freedesktop.DBus.Properties.Get",
               "org.gnome.SettingsDaemon.Power.Screen", "Brightness")
    return int(re.search(r"-?\d+", said)[0])


def _brightness(level: int) -> None:
    run("gdbus", "call", *SCREEN, "--method", "org.freedesktop.DBus.Properties.Set",
        "org.gnome.SettingsDaemon.Power.Screen", "Brightness", f"<int32 {level}>")


@action(
    "Set, raise or lower the screen brightness.", QUIET,
    change=choice("set", "up", "down"),
    percent=number("the level for 'set', or how much to go up or down", optional=True),
)
async def set_brightness(ctx, change: str, percent: int | None = None) -> str:
    level = brightness_now()
    if level < 0:
        raise Failed("This screen doesn't let me change its brightness.")
    if change == "set" and percent is None:
        raise Failed("What brightness should I set?")
    step = percent or 20
    new = max(5, min(100, {"set": percent, "up": level + step, "down": level - step}[change]))
    async with ctx.step("Change the brightness"):
        _brightness(new)
    ctx.can_undo("brightness", lambda: _brightness(level))
    return f"Brightness is {brightness_now()}%"


SWITCHES = ("wifi", "bluetooth", "do_not_disturb", "night_light")


@action(
    "Turn Wi-Fi, Bluetooth, do not disturb or night light on or off. To silence or turn off notifications, turn do_not_disturb ON.", QUIET,
    what=choice(*SWITCHES), state=choice("on", "off", about="for do_not_disturb: 'on' hides notifications, 'off' lets them through"),
)
async def switch(ctx, what: str, state: str) -> str:
    on = state == "on"
    name = {"wifi": "Wi-Fi", "bluetooth": "Bluetooth", "do_not_disturb": "Do not disturb", "night_light": "Night light"}[what]
    if what == "wifi" and not on and ctx.link_via == "internet":
        raise Failed("Turning Wi-Fi off would cut us off. Plug in the USB cable first.")

    def flip(value: bool) -> None:
        if what == "wifi":
            run("nmcli", "radio", "wifi", "on" if value else "off")
        elif what == "bluetooth":
            run("bluetoothctl", "power", "on" if value else "off")
        elif what == "do_not_disturb":
            put("org.gnome.desktop.notifications", "show-banners", "false" if value else "true")
        else:
            put("org.gnome.settings-daemon.plugins.color", "night-light-enabled", "true" if value else "false")

    async with ctx.step(f"Turn {name} {state}"):
        flip(on)
    ctx.can_undo(name, lambda: flip(not on))
    return f"{name} is {state}"


PAGES = {
    "main": "", "appearance": "background", "wifi": "wifi", "bluetooth": "bluetooth", "sound": "sound", "display": "display",
    "power": "power", "keyboard": "keyboard", "mouse": "mouse", "background": "background", "apps": "applications",
    "notifications": "notifications", "privacy": "privacy", "network": "network", "about": "system",
}


@action("Open the Settings app, on a certain page if one was named.", page=choice(*PAGES, optional=True))
async def open_settings(ctx, page: str = "main") -> str:
    async with ctx.step("Open Settings"):
        await ctx.show_settings(PAGES[page])
    return "Settings is open" + (f" on the {page} page" if page != "main" else "")


@action("Lock the screen.")
async def lock_screen(ctx) -> str:
    async with ctx.step("Lock the screen"):
        run("loginctl", "lock-session")
    return "Screen is locked"


@action("Take a picture of the whole screen.")
async def take_screenshot(ctx) -> str:
    folder = Path.home() / "Pictures/Screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"Munchi {datetime.now():%Y-%m-%d %H-%M-%S}.png"
    async with ctx.step("Take a screenshot"):
        size = ctx.desktop.size()
        run("ffmpeg", "-loglevel", "error", "-f", "x11grab", "-video_size", f"{size[0]}x{size[1]}",
            "-i", ctx.desktop.name(), "-frames:v", "1", str(target))
    return "Screenshot saved in Pictures"


@action("Tell the time, the date or the battery level.", QUIET, what=choice("time", "date", "battery"))
async def tell(ctx, what: str) -> str:
    now = datetime.now()
    if what == "time":
        return f"It's {now:%I:%M %p}".replace("It's 0", "It's ")
    if what == "date":
        return f"It's {now:%A, %d %B %Y}"
    for supply in Path("/sys/class/power_supply").glob("BAT*"):
        level, state = (supply / "capacity").read_text().strip(), (supply / "status").read_text().strip().lower()
        return "Battery is full" if state == "full" else f"Battery is at {level}% and {'charging' if state == 'charging' else 'not charging'}"
    raise Failed("I can't find a battery on this laptop.")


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


@action("Control the music or video that is playing.", what=choice("play", "pause", "next", "previous"))
async def media(ctx, what: str) -> str:
    found = players()
    # "Pause" is about something that plays, and "play" about something that is paused.
    fitting = [p for p in found if p.playing is (what != "play")] or (found if what in ("next", "previous") else [])
    if not fitting:
        raise Failed("Nothing is playing right now." if what != "play" else "There's nothing to continue.")
    # Carry on with what Munchi played or paused last, not with an old video of the user's own.
    fitting.sort(key=lambda p: ctx.last_player != p.name)
    async with ctx.step(f"{what.capitalize()} it"):
        for player in fitting if what == "pause" else fitting[:1]:
            tell_player(player, what.capitalize())
        ctx.player_used(fitting[0].name)
        if what in ("play", "pause"):
            await ctx.wait_until(lambda: any(p.playing for p in players()) is (what == "play"), "it to " + what, 6)
    return {"play": "Playing", "pause": "Paused", "next": "Next one", "previous": "Previous one"}[what]


@action("Undo the last setting Munchi changed.")
async def undo_last(ctx) -> str:
    what = await ctx.undo()
    return f"Put the {what} back"
