# The packed Windows program: pyinstaller packaging/munchi.spec, from the laptop folder
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

here = Path(SPECPATH).parent
datas = [(str(here / "munchi/fonts"), "munchi/fonts")]
for note in ("relay.txt", "build.txt"):  # the server's address and the number of this installer
    if (here / "munchi" / note).exists():
        datas.append((str(here / "munchi" / note), "munchi"))
binaries, hidden = [], [m for m in collect_submodules("munchi") if not m.startswith("munchi.ubuntu")]
for package in ("sherpa_onnx", "winrt", "pycaw", "comtypes"):
    more = collect_all(package)
    datas, binaries, hidden = datas + more[0], binaries + more[1], hidden + more[2]

a = Analysis([str(here / "packaging/start.py")], pathex=[str(here)], datas=datas, binaries=binaries, hiddenimports=hidden, excludes=["tkinter", "gi", "pytest", "matplotlib", "PySide6.QtNetwork", "PySide6.QtQml"])
# Windows 10 and 11 have these system files themselves. A second copy only makes antivirus programs hold up the installation.
a.binaries = [b for b in a.binaries if not Path(b[0]).name.lower().startswith(("api-ms-win-", "ucrtbase"))]
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="Munchi", console=False, icon=str(here / "packaging/munchi.ico"))
COLLECT(exe, a.binaries, a.datas, name="Munchi")
