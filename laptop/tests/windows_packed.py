"""Starts the packed program the way a new user does, and speaks to it like a phone. Run by GitHub after the installer was built."""

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
program, pictures = sys.argv[1], Path(sys.argv[2])
pictures.mkdir(exist_ok=True)

from munchi import config, host  # noqa: E402
from munchi.desktop import Desktop  # noqa: E402
from phone import Phone  # noqa: E402

desk, log = Desktop(), config.DATA_DIR / "munchi.log"


async def main() -> int:
    subprocess.Popen([program])
    until = time.monotonic() + 60
    while not (log.exists() and "ready" in log.read_text("utf-8", "replace").replace("USB path ready", "")):
        if time.monotonic() > until:
            print("it did not get ready:\n", log.read_text("utf-8", "replace")[-3000:] if log.exists() else "no log at all")
            return 1
        await asyncio.sleep(0.5)
    print(f"ready after {60 - (until - time.monotonic()):.1f} s; windows: {[w.title for w in desk.windows()]}")
    await asyncio.sleep(2)
    host.save_picture(pictures / "packed 0.png", desk)
    wrong = 0
    front = lambda: (a.title if (a := desk.active()) else "")  # noqa: E731
    # Office is imitated by office_lookalikes.ps1. Behind each sentence: what has to be in front afterwards.
    opens = {"open the calculator": "calculator", "open notepad": "notepad", "open word": "document1 - word", "open a new word document": "document1 - word", "open microsoft powerpoint": "presentation1 - powerpoint",
             "open excel": "excel", "open a new excel window": "book1 - excel", "open paint": "paint"}
    async with Phone(config.pairing_key(), "ws://127.0.0.1:8737") as phone:
        await asyncio.wait_for(phone.ready.wait(), 10)
        for n, words in enumerate(("what is 25 times 16", *opens, "open wikipedia and look for Lahore", "open github in another tab", "go back to the wikipedia tab", "close the github tab", "close everything you opened"), 1):
            before, began = len(phone.inbox), time.monotonic()
            await phone.text(words)
            result = None
            while time.monotonic() - began < 45 and not result:
                await asyncio.sleep(0.1)
                result = next((m for m in phone.inbox[before:] if m["t"] in ("result", "ask")), None)
            took = time.monotonic() - began
            await asyncio.sleep(0.4)
            ok = bool(result and result.get("ok")) and opens.get(words, "") in front().lower()
            wrong += not ok
            print("ok " if ok else "NO ", f"{words} -> {(result or {}).get('text') or result} ({took:.1f}s){f', in front: {front()}' if words in opens else ''}", flush=True)
            host.save_picture(pictures / f"packed {n}.png", desk)
    print("--- the end of its log ---\n" + log.read_text("utf-8", "replace")[-1500:])
    return wrong


code = asyncio.run(main())
os.system("taskkill /im Munchi.exe /f >nul 2>&1")
sys.exit(code)
