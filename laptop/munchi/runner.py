"""Carries out tasks one step at a time.

When something is not right there are only three outcomes: wait, ask, or stop and
say why. Munchi never guesses and never sends anything twice.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import math
import time
from collections import deque
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

import httpx

from .actions import REGISTRY, Failed, Stopped, check_args
from .brain import Brain
from .config import Settings
from .rules import Unsure, read, tidy
from .store import Store

log = logging.getLogger("munchi.runner")

Emit = Callable[[dict], None]
ASK_SECONDS = 45
UNDO_LIMIT = 10
TRY_AGAIN = {"try again", "do it again", "again", "retry", "once more", "one more time", "repeat that", "repeat"}
STOP_WORDS = {"stop", "cancel", "stop it", "cancel it", "cancel that", "never mind", "nevermind", "leave it", "stop that"}


class Context:
    """What an action may use while it runs."""

    whatsapp_base = ""

    def __init__(self, runner: Runner):
        self._runner = runner
        self.settings, self.store = runner.settings, runner.store
        self.desktop, self.browser = runner.desktop, runner.browser
        self._changes = None

    @property
    def link_via(self) -> str:
        return self._runner.link_via()

    @asynccontextmanager
    async def step(self, words: str):
        number = next(self._runner.step_numbers)
        self._runner.emit({"t": "step", "n": number, "text": words, "state": "run"})
        try:
            await asyncio.sleep(0)
            yield
        except BaseException:
            self._runner.emit({"t": "step", "n": number, "text": words, "state": "fail"})
            raise
        self._runner.emit({"t": "step", "n": number, "text": words, "state": "ok"})

    def note(self, words: str) -> None:
        self._runner.emit({"t": "note", "text": words})

    def card(self, app: str, to: str, message: str, state: str, subject: str = "") -> None:
        self._runner.emit({"t": "card", "app": app, "to": to, "message": message, "state": state, "subject": subject})

    def table(self, title: str, rows: list[tuple[str, str]]) -> None:
        self._runner.emit({"t": "table", "title": title, "rows": [list(row) for row in rows]})

    async def ask(self, question: str, options: list[str]) -> int:
        return await self._runner.ask(question, options)

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)

    async def guard(self, job: Awaitable):
        return await job

    async def wait_until(self, check: Callable[[], object], what: str, seconds: float = 60) -> None:
        """Waits for something to really be true, instead of waiting a fixed time."""
        began, told = time.monotonic(), False
        while not check():
            waited = time.monotonic() - began
            if waited > seconds:
                raise Failed(f"I waited for {what}, but it didn't happen.")
            if waited > 6 and not told:
                told = True
                self.note(f"Still waiting for {what}")
            await asyncio.sleep(0.12)

    async def settle(self, window: int, what: str, seconds: float = 20) -> None:
        """Waits until an app really answers, not just until its window is visible."""
        until, calm = time.monotonic() + seconds, 0
        while calm < 3:
            if time.monotonic() > until:
                raise Failed(f"{what} opened, but it isn't answering.")
            began = time.monotonic()
            answered = await asyncio.to_thread(self.desktop.answers, window)
            calm = calm + 1 if answered and time.monotonic() - began < 0.1 else 0
            await asyncio.sleep(0.12)

    async def send_once(self, send: Callable[[], Awaitable]):
        """Retries only when it is certain that nothing was sent."""
        for attempt in range(3):
            job = asyncio.ensure_future(send())
            try:
                # Stopping now can't unsend it, so let the answer arrive and report the truth.
                return await asyncio.shield(job)
            except asyncio.CancelledError:
                await asyncio.wait([job], timeout=20)
                raise
            except (httpx.ConnectError, httpx.ConnectTimeout, ConnectionRefusedError, OSError) as error:
                if not _never_left(error):
                    raise Failed("The internet dropped while sending, so I'm not sure it went. Check before you send it again.") from error
                if attempt == 2:
                    raise Failed("There's no internet, so nothing was sent. Say “try again” in a moment.") from error
                self.note("No internet yet. Trying again")
                await asyncio.sleep(2 + attempt * 3)
            except httpx.HTTPError as error:
                raise Failed("The internet dropped while sending, so I'm not sure it went. Check before you send it again.") from error

    def can_undo(self, what: str, back: Callable[[], object]) -> None:
        self._runner.changes.append((what, back))

    async def undo(self) -> str:
        if not self._runner.changes:
            raise Failed("There's nothing to put back.")
        what, back = self._runner.changes.pop()
        async with self.step(f"Put the {what} back"):
            await asyncio.to_thread(back)
        return what

    async def show_settings(self, page: str) -> None:
        from .desktop import launch

        launch("gnome-control-center", *([page] if page else []))
        opened = lambda: [w for w in self.desktop.windows() if "gnome-control-center" in w.app]  # noqa: E731
        await self.wait_until(opened, "Settings to open", 30)
        self.desktop.activate(opened()[0].id)
        await asyncio.sleep(0.5)  # give people time to see it before it changes


def _never_left(error: Exception) -> bool:
    if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout, ConnectionRefusedError)):
        return True
    import socket
    import errno

    return isinstance(error, socket.gaierror) or getattr(error, "errno", None) in (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN)


class Runner:
    def __init__(self, settings: Settings, store: Store, desktop, browser, emit: Emit, brain: Brain | None = None, link_via=lambda: ""):
        self.settings, self.store, self.desktop, self.browser = settings, store, desktop, browser
        self.emit, self.link_via = emit, link_via
        self.brain = brain or Brain(settings)
        self.changes: deque = deque(maxlen=UNDO_LIMIT)
        self.step_numbers = itertools.count(1)
        self._job: asyncio.Task | None = None
        self._question: tuple[int, list[str], asyncio.Future, str] | None = None
        self._question_ids = itertools.count(1)
        self._last: tuple[str, object] | None = None

    @property
    def busy(self) -> bool:
        return bool(self._job and not self._job.done())

    @property
    def asking(self) -> bool:
        return self._question is not None

    # Entry points

    def begin(self, words: str, audio=None) -> asyncio.Task | None:
        """Starts a spoken command, or uses it to answer the open question."""
        said = tidy(words).lower()
        if said in STOP_WORDS:
            self.stop()
            return None
        if self._question:
            self.answer_by_voice(words)
            return None
        if self.busy:
            self.emit({"t": "note", "text": "One moment. I'm still on the last one"})
            return None
        self._job = asyncio.create_task(self._work(words, audio))
        return self._job

    def stop(self, why: str = "Stopped") -> bool:
        if not self.busy:
            return False
        self._why_stopped = why
        self._job.cancel()
        return True

    # Questions

    async def ask(self, question: str, options: list[str]) -> int:
        number, answer = next(self._question_ids), asyncio.get_running_loop().create_future()
        self._question = (number, options, answer, question)
        self.emit({"t": "ask", "id": number, "q": question, "options": options})
        try:
            return await asyncio.wait_for(answer, ASK_SECONDS)
        except asyncio.TimeoutError:
            raise Failed("I didn't get an answer, so I left it.") from None
        finally:
            self._question = None
            self.emit({"t": "ask_done", "id": number})

    def answer(self, number: int, picked: int) -> None:
        if self._question and self._question[0] == number and 0 <= picked < len(self._question[1]) and not self._question[2].done():
            self._question[2].set_result(picked)

    def answer_by_voice(self, words: str) -> None:
        number, options, _, question = self._question
        picked = which_option(words, options)
        if picked is None:
            self.emit({"t": "ask", "id": number, "q": question, "options": options})
            self.emit({"t": "note", "text": "Tap one, or say its number"})
        else:
            self.answer(number, picked)

    # The work

    async def _plan(self, words: str, audio) -> list[tuple[str, dict]]:
        if tidy(words).lower() in TRY_AGAIN:
            if not self._last:
                raise Failed("There's nothing to try again.")
            return self._last[1]
        found = read(words, [n for c in self.settings.contacts for n in (c.name, *c.also)])
        if isinstance(found, Unsure):
            return found.options[await self.ask(found.question, [label for label, _ in found.options])][1]
        return found or await self.brain.think(words, audio)

    async def _work(self, words: str, audio) -> bool:
        began = time.monotonic()
        self._why_stopped = "Stopped"
        self.emit({"t": "state", "s": "thinking", "heard": words})
        ok, result, name, args = False, "", "", {}
        try:
            calls = await self._plan(words, audio)
            self._last = (words, calls)
            self.emit({"t": "state", "s": "working", "heard": words})
            results = []
            for name, raw in calls:
                args = check_args(name, raw)
                result = await REGISTRY[name].run(Context(self), **args)
                results.append(result)
                self.store.remember(words, name, args, True, result)
            ok, result = True, ". ".join(results)
        except asyncio.CancelledError:
            result = self._why_stopped
        except (Failed, Stopped) as error:
            result = str(error)
        except Exception:
            log.exception("%s broke", name or "planning")
            result = "Something went wrong, so I stopped."
        if not ok:
            self.store.remember(words, name, args, False, result)
        self.emit({"t": "result", "ok": ok, "text": result, "secs": math.ceil((time.monotonic() - began) * 10) / 10})
        return ok


ORDINALS = {"first": 0, "1st": 0, "one": 0, "second": 1, "2nd": 1, "two": 1, "third": 2, "3rd": 2, "three": 2,
            "fourth": 3, "4th": 3, "four": 3, "fifth": 4, "5th": 4, "five": 4}


def which_option(words: str, options: list[str]) -> int | None:
    from .words import likeness

    said = tidy(words).lower()
    if said.startswith(("yes", "yeah", "haan")) and options and options[-1].lower().startswith("yes"):
        return len(options) - 1
    if said in ("no", "nope", "none", "none of them", "none of these", "nahi"):
        return next((i for i, o in enumerate(options) if o.lower().startswith(("no", "none"))), None)
    scores = [likeness(said, option) for option in options]
    best = max(scores)
    if best >= 80 and scores.count(best) == 1:
        return scores.index(best)
    for word in said.replace("number", "").split():
        spot = ORDINALS.get(word, int(word) - 1 if word.isdigit() else None)
        if spot is not None and 0 <= spot < len(options) and (word != "one" or said in ("one", "number one", "option one")):
            return spot
    if "last" in said.split():
        return len(options) - 1
    return None
