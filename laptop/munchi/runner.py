"""Carries out tasks one step at a time.

When something is not right there are only three outcomes: wait, ask, or stop and
say why. Munchi never guesses and never sends anything twice.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import math
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import httpx

from .actions import REGISTRY, Failed, Stopped, check_args
from .actions.core import QUIET, SCREEN
from .brain import Brain
from .config import Settings
from .rules import Unsure, read, tidy
from .store import Store

log = logging.getLogger("munchi.runner")

Emit = Callable[[dict], None]
ASK_SECONDS = 45
UNDO_LIMIT = 10
MOST_JOBS = 6
TRY_AGAIN = {"try again", "do it again", "again", "retry", "once more", "one more time", "repeat that", "repeat"}
STOP_WORDS = {"stop", "cancel", "stop it", "cancel it", "cancel that", "never mind", "nevermind", "leave it", "stop that"}


class Context:
    """What an action may use while it runs."""

    whatsapp_base = ""

    def __init__(self, runner: Runner, job: Job):
        self._runner, self._job = runner, job
        self.settings, self.store = runner.settings, runner.store
        self.desktop, self.browser = runner.desktop, runner.browser

    def _emit(self, event: dict) -> None:
        self._runner.emit({**event, "j": self._job.id})

    @property
    def link_via(self) -> str:
        return self._runner.link_via()

    @asynccontextmanager
    async def step(self, words: str):
        number = next(self._runner.step_numbers)
        self._emit({"t": "step", "n": number, "text": words, "state": "run"})
        try:
            await asyncio.sleep(0)
            yield
        except BaseException:
            self._emit({"t": "step", "n": number, "text": words, "state": "fail"})
            raise
        self._emit({"t": "step", "n": number, "text": words, "state": "ok"})

    def note(self, words: str) -> None:
        self._emit({"t": "note", "text": words})

    def card(self, app: str, to: str, message: str, state: str, subject: str = "") -> None:
        self._emit({"t": "card", "app": app, "to": to, "message": message, "state": state, "subject": subject})

    def table(self, title: str, rows: list[tuple[str, str]]) -> None:
        self._emit({"t": "table", "title": title, "rows": [list(row) for row in rows]})

    async def ask(self, question: str, options: list[str]) -> int:
        return await self._runner.ask(self._job, question, options)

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

    @property
    def last_player(self) -> str:
        return self._runner.last_player

    def player_used(self, name: str) -> None:
        self._runner.last_player = name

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


@dataclass(eq=False)
class Job:
    """One spoken command, from the moment it is heard until its result."""

    id: int
    words: str
    task: asyncio.Task | None = None
    planned: bool = False
    asking: bool = False
    left: list[str] = field(default_factory=list)  # how the actions still to come use the laptop
    now: str = ""
    why_stopped: str = "Stopped"

    @property
    def holds_screen(self) -> bool:
        """Later screen work must wait: this job may still open, move or type something."""
        return not self.asking and (not self.planned or any(use != QUIET for use in self.left))


class Runner:
    def __init__(self, settings: Settings, store: Store, desktop, browser, emit: Emit, brain: Brain | None = None, link_via=lambda: ""):
        self.settings, self.store, self.desktop, self.browser = settings, store, desktop, browser
        self.emit, self.link_via = emit, link_via
        self.brain = brain or Brain(settings)
        self.changes: deque = deque(maxlen=UNDO_LIMIT)
        self.step_numbers = itertools.count(1)
        self.jobs: dict[int, Job] = {}
        self.last_player = ""
        self._job_ids = itertools.count(1)
        self._changed = asyncio.Condition()
        self._asking = asyncio.Lock()
        self._question: tuple[int, list[str], asyncio.Future, str, Job] | None = None
        self._question_ids = itertools.count(1)
        self._last: tuple[str, list] | None = None
        self._last_failed: tuple[str, list] | None = None

    @property
    def busy(self) -> bool:
        return bool(self.jobs)

    @property
    def asking(self) -> bool:
        return self._question is not None

    @property
    def on_screen(self) -> bool:
        """True while a job may be moving windows or typing."""
        return any(job.now == SCREEN and not job.asking for job in self.jobs.values())

    # Entry points

    def begin(self, words: str, audio=None) -> asyncio.Task | None:
        """Starts a spoken command, or uses it to answer the open question."""
        said = tidy(words).lower()
        if said in STOP_WORDS:
            self.stop()
            return None
        if self._question and self._answers_question(words):
            return None
        if len(self.jobs) >= MOST_JOBS:
            self.emit({"t": "note", "text": "That's a lot at once. Let me finish one first"})
            return None
        job = Job(next(self._job_ids), words)
        self.jobs[job.id] = job
        job.task = asyncio.create_task(self._work(job, audio))
        return job.task

    def stop(self, why: str = "Stopped", only_screen: bool = False) -> bool:
        chosen = [job for job in self.jobs.values() if not only_screen or job.now == SCREEN]
        for job in chosen:
            job.why_stopped = why
            job.task.cancel()
        return bool(chosen)

    # Questions

    async def ask(self, job: Job, question: str, options: list[str]) -> int:
        async with self._asking:  # one question at a time, or nobody knows what "the second one" means
            number, answer = next(self._question_ids), asyncio.get_running_loop().create_future()
            self._question = (number, options, answer, question, job)
            job.asking = True
            await self._tell_others()
            self.emit({"t": "ask", "id": number, "q": question, "options": options, "j": job.id})
            try:
                return await asyncio.wait_for(answer, ASK_SECONDS)
            except asyncio.TimeoutError:
                raise Failed("I didn't get an answer, so I left it.") from None
            finally:
                self._question, job.asking = None, False
                self.emit({"t": "ask_done", "id": number, "j": job.id})

    def answer(self, number: int, picked: int) -> None:
        if self._question and self._question[0] == number and 0 <= picked < len(self._question[1]) and not self._question[2].done():
            self._question[2].set_result(picked)

    def _answers_question(self, words: str) -> bool:
        number, options, _, question, job = self._question
        picked = which_option(words, options)
        if picked is not None:
            self.answer(number, picked)
            return True
        if isinstance(self._read(words), list):
            return False  # clearly a new command, so the question can wait
        self.emit({"t": "ask", "id": number, "q": question, "options": options, "j": job.id})
        self.emit({"t": "note", "text": "Tap one, or say its number", "j": job.id})
        return True

    # Taking turns

    async def _tell_others(self) -> None:
        async with self._changed:
            self._changed.notify_all()

    async def _my_turn(self, job: Job, use: str) -> None:
        """Screen work waits for everything spoken before it. The rest starts at once."""
        if use != SCREEN:
            return
        earlier = [other for other in self.jobs.values() if other.id < job.id]
        if any(other.holds_screen for other in earlier):
            self.emit({"t": "note", "text": "Waiting for the one before", "j": job.id})
        async with self._changed:
            await self._changed.wait_for(lambda: not any(other.holds_screen for other in earlier if other.id in self.jobs))

    # The work

    def _read(self, words: str):
        return read(words, [n for c in self.settings.contacts for n in (c.name, *c.also)])

    async def _plan(self, job: Job, audio) -> list[tuple[str, dict]]:
        if tidy(job.words).lower() in TRY_AGAIN:
            again = self._last_failed or self._last
            if not again:
                raise Failed("There's nothing to try again.")
            return again[1]
        found = self._read(job.words)
        if isinstance(found, Unsure):
            return found.options[await self.ask(job, found.question, [label for label, _ in found.options])][1]
        if found:
            return found
        calls = await self.brain.think(job.words, audio)
        return [(name, {**args, "to": as_spoken(str(args["to"]), job.words)} if args.get("to") else args) for name, args in calls]

    async def _work(self, job: Job, audio) -> bool:
        began = time.monotonic()
        words = job.words
        self.emit({"t": "state", "s": "thinking", "heard": words, "j": job.id})
        ok, result, name, args, calls = False, "", "", {}, []
        try:
            calls = await self._plan(job, audio)
            job.left = [REGISTRY[n].uses if n in REGISTRY else QUIET for n, _ in calls]
            job.planned = True
            await self._tell_others()
            self._last = (words, calls)
            self.emit({"t": "state", "s": "working", "heard": words, "j": job.id})
            results = []
            for name, raw in calls:
                args = check_args(name, raw)
                await self._my_turn(job, REGISTRY[name].uses)
                job.now = REGISTRY[name].uses
                result = await REGISTRY[name].run(Context(self, job), **args)
                results.append(result)
                self.store.remember(words, name, args, True, result)
                job.now = ""
                job.left.pop(0)
                await self._tell_others()
            ok, result = True, ". ".join(results)
        except asyncio.CancelledError:
            result = job.why_stopped
        except (Failed, Stopped) as error:
            result = str(error)
        except Exception:
            log.exception("%s broke", name or "planning")
            result = "Something went wrong, so I stopped."
        if ok and self._last_failed and self._last_failed[1] == calls:
            self._last_failed = None
        elif not ok:
            self.store.remember(words, name, args, False, result)
            if calls:
                self._last_failed = (words, calls)
        self.jobs.pop(job.id, None)
        await self._tell_others()
        self.emit({"t": "result", "ok": ok, "text": result, "secs": math.ceil((time.monotonic() - began) * 10) / 10, "j": job.id})
        return ok


def as_spoken(name: str, words: str) -> str:
    """Undoes a guess by the brain. If the user only said "Rafay", then "Rafay Khan" was not theirs to choose."""
    from .words import likeness

    said = re.findall(r"[^\W\d_]+", words)
    parts = name.split()
    heard = [part for part in parts if any(likeness(word, part) >= 78 for word in said)]
    return " ".join(heard) if heard and len(heard) < len(parts) else name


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
