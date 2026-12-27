"""The helper that looks at windows. It runs as a process of its own: python -m munchi.eyes

The libraries behind it can hang or bring a whole program down. Out here the worst that
can happen is that this helper is started again. It reads one JSON request per line and
answers with one line.
"""

from __future__ import annotations

import json
import sys

from .screen import Item

if sys.platform == "win32":
    from .windows import eyes as system
else:
    from .ubuntu import eyes as system


def serve() -> None:
    if sys.stdin is None or sys.stdout is None:  # a packed Windows program has none until it opens them itself
        sys.stdin, sys.stdout = open(0, encoding="utf-8"), open(1, "w", encoding="utf-8")
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    kept: dict[int, list[Item]] = {}
    turn = 0
    for line in sys.stdin:
        try:
            ask = json.loads(line)
            if ask["do"] == "look":
                turn += 1
                items, words = system.look(ask["pid"], ask["title"], tuple(ask["screen"]), ask.get("whole", False))
                kept[turn] = items
                kept.pop(turn - 4, None)
                answer = {"items": [[i.kind, i.name, i.box, i.value] for i in items], "text": words, "turn": turn}
            elif ask["do"] == "tab_names":
                answer = dict(zip(("names", "showing"), system.tab_names(ask["pid"], ask["title"])))
            elif ask["do"] == "tab_do":
                answer = {"ok": system.tab_do(ask["pid"], ask["title"], ask["index"], ask["what"])}
            elif ask["do"] == "tabs":
                answer = dict(zip(("tabs", "address", "buttons"), system.tabs(ask["pid"], ask["title"])))
            else:
                item = kept[ask["turn"]][ask["number"]]
                answer = {"ok": system.press(item) if ask["do"] == "press" else system.focus(item)}
        except Exception as error:  # noqa: BLE001  the other side decides what to do about it
            answer = {"error": f"{type(error).__name__}: {error}"}
        print(json.dumps(answer), flush=True)



if __name__ == "__main__":
    serve()
