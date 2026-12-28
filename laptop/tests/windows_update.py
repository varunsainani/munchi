"""An older installed Munchi updates itself from the website: windows_update.py <Munchi.exe> <its version> <folder for pictures>. Run by GitHub."""

import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
program, older, pictures = sys.argv[1], sys.argv[2], Path(sys.argv[3])
pictures.mkdir(exist_ok=True)

from munchi import config, host, screen, update  # noqa: E402
from munchi.desktop import Desktop  # noqa: E402

desk, log = Desktop(), config.DATA_DIR / "munchi.log"
newest = update.httpx.get(f"{update.SITE}/version.json", timeout=20).json()["version"]


def wait(check, what, seconds):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if found := check():
            return found
        time.sleep(0.3)
    host.save_picture(pictures / "stuck.png", desk)
    print(f"NO  waited for {what}\nwindows: {[w.title for w in desk.windows()]}\n{log.read_text('utf-8', 'replace')[-2500:] if log.exists() else 'no log'}")
    os.system("taskkill /im Munchi.exe /f >nul 2>&1")
    sys.exit(1)


def home():
    return next((w for w in desk.windows() if w.title == "Munchi" and "munchi" in w.app), None)


def button(words):
    window = home()
    return next((item for item in screen.look(window.pid, window.title, desk.size())[0] if words in item.name), None) if window else None


def press(words, seconds=40):
    item = wait(lambda: button(words), f"the button “{words}”", seconds)
    if not screen.press(item):
        x, y, wide, high = item.box
        desk.click(x + wide // 2, y + high // 2)


print(f"installed {older}, on the website {newest}")
assert update.number(newest) > update.number(older), "the website has nothing newer"
config.load()
config.save_value("OWNER_NAME", "Test guest")
paired = config.pairing_key()
subprocess.Popen([program])
wait(lambda: log.exists() and f"ready: Munchi {older}" in log.read_text("utf-8", "replace"), "the older version", 60)
wait(lambda: button(f"Update to version {newest}"), "the offer", 40)
host.save_picture(pictures / "1 offer.png", desk)
print(f"ok  it offers version {newest} by itself")
began = time.monotonic()
press(f"Update to version {newest}")
time.sleep(2.5)
host.save_picture(pictures / "2 on its way.png", desk)
wait(lambda: f"ready: Munchi {newest}" in log.read_text("utf-8", "replace"), "the new version to come back", 180)
print(f"ok  back as version {newest} after {time.monotonic() - began:.0f} s")
time.sleep(3)
settings = config.load()
same = config.pairing_key() == paired and settings.get("OWNER_NAME") == "Test guest"
print("ok  the pairing and the settings are the same" if same else "NO  the pairing or the settings changed")
press("Look for a new one")
time.sleep(4)
host.save_picture(pictures / "3 afterwards.png", desk)
window = home()
words = screen.look(window.pid, window.title, desk.size(), True)[1]
told = "You have the newest version" in words and not button("Update to version")
print("ok  it says that this is the newest" if told else f"NO  it says: {words[:600]}")
left = [file.name for file in update.folder().iterdir()]
print("ok  nothing is left over" if not left else f"NO  left over: {left}")
os.system("taskkill /im Munchi.exe /f >nul 2>&1")
sys.exit(0 if same and told and not left else 1)
