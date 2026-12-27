"""What the system Munchi runs on can do: sound, brightness, theme, apps, media and so on."""

import sys

if sys.platform == "win32":
    from .windows.host import *  # noqa: F401, F403
else:
    from .ubuntu.host import *  # noqa: F401, F403
