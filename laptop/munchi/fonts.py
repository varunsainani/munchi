"""Lets Munchi use its own fonts without installing them on the laptop."""

import ctypes
import ctypes.util
import sys
from pathlib import Path


def load() -> None:
    if sys.platform == "win32":
        return  # the bar there loads them itself
    fontconfig = ctypes.CDLL(ctypes.util.find_library("fontconfig"))
    fontconfig.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    for font in (Path(__file__).parent / "fonts").glob("*.ttf"):
        if not fontconfig.FcConfigAppFontAddFile(None, str(font).encode()):
            raise RuntimeError(f"{font.name} could not be loaded")
