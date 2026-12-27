"""Windows, keys, mouse and clipboard of the system Munchi runs on."""

import sys

if sys.platform == "win32":
    from .windows.desktop import Desktop, Window, clean_env, launch, run  # noqa: F401
else:
    from .ubuntu.desktop import Desktop, Window, clean_env, launch, run  # noqa: F401
