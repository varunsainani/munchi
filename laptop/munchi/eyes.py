"""The helper that looks at windows, as a process of its own: python -m munchi.eyes"""

import sys

if sys.platform == "win32":
    from .windows.eyes import serve
else:
    from .ubuntu.eyes import serve

if __name__ == "__main__":
    serve()
