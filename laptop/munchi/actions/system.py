"""Laptop settings: theme, sound, brightness, Wi-Fi and so on."""

from __future__ import annotations

import random
from datetime import datetime
from pathlib import Path

from .. import host
from ..host import ACCENTS, PAGES, SWITCHES, Player, brightness_now, players, tell_player, volume_now  # noqa: F401
from .core import QUIET, Failed, action, choice, number, text

@action(
    "Change the desktop theme between dark and light. Opens Settings so people can see it change.",
    mode=choice("dark", "light", "switch", about="'switch' changes to the opposite of the current theme"),
)
async def set_theme(ctx, mode: str) -> str:
    dark = not host.is_dark() if mode == "switch" else mode == "dark"
    async with ctx.step("Open Settings"):
        await ctx.show_settings(host.PAGES["appearance"])
    async with ctx.step(f"Switch to {'dark' if dark else 'light'}"):
        ctx.can_undo("theme", accepted(host.set_dark, dark))
    return f"Your desktop is {'dark' if dark else 'light'} now"


def accepted(change, *what):
    """Makes a change and gives back the way to undo it."""
    try:
        return change(*what)
    except RuntimeError as error:
        raise Failed(str(error) or "The laptop didn't accept that setting.") from None


@action("Change the accent colour of the desktop.", colour=choice(*ACCENTS))
async def set_accent(ctx, colour: str) -> str:
    async with ctx.step("Open Settings"):
        await ctx.show_settings(host.PAGES["appearance"])
    async with ctx.step(f"Change the accent to {colour}"):
        ctx.can_undo("accent colour", accepted(host.set_accent, colour))
    return f"The accent colour is {colour} now"


@action("Change the wallpaper: puts a new background picture on the desktop straight away.", about=text("words to look for in the picture name", optional=True))
async def change_wallpaper(ctx, about: str = "") -> str:
    pictures = host.wallpapers()
    choices = [p for p in pictures if about and any(w in p.stem.lower() for w in about.lower().split())] or pictures
    if not choices:
        raise Failed("I couldn't find another wallpaper.")
    async with ctx.step("Show the desktop"):
        ctx.desktop.show_desktop()
    async with ctx.step("Change the wallpaper"):
        ctx.can_undo("wallpaper", accepted(host.set_wallpaper, random.choice(choices)))
    return "New wallpaper is up"


@action(
    "Set, raise, lower, mute or unmute the sound.", QUIET,
    change=choice("set", "up", "down", "mute", "unmute"),
    percent=number("the level for 'set', or how much to go up or down", optional=True),
)
async def set_volume(ctx, change: str, percent: int | None = None) -> str:
    try:
        level, muted = volume_now()
    except RuntimeError as error:
        raise Failed(str(error)) from None
    if change == "set" and percent is None:
        raise Failed("What volume should I set?")
    async with ctx.step("Change the volume"):
        if change in ("mute", "unmute"):
            host.set_mute(change == "mute")
        else:
            step = percent or 10
            new = {"set": percent, "up": level + step, "down": level - step}[change]
            new = max(0, min(100, new))
            host.set_mute(False)
            host.set_level(new)
    ctx.can_undo("volume", lambda: (host.set_level(level), host.set_mute(muted)))
    now, silent = volume_now()
    return "Sound is off" if silent else f"Volume is {now}%"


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
        host.set_light(new)
    ctx.can_undo("brightness", lambda: host.set_light(level))
    return f"Brightness is {brightness_now()}%"


@action(
    "Turn Wi-Fi, Bluetooth, do not disturb or night light on or off. To silence or turn off notifications, turn do_not_disturb ON.", QUIET,
    what=choice(*SWITCHES), state=choice("on", "off", about="for do_not_disturb: 'on' hides notifications, 'off' lets them through"),
)
async def switch(ctx, what: str, state: str) -> str:
    on = state == "on"
    name = {"wifi": "Wi-Fi", "bluetooth": "Bluetooth", "do_not_disturb": "Do not disturb", "night_light": "Night light"}[what]
    if what == "wifi" and not on and ctx.link_via == "internet":
        raise Failed("Turning Wi-Fi off would cut us off. Plug in the USB cable first.")

    async with ctx.step(f"Turn {name} {state}"):
        accepted(host.flip, what, on)
    ctx.can_undo(name, lambda: host.flip(what, not on))
    return f"{name} is {state}"


@action("Open the Settings app, on a certain page if one was named.", page=choice(*PAGES, optional=True))
async def open_settings(ctx, page: str = "main") -> str:
    async with ctx.step("Open Settings"):
        await ctx.show_settings(PAGES[page])
    return "Settings is open" + (f" on the {page} page" if page != "main" else "")


@action("Lock the screen.")
async def lock_screen(ctx) -> str:
    async with ctx.step("Lock the screen"):
        host.lock()
    return "Screen is locked"


@action("Take a picture of the whole screen.")
async def take_screenshot(ctx) -> str:
    folder = Path.home() / "Pictures/Screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"Munchi {datetime.now():%Y-%m-%d %H-%M-%S}.png"
    async with ctx.step("Take a screenshot"):
        host.save_picture(target, ctx.desktop)
    return "Screenshot saved in Pictures"


@action("Tell the time, the date or the battery level.", QUIET, what=choice("time", "date", "battery"))
async def tell(ctx, what: str) -> str:
    now = datetime.now()
    if what == "time":
        return f"It's {now:%I:%M %p}".replace("It's 0", "It's ")
    if what == "date":
        return f"It's {now:%A, %d %B %Y}"
    if state := host.battery():
        level, charging, full = state
        return "Battery is full" if full else f"Battery is at {level}% and {'charging' if charging else 'not charging'}"
    raise Failed("I can't find a battery on this laptop.")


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
