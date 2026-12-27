import asyncio
import time

import httpx
import numpy as np
import pytest

from munchi import online_ears
from munchi.config import Settings
from munchi.online_ears import OnlineEars

SOUND = np.zeros(16000, np.float32)


def ears(answer, **extra):
    made = OnlineEars(Settings({"GROQ_API_KEY": "g", "GEMINI_API_KEY": "a", **extra}, []), ["Varun"])
    made.client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return made


async def test_the_first_ear_answers():
    assert await ears(lambda _: httpx.Response(200, json={"text": " Open Daraz. "})).hear(SOUND) == "Open Daraz."


async def test_the_next_ear_helps_and_a_full_one_rests():
    asked = []

    def answer(request):
        asked.append(request.url.host)
        if "groq" in request.url.host:
            return httpx.Response(429, headers={"retry-after": "40"})
        return httpx.Response(200, json={"steps": [{"content": [{"type": "text", "text": "Open Daraz"}]}]})

    made = ears(answer)
    assert await made.hear(SOUND) == "Open Daraz" and await made.hear(SOUND) == "Open Daraz"
    assert asked == ["api.groq.com", "generativelanguage.googleapis.com", "generativelanguage.googleapis.com"]


async def test_a_slow_internet_never_holds_things_up(monkeypatch):
    monkeypatch.setattr(online_ears, "PATIENCE", 0.5)

    async def answer(_):
        await asyncio.sleep(5)

    began = time.monotonic()
    assert await ears(answer).hear(SOUND) is None and time.monotonic() - began < 0.8


@pytest.mark.parametrize("words", ["Thank you.", "you", " ", "Thanks for watching!"])
async def test_made_up_words_in_silence_are_ignored(words):
    assert await ears(lambda _: httpx.Response(200, json={"text": words})).hear(SOUND) == ""


def test_sound_stays_here_if_the_user_says_so():
    assert not ears(None, HEAR_ONLINE="no").wanted and ears(None).wanted
