"""munchi            start Munchi
munchi pair       show the QR code for the phone
munchi phone      pair a phone plugged in by USB
munchi chrome     sign in to websites in Munchi's own Chrome
munchi contact    add someone Munchi may message
munchi check      see what is set up
munchi try "..."  run one command without the phone"""

from __future__ import annotations

import argparse
import asyncio
import base64
import logging
import subprocess
import sys
import threading
from urllib.parse import quote

from . import config


def main() -> None:
    parser = argparse.ArgumentParser(prog="munchi", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", nargs="?", default="run", choices=["run", "pair", "phone", "chrome", "contact", "check", "try"])
    parser.add_argument("words", nargs="*")
    parser.add_argument("--no-bar", action="store_true", help="run without the bar on screen")
    parser.add_argument("--new-key", action="store_true", help="with pair: unpair every old phone")
    parser.add_argument("--whatsapp", default="", help="with contact: number with country code, such as 923001234567")
    parser.add_argument("--email", default="", help="with contact: email address")
    args = parser.parse_intermixed_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = config.load()
    {"run": lambda: run(settings, not args.no_bar), "pair": lambda: pair(settings, args.new_key), "phone": lambda: phone(settings),
     "chrome": chrome, "contact": lambda: contact(args), "check": lambda: check(settings),
     "try": lambda: run(settings, not args.no_bar, " ".join(args.words))}[args.what]()


def pair_link(settings) -> str:
    key = base64.urlsafe_b64encode(config.pairing_key()).decode().rstrip("=")
    return f"munchi://pair?k={key}&r={quote(settings.get('RELAY_URL'), safe='')}"


def pair(settings, new_key: bool) -> None:
    import qrcode

    if new_key:
        config.pairing_key(renew=True)
    if not settings.get("RELAY_URL"):
        print("No relay address is set yet, so this code only works over USB. Add RELAY_URL to", config.settings_path())
    code = qrcode.QRCode(border=2)
    code.add_data(pair_link(settings))
    code.print_ascii(invert=True)
    print("Open Munchi on the phone and scan this. Don't share it: it gives control of this laptop.")


def adb(*command: str) -> str:
    from pathlib import Path

    tool = Path.home() / "Android/Sdk/platform-tools/adb"
    done = subprocess.run([str(tool) if tool.exists() else "adb", *command], capture_output=True, text=True, timeout=30)
    if done.returncode:
        sys.exit((done.stderr or done.stdout).strip())
    return done.stdout.strip()


def phone(settings) -> None:
    adb("reverse", f"tcp:{config.LOCAL_PORT}", f"tcp:{config.LOCAL_PORT}")
    adb("shell", f"am start -a android.intent.action.VIEW -d '{pair_link(settings)}' pk.munchi.app")
    print("The phone is paired and the USB path is open.")


def chrome() -> None:
    from .browser import PROFILE

    PROFILE.mkdir(parents=True, exist_ok=True)
    print("Sign in to what Munchi should use, then close that Chrome window.")
    subprocess.run(["google-chrome", f"--user-data-dir={PROFILE}", "--no-first-run", "https://accounts.google.com"], capture_output=True)


def contact(args) -> None:
    import re

    name = " ".join(args.words).strip()
    if not name or not (args.whatsapp or args.email):
        sys.exit('Example: munchi contact "Rafay Khan" --whatsapp 923001234567 --email rafay@example.com')
    config.save_contact(config.Contact(name, re.sub(r"\D", "", args.whatsapp), args.email.strip()))
    print(f"Saved {name}. Restart Munchi to use it.")


def check(settings) -> None:
    from .hear import CLEANER, SPEAKER, SPEECH

    rows = [
        ("Speech model", (config.MODELS_DIR / SPEECH).exists()), ("Voice check model", (config.MODELS_DIR / SPEAKER).exists()),
        ("Voice cleaning model", (config.MODELS_DIR / CLEANER).exists()), ("Your voice learned", (config.CONFIG_DIR / "voiceprint.npz").exists()),
        ("Relay address", settings.has("RELAY_URL")), ("Gemini key", settings.has("GEMINI_API_KEY")), ("Groq backup key", settings.has("GROQ_API_KEY")),
        ("WhatsApp", settings.has("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID")), ("Email", settings.has("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD")),
        (f"Contacts ({len(settings.contacts)})", bool(settings.contacts))]
    for name, ok in rows:
        print(f"  {'ready  ' if ok else 'not yet'}  {name}")
    print("\nSettings:", config.settings_path())


def run(settings, with_bar: bool, one: str = "") -> None:
    show, bar = (lambda event: None), None
    if with_bar:
        from . import fonts

        fonts.load()
        from .bar import Bar

        bar = Bar()
        show = bar.post

    async def work():
        if one:
            ok = await _once(settings, show, one)
            if bar:
                await asyncio.sleep(6)
                bar.quit()
            return ok
        from .app import Munchi

        await Munchi(settings, show).run()

    if not bar:
        sys.exit(0 if asyncio.run(work()) in (None, True) else 1)

    result = {}

    def background():
        try:
            result["ok"] = asyncio.run(work())
        except Exception:
            logging.exception("Munchi stopped")
            result["ok"] = False
        finally:
            from gi.repository import GLib

            GLib.idle_add(bar.quit)

    bar.on_ready = lambda: threading.Thread(target=background, daemon=True).start()
    import signal

    signal.signal(signal.SIGINT, signal.SIG_DFL)
    bar.run([])
    sys.exit(0 if result.get("ok") in (None, True) else 1)


async def _once(settings, show, words: str) -> bool:
    from .browser import Browser
    from .desktop import Desktop
    from .runner import Runner
    from .store import Store

    def emit(event):
        show(event)
        if event["t"] in ("step", "result", "note", "ask"):
            print({k: v for k, v in event.items() if k != "t"}, flush=True)

    browser = Browser()
    runner = Runner(settings, Store(config.DATA_DIR / "munchi.db"), Desktop(), browser, emit)
    ok = await runner.begin(words)
    await browser.close()
    return ok


if __name__ == "__main__":
    main()
