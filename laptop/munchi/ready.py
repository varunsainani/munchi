"""The check to run a few minutes before presenting. Every line says what to do if it is not fine."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import time
from pathlib import Path

import httpx

from . import config
from .actions import tools
from .actions.system import get, volume_now
from .brain import RULES, Brain
from .desktop import Desktop, run

GOOD, WEAK, BAD = "\033[32m ok \033[0m", "\033[33mlook\033[0m", "\033[31m fix\033[0m"


async def report(settings) -> bool:
    rows: list[tuple[str, str, str]] = []

    def add(state: str, what: str, advice: str = "") -> None:
        rows.append((state, what, advice))
        print(f" [{state}] {what}" + (f"\n        {advice}" if advice and state != GOOD else ""), flush=True)

    print("\nThe laptop")
    x11 = os.environ.get("XDG_SESSION_TYPE", "x11") == "x11"
    add(GOOD if x11 else BAD, "Desktop session", "Log out and choose “Ubuntu on Xorg” on the login screen.")
    from .hear import CLEANER, SPEAKER, SPEECH

    models = all((config.MODELS_DIR / m).exists() for m in (SPEECH, SPEAKER, CLEANER))
    add(GOOD if models else BAD, "Speech models", "Run ./setup.sh again.")
    learned = (config.CONFIG_DIR / "voiceprint.npz").exists()
    add(GOOD if learned else WEAK, "Your voice is learned" if learned else "Your voice is not learned, so anyone can give commands", "In the app: Teach Munchi your voice.")
    for supply in Path("/sys/class/power_supply").glob("BAT*"):
        level, state = int((supply / "capacity").read_text()), (supply / "status").read_text().strip()
        plugged = state != "Discharging"
        add(GOOD if plugged or level > 60 else BAD, f"Battery {level}%" + (", plugged in" if plugged else ""), "Plug in the charger.")
        break
    level, muted = volume_now()
    add(GOOD if not muted and level >= 20 else WEAK, "Sound is off" if muted else f"Sound at {level}%", "Turn the sound up if you want to play music.")
    hidden = get("org.gnome.desktop.notifications", "show-banners") == "false"
    add(GOOD if hidden else WEAK, "Notifications are hidden" if hidden else "Private notifications can pop up on the projector", "Say “turn off my notifications”.")
    screens = Desktop().monitors()
    add(GOOD, f"{len(screens)} screen{'s' if len(screens) > 1 else ''}: " + ", ".join(f"{w}x{h}" for _, _, w, h in screens))
    free = shutil.disk_usage(Path.home()).free / 1e9
    add(GOOD if free > 3 else BAD, f"{free:.0f} GB free disk space", "Free some space.")
    memory = int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text())[1]) / 1e6
    add(GOOD if memory > 3 else WEAK, f"{memory:.1f} GB free memory", "Close browser tabs you don't need.")
    busy = [line.split(None, 2) for line in run("ps", "-eo", "pcpu,etimes,comm", "--sort=-pcpu", "--no-headers").splitlines()[:4]]
    hogs = [name for cpu, age, name in busy if float(cpu) > 85 and int(age) > 120]
    add(GOOD if not hogs else WEAK, "Nothing else is using the processor" if not hogs else f"{hogs[0]} is using a whole processor core", "Close it, and Munchi will be faster.")

    print("\nThe internet")
    async with httpx.AsyncClient(timeout=12) as client:
        waits, lost = [], 0
        for _ in range(6):
            began = time.monotonic()
            try:
                await client.head("https://www.google.com/generate_204")
                waits.append((time.monotonic() - began) * 1000)
            except httpx.HTTPError:
                lost += 1
        middle = sorted(waits)[len(waits) // 2] if waits else 0
        add(BAD if not waits else WEAK if lost or max(waits) > 1500 else GOOD, "No internet" if not waits else f"Internet answers in {middle:.0f} ms" + (f", but {lost} of 6 tries failed" if lost else ""),
            "Move closer to the Wi-Fi, or share the phone's internet by cable.")
        relay = settings.get("RELAY_URL")
        if relay:
            try:
                fine = (await client.get(relay.replace("wss://", "https://"))).status_code == 200
            except httpx.HTTPError:
                fine = False
            add(GOOD if fine else BAD, "Relay between phone and laptop", "Use the USB cable: munchi phone")
        else:
            add(WEAK, "No relay is set, so the phone needs the USB cable")

    print("\nThe brains")
    brain = Brain(settings)
    ask = "Now: Monday. Contacts: none.\n\nThe laptop heard: what is the capital of Pakistan"
    working = 0
    seen = set()
    for name, one in brain._brains():
        if name in seen:
            continue
        seen.add(name)
        began = time.monotonic()
        try:
            calls = await asyncio.wait_for(one(ask, RULES, tools(), None), 12)
            took = time.monotonic() - began
            working += bool(calls)
            add(GOOD if calls and took < 6 else WEAK, f"{name} answered in {took:.1f} s", "It is slow right now. The others help out.")
        except Exception as error:  # noqa: BLE001  every kind of trouble is worth showing here
            add(WEAK, f"{name} isn't answering ({str(error) or type(error).__name__})", "Free models are sometimes busy. Common commands still work.")
    if not working:
        add(BAD, "No brain is answering", "Only the instant commands will work. Check the internet and the keys.")

    bad = [what for state, what, _ in rows if state == BAD]
    print(f"\n{'Ready to present.' if not bad else 'Not ready yet: ' + '; '.join(bad)}\n")
    return not bad
