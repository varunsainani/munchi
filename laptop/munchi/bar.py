"""The floating bar of the system Munchi runs on."""

import sys

if sys.platform == "win32":
    from .windows.bar import Bar  # noqa: F401
else:
    from .ubuntu.bar import Bar  # noqa: F401
