"""munchi            start Munchi
munchi mic        speak through the laptop's microphone instead of the phone
munchi pair       show the QR code for the phone
munchi phone      pair a phone plugged in by USB
munchi chrome     sign in to websites in Munchi's own Chrome
munchi my-chrome  let Munchi press things in your own Chrome too
munchi contact    add someone Munchi may message
munchi key        add a key safely: gemini, groq, whatsapp, email or name
munchi invite     make a code for a friend, so they need no key: munchi invite "Zohaib"
munchi check      see what is set up
munchi ready      run this just before you present
munchi report     save a file that says what went wrong, to send to somebody
munchi try "..."  run one command without the phone"""

from __future__ import annotations

import argparse
import asyncio
import base64
import logging
import subprocess
import sys
import threading
import time
from urllib.parse import quote

from . import config, google


def main() -> None:
    if "--eyes" in sys.argv[1:]:  # the packed program starts itself as its own helper
        from .eyes import serve

        return serve()
    parser = argparse.ArgumentParser(prog="munchi", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", nargs="?", default="run", choices=["run", "mic", "pair", "phone", "chrome", "my-chrome", "contact", "key", "invite", "check", "ready", "report", "try"])
    parser.add_argument("words", nargs="*")
    parser.add_argument("--quiet", action="store_true", help="on Windows: start next to the clock, without opening the window")
    parser.add_argument("--no-bar", action="store_true", help="run without the bar on screen")
    parser.add_argument("--new-key", action="store_true", help="with pair: unpair every old phone")
    parser.add_argument("--whatsapp", default="", help="with contact: number with country code, such as 923001234567")
    parser.add_argument("--email", default="", help="with contact: email address")
    args = parser.parse_intermixed_args()
    if sys.stderr is None:  # the packed Windows program has no terminal to write to
        config.load()
        kept = config.DATA_DIR / "munchi.log"
        if kept.exists() and kept.stat().st_size > 2_000_000:
            kept.unlink()
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S", filename=kept, encoding="utf-8")
    else:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = config.load()
    {"run": lambda: run(settings, not args.no_bar, quiet=args.quiet), "mic": laptop_mic, "pair": lambda: pair(settings, args.new_key), "phone": lambda: phone(settings),
     "chrome": chrome, "my-chrome": lambda: my_chrome(args.words), "contact": lambda: contact(args), "check": lambda: check(settings), "ready": lambda: ready(settings), "key": lambda: key(args.words), "report": report_problem, "invite": lambda: invite(args.words),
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


def laptop_mic() -> None:
    from .mic import main as talk

    try:
        asyncio.run(talk())
    except KeyboardInterrupt:
        pass


APP = "pk.munchi.app"
WHY_NOT = {  # what adb says when a phone refuses the app, and what helps
    "USER_RESTRICTED": "The phone refused the app. In Developer options, turn on “Install via USB” (Xiaomi, Redmi, Poco, Vivo, Oppo and Realme have it), then try again.",
    "UPDATE_INCOMPATIBLE": "An older Munchi is on the phone. Uninstall it there, then try again.",
    "INSUFFICIENT_STORAGE": "The phone is full. Free some space, then try again.",
}


def adb(*command: str, patience: int = 30) -> str:
    from pathlib import Path

    tool = Path.home() / "Android/Sdk/platform-tools/adb"
    done = subprocess.run([str(tool) if tool.exists() else "adb", *command], capture_output=True, text=True, timeout=patience)
    if done.returncode:
        said = (done.stderr or done.stdout).strip()
        sys.exit(next((help for mark, help in WHY_NOT.items() if mark in said), said))
    return done.stdout.strip()


def the_phone() -> None:
    """Goes on only if exactly one phone is plugged in and lets this laptop in."""
    states = [line.split()[1] for line in adb("devices").splitlines()[1:] if len(line.split()) > 1]
    if not states:
        sys.exit("I can't see a phone. Plug it in with a cable that also carries data, and turn on USB debugging:\n"
                 "  Settings > About phone > tap “Build number” seven times, then Developer options > USB debugging.")
    if len(states) > 1:
        sys.exit("More than one phone is connected. Leave only yours plugged in.")
    if states[0] != "device":
        sys.exit("Unlock the phone and tap “Allow” on the question about USB debugging, then run this again.")


def install_app() -> None:
    """Puts this version of the app on the phone, unless it is there already."""
    import hashlib
    from pathlib import Path

    ours = Path(__file__).resolve().parents[2] / "Munchi.apk"
    there = adb("shell", f"pm path {APP} || true")
    if not ours.exists():
        if there:
            return
        sys.exit(f"The app isn't on the phone, and I can't find {ours}. Build it first.")
    if there and adb("shell", f"sha256sum {there.splitlines()[0].removeprefix('package:')}").split()[0] == hashlib.sha256(ours.read_bytes()).hexdigest():
        return
    print("Installing the app. If the phone asks, tap Install.")
    adb("install", "-r", str(ours), patience=180)


def phone(settings) -> None:
    the_phone()
    install_app()
    adb("reverse", f"tcp:{config.LOCAL_PORT}", f"tcp:{config.LOCAL_PORT}")
    adb("shell", f"am start -a android.intent.action.VIEW -d '{pair_link(settings)}' {APP}")
    print("The phone is paired. Unlock it, allow the microphone, and speak.")
    if settings.get("RELAY_URL"):
        print("You can pull out the cable now. It goes on over the internet.")


def chrome() -> None:
    from .browser import PROFILE, command
    from .desktop import launch

    PROFILE.mkdir(parents=True, exist_ok=True)
    launch(*command("--new-window", "https://accounts.google.com"))
    print("Sign in to what Munchi should use. You can do this while Munchi is running.")


def my_chrome(words: list[str]) -> None:
    """Chrome only describes its pages to other programs if it was started that way."""
    from pathlib import Path

    ours = Path.home() / ".local/share/applications/google-chrome.desktop"
    mark, switch = "# Changed by Munchi", "--force-renderer-accessibility"
    if words[:1] == ["undo"]:
        if ours.exists() and mark in ours.read_text():
            ours.unlink()
        print("Done. From the next start, your Chrome is as it was before.")
        return
    if ours.exists() and mark not in ours.read_text():
        sys.exit(f"You already have your own {ours}. Add {switch} after google-chrome-stable in its Exec lines.")
    theirs = Path("/usr/share/applications/google-chrome.desktop").read_text()
    ours.parent.mkdir(parents=True, exist_ok=True)
    ours.write_text(mark + "\n" + theirs.replace("/usr/bin/google-chrome-stable", f"/usr/bin/google-chrome-stable {switch}"))
    print("Done. Close all your Chrome windows and open Chrome again from its icon. Your tabs come back with Ctrl+Shift+T.")
    print("To take it back: munchi my-chrome undo")


def contact(args) -> None:
    import re

    name = " ".join(args.words).strip()
    if not name or not (args.whatsapp or args.email):
        sys.exit('Example: munchi contact "Zohaib Khan" --whatsapp 923001234567 --email zohaib@example.com')
    config.save_contact(config.Contact(name, re.sub(r"\D", "", args.whatsapp), args.email.strip()))
    print(f"Saved {name}. Restart Munchi to use it.")


KEYS = {
    "gemini": [("GEMINI_API_KEY", "Gemini key", True)],
    "groq": [("GROQ_API_KEY", "Groq key", True)],
    "code": [("INVITE_CODE", "Invite code", False)],
    "whatsapp": [("WHATSAPP_TOKEN", "WhatsApp access token", True), ("WHATSAPP_PHONE_ID", "Phone number ID", False)],
    "email": [("GMAIL_ADDRESS", "Gmail address", False), ("GMAIL_APP_PASSWORD", "16 letter app password", True)],
    "name": [("OWNER_NAME", "Your name, as it should appear in messages", False)],
}


def key_problem(name: str, value: str) -> str:
    """Asks the service itself whether the key works. Empty means it does."""
    import httpx

    if name == "INVITE_CODE":
        code = google.tidy_code(value)
        return google.code_problem(config.load(), code)[0] if code else "A code looks like MUNCHI-7K2P-M9QX."
    url, header = {
        "GEMINI_API_KEY": ("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1", {"x-goog-api-key": value}),
        "GROQ_API_KEY": ("https://api.groq.com/openai/v1/models", {"Authorization": f"Bearer {value}"}),
    }.get(name, ("", {}))
    if not url:
        return ""
    try:
        code = httpx.get(url, headers=header, timeout=20).status_code
    except httpx.HTTPError:
        return "I couldn't reach the internet to check it. Try again in a moment."
    if code in (400, 401, 403):
        return "That key was refused. Copy the whole key and try again."
    return "" if code == 200 else f"The service answered with code {code}. Try again in a moment."


def whatsapp_problem(token: str, phone_id: str) -> tuple[str, str]:
    """Asks Meta which number this is, so a mixed-up ID is noticed now and not in front of people."""
    import httpx

    from .actions.messages import GRAPH

    if not phone_id.isdigit():
        return "The Phone number ID is only digits. It is on the API Setup page, under the From number. It is not the phone number itself.", ""
    try:
        reply = httpx.get(f"{GRAPH}/{phone_id}", params={"fields": "display_phone_number,verified_name"},
                          headers={"Authorization": f"Bearer {token}"}, timeout=20)
        data = reply.json()
    except (httpx.HTTPError, ValueError):
        return "I couldn't reach Meta to check it. Try again in a moment.", ""
    if reply.status_code == 200 and data.get("display_phone_number"):
        return "", f"Meta says this is {data['display_phone_number']} ({data.get('verified_name', 'no name')}). It stays on this laptop."
    code = data.get("error", {}).get("code")
    if code == 190:
        return "Meta refused the token. It may have expired, or part of it is missing. Copy it again.", ""
    return f"Meta doesn't accept that pair (code {code}). Check that the ID is the Phone number ID, not the account ID.", ""


def key(words: list[str]) -> None:
    from getpass import getpass

    what = (words or [""])[0].lower()
    if what not in KEYS:
        sys.exit("Which one? For example: munchi key gemini   (" + ", ".join(KEYS) + ")")
    typed_in = {}
    for name, label, hidden in KEYS[what]:
        while True:
            typed = (getpass(f"{label} (it stays hidden while you paste): ") if hidden else input(f"{label}: ")).strip()
            if not typed:
                print("Nothing was changed.")
                return
            problem = key_problem(name, typed)
            if not problem:
                break
            print(problem)
        typed_in[name] = google.tidy_code(typed) if name == "INVITE_CODE" else typed
    note = "It stays on this laptop."
    if what == "whatsapp":
        problem, note = whatsapp_problem(typed_in["WHATSAPP_TOKEN"], typed_in["WHATSAPP_PHONE_ID"])
        if problem:
            sys.exit(problem)
    for name, typed in typed_in.items():
        config.save_value(name, typed)
    print("Saved.", note)


def invite(words: list[str]) -> None:
    from .invites import invite as work

    work(words)


def check(settings) -> None:
    from .hear import SPEECH

    rows = [
        ("Speech model", (config.MODELS_DIR / SPEECH).exists()),
        ("Relay address", settings.has("RELAY_URL")), ("Google key or invite code", google.ready(settings)), ("Groq backup key", settings.has("GROQ_API_KEY")),
        ("WhatsApp", settings.has("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID")), ("Email", settings.has("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD")),
        (f"Contacts ({len(settings.contacts)})", bool(settings.contacts))]
    for name, ok in rows:
        print(f"  {'ready  ' if ok else 'not yet'}  {name}")
    print("\nSettings:", config.settings_path())


def ready(settings) -> None:
    from .ready import report

    sys.exit(0 if asyncio.run(report(settings)) else 1)


def report_problem() -> None:
    from .report import save

    print(f"Saved: {save()}\nRead it before you send it to somebody. Messages, addresses and keys are left out.")


def guard() -> None:
    """Stays outside and brings Munchi back if something kills it. In front of people that matters more than anything."""
    import os
    import signal

    child, stopping = None, []

    def stop(*_):
        stopping.append(True)
        if child and child.poll() is None:
            child.terminate()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    while True:
        began = time.monotonic()
        itself = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-X", "faulthandler", "-m", "munchi"]
        child = subprocess.Popen([*itself, *sys.argv[1:]], env={**os.environ, "MUNCHI_GUARDED": "1"})
        code = child.wait()
        crashed = code < 0 or code > 0x7FFFFFFF  # Windows gives the big numbers when it kills a program
        if stopping or not crashed:
            sys.exit(max(code, 0))
        logging.error("Munchi was killed (signal %s). Bringing it back.", -code)
        time.sleep(0.3 if time.monotonic() - began > 10 else 3)


def no_crash_files() -> None:
    """A crash report would hold a copy of the memory, with the keys in it, and Ubuntu offers to send those away."""
    import ctypes

    if sys.platform == "win32":
        ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002)  # no crash window and no report
    else:
        ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE


def run(settings, with_bar: bool, one: str = "", quiet: bool = False) -> None:
    import os

    no_crash_files()

    if not one and not os.environ.get("MUNCHI_GUARDED"):
        return guard()
    show, bar = (lambda event: None), None
    if with_bar:
        from . import fonts

        fonts.load()
        from .bar import Bar

        bar = Bar()
        show = bar.post
        if sys.platform == "win32" and not one:
            from .windows.home import Home

            home = Home(settings, lambda: pair_link(settings), bar.leave)
            show = lambda event: (bar.post(event), home.tell(event))  # noqa: E731
            if not quiet or not google.ready(settings):
                home.bring()

    async def work():
        if one:
            ok = await _once(settings, show, one)
            if bar:
                await asyncio.sleep(6)
                bar.leave()
            return ok
        from .app import Munchi

        await Munchi(settings, show).run()

    if not bar:
        sys.exit(0 if asyncio.run(work()) in (None, True) else 1)

    result = {}

    def background():
        try:
            for attempt in range(1 if one else 20):
                try:
                    result["ok"] = asyncio.run(work())
                    break
                except Exception:  # noqa: BLE001  whatever happens in front of people, come back
                    logging.exception("Munchi stumbled and is starting again")
                    result["ok"] = False
                    time.sleep(min(attempt + 1, 5))
        finally:
            bar.leave()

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
    return await runner.begin(words)


if __name__ == "__main__":
    main()
