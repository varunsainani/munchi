"""The way to Google: with the user's own key, or with an invite code over the server that holds the key."""

from __future__ import annotations

import re

from .config import Settings

HTTP = "https://generativelanguage.googleapis.com/v1beta/interactions"
LIVE = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
CODE = re.compile(r"MUNCHI(?:-[0-9A-Z]{4}){2}")


def tidy_code(typed: str) -> str:
    """'munchi 7k2p m9qx' is the code MUNCHI-7K2P-M9QX."""
    letters = re.sub(r"[^0-9A-Z]", "", typed.upper()).removeprefix("MUNCHI")
    return f"MUNCHI-{letters[:4]}-{letters[4:]}" if len(letters) == 8 else ""


def invited(settings: Settings) -> bool:
    """A key of one's own always comes first."""
    return not settings.has("GEMINI_API_KEY") and settings.has("RELAY_URL") and bool(CODE.fullmatch(settings.get("INVITE_CODE")))


def ready(settings: Settings) -> bool:
    return settings.has("GEMINI_API_KEY") or invited(settings)


def headers(settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.get('INVITE_CODE')}"} if invited(settings) else {"x-goog-api-key": settings.get("GEMINI_API_KEY")}


def server(settings: Settings, path: str) -> str:
    return settings.get("RELAY_URL").rstrip("/").replace("wss://", "https://").replace("ws://", "http://") + path


def http_address(settings: Settings) -> str:
    return server(settings, "/ai/interactions") if invited(settings) else HTTP


def live_address(settings: Settings) -> str:
    return settings.get("RELAY_URL").rstrip("/") + "/ai/live" if invited(settings) else LIVE


def code_problem(settings: Settings, code: str) -> tuple[str, str]:
    """Asks the server whether a code works. Gives the problem, or nothing and the name it was made for."""
    import httpx

    try:
        reply = httpx.get(server(settings, "/ai/check"), headers={"Authorization": f"Bearer {code}"}, timeout=15)
        if reply.status_code == 200:
            return "", reply.json()["name"]
    except (httpx.HTTPError, ValueError, KeyError):
        return "I couldn't reach the server to check the code. Try again in a moment.", ""
    return ("That invite code isn't valid. Check every letter, or ask for a new one." if reply.status_code == 401 else f"The server answered with code {reply.status_code}. Try again later."), ""
