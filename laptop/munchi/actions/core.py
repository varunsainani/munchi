from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass


class Failed(Exception):
    """A task could not be finished. The text is shown to the user as it is."""


class Stopped(Exception):
    """The user said stop."""


# How an action shares the laptop with others that run at the same time.
SCREEN = "screen"  # windows, keys, settings on show: strictly one after the other
WEB = "web"        # its own page in Munchi's Chrome: side by side
QUIET = "quiet"    # nothing on the screen: at once, whatever else is going on


@dataclass(frozen=True)
class Action:
    name: str
    about: str
    params: dict[str, dict]
    required: tuple[str, ...]
    run: Callable[..., Awaitable[str]]
    uses: str = SCREEN


REGISTRY: dict[str, Action] = {}


def action(about: str, uses: str = SCREEN, /, **params: dict):
    """Registers a function. Parameters without 'optional' must be given."""

    def register(run):
        clean = {k: {a: b for a, b in v.items() if a != "optional"} for k, v in params.items()}
        needed = tuple(k for k, v in params.items() if not v.get("optional"))
        REGISTRY[run.__name__] = Action(run.__name__, about, clean, needed, run, uses)
        return run

    return register


def text(about: str, optional: bool = False) -> dict:
    return {"type": "string", "description": about, "optional": optional}


def number(about: str, optional: bool = False) -> dict:
    return {"type": "integer", "description": about, "optional": optional}


def choice(*options: str, about: str = "", optional: bool = False) -> dict:
    return {"type": "string", "enum": list(options), "description": about, "optional": optional}


def tools() -> list[dict]:
    """The action list in the form the brain understands."""
    return [
        {
            "type": "function", "name": a.name, "description": a.about,
            "parameters": {"type": "object", "properties": a.params, "required": list(a.required)},
        }
        for a in REGISTRY.values()
    ]


def check_args(name: str, args: dict) -> dict:
    """Refuses anything that is not on the list, whoever asked for it."""
    if name not in REGISTRY:
        raise Failed("I can't do that yet.")
    wanted = REGISTRY[name]
    clean = {}
    for key, value in (args or {}).items():
        rule = wanted.params.get(key)
        if rule is None or value is None or value == "":
            continue
        if rule["type"] == "integer":
            try:
                value = int(float(value))
            except (TypeError, ValueError):
                raise Failed(f"I didn't catch the {key}.") from None
        else:
            value = str(value).strip()
        if "enum" in rule and value not in rule["enum"]:
            raise Failed(f"I can't use “{value}” for {key.replace('_', ' ')}.")
        clean[key] = value
    for key in wanted.required:
        if key not in clean:
            raise Failed(f"I didn't catch the {key.replace('_', ' ')}. Say it again?")
    return clean
