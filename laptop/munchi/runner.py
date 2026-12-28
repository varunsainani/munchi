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
from .recent import HIM, Recent
from .refused import Refused
from .rules import Unsure, not_ours, read, tidy
from .store import Store

log = logging.getLogger("munchi.runner")

Emit = Callable[[dict], None]
ASK_SECONDS = 45
UNDO_LIMIT = 10
MOST_JOBS = 6
MOST_ROUNDS = 6
SAME_MESSAGE = "{same message}"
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

    def page(self, title: str, words: str) -> None:
        """A longer answer on a slip of paper."""
        self._emit({"t": "card", "app": "page", "to": title, "message": words, "state": "shown", "subject": ""})

    @property
    def brain(self) -> Brain:
        return self._runner.brain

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

    async def settle(self, window: int, what: str, seconds: float = 20) -> bool:
        """Waits until an app really answers, not just until its window is visible. False if the window is gone."""
        until, calm = time.monotonic() + seconds, 0
        while calm < 3:
            if window not in self.open_windows() and not ((front := self.desktop.active()) and front.id == window):
                return False
            if time.monotonic() > until:
                raise Failed(f"{what} opened, but it isn't answering.")
            began = time.monotonic()
            answered = await asyncio.to_thread(self.desktop.answers, window)
            calm = calm + 1 if answered and time.monotonic() - began < 0.1 else 0
            await asyncio.sleep(0.12)
        return True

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
    def recent(self) -> Recent:
        return self._runner.recent

    def windows_now(self) -> str:
        return self._runner.windows_now()

    @property
    def somebody_speaks(self) -> bool:
        return self._runner.somebody_speaks

    @property
    def said(self) -> str:
        """The words of this command as they were heard."""
        return self._job.words

    def open_windows(self) -> set[int]:
        return {w.id for w in self.desktop.windows()} if self.desktop else set()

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
        from . import host

        host.open_page(page)
        opened = lambda: [w for w in self.desktop.windows() if host.SETTINGS_WINDOW in w.app]  # noqa: E731
        await self.wait_until(opened, "Settings to open", 30)
        self.desktop.activate(opened()[0].id)
        self.recent.add("app", "Settings", opened()[0].id)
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
    by_brain: bool = False
    given: list | None = None  # the actions, if the listening ear has already chosen them
    result: str = ""
    ok: bool = False
    on_question: Callable[[str, list[str]], None] | None = None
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
        self.somebody_speaks = False  # a message about to be sent waits until this is over
        self.recent = Recent()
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
            if self.stop() or not self._something_plays():
                return None
            words = "pause the music"  # nothing is being done, so "stop" can only mean the music
        if self._question and self._answers_question(words):
            return None
        job = self._new_job(words)
        if job:
            job.task = asyncio.create_task(self._work(job, audio))
        return job.task if job else None

    def begin_calls(self, words: str, calls: list[tuple[str, dict]], on_question=None) -> Job | None:
        """Starts a command whose actions are already known."""
        job = self._new_job(words)
        if job:
            job.given, job.on_question = calls, on_question
            job.task = asyncio.create_task(self._work(job, None))
        return job

    def _new_job(self, words: str) -> Job | None:
        if len(self.jobs) >= MOST_JOBS:
            self.emit({"t": "note", "text": "That's a lot at once. Let me finish one first"})
            return None
        job = Job(next(self._job_ids), words)
        self.jobs[job.id] = job
        return job

    async def drop_question(self) -> None:
        """The user wants it differently, so what was asked about ends first."""
        if self._question:
            job = self._question[4]
            job.why_stopped = "Okay, I'll change it"
            job.task.cancel()
            await asyncio.wait([job.task], timeout=5)

    def choose(self, said: str) -> bool:
        """An answer to the open question, by voice."""
        if not self._question:
            return False
        picked = which_option(said, self._question[1])
        if picked is not None:
            self.answer(self._question[0], picked)
        return picked is not None

    @staticmethod
    def _something_plays() -> bool:
        from .actions.system import players

        try:
            return any(player.playing for player in players())
        except (OSError, RuntimeError):
            return False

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
            if job.on_question:
                job.on_question(question, options)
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
        if job.given is not None:
            if why := not_ours(job.words):
                raise Failed(why)
            job.by_brain = True
            return self._checked(in_order(as_meant(job.given, job.words), job.words), job.words)
        found = self._read(job.words)
        if not found and (why := not_ours(job.words)):
            raise Failed(why)
        if isinstance(found, Unsure):
            return found.options[await self.ask(job, found.question, [label for label, _ in found.options])][1]
        if found and self._possible(found):
            return found
        job.by_brain = True
        return await self._ask_brain(job, audio)

    def _possible(self, calls: list[tuple[str, dict]]) -> bool:
        """The instant rules only read words. If they point at an app that isn't there, the brain should have a look."""
        if not self.brain.ready or not self.desktop:
            return True
        from .actions.apps import is_here

        return all(args["name"] == "this" or is_here(args["name"]) for name, args in calls if name == "open_app")

    def windows_now(self) -> str:
        """The open windows in a few words, so "that tab" and "the one on the left" have a meaning."""
        try:
            windows, front = (self.desktop.windows(), self.desktop.active()) if self.desktop else ([], None)
        except Exception:
            return ""
        lines = []
        for w in [w for w in windows if w.title and w.app][:8]:
            thing = next((t for t in self.recent.things if t.window == w.id and not t.details.get("was_open")), None)
            facts = ["opened by Munchi" if thing else "the user's own", *([f"on the {thing.details['place']}"] if thing and thing.details.get("place") in ("left", "right") else []),
                     *(["in front"] if front and front.id == w.id else [])]
            pages = self.recent.pages_in(w.id)
            tabs = f", its tabs: {'; '.join(p.name[:40] for p in pages)}" if len(pages) > 1 else ""
            lines.append(f"- “{w.title[:70]}” ({w.app.split()[-1]}, {', '.join(facts)}{tabs})")
        return "\n\nWindows open now:\n" + "\n".join(lines) if lines else ""

    def situation(self, words: str) -> str:
        return self.recent.for_brain(words) + self.windows_now()

    async def _ask_brain(self, job: Job, audio=None) -> list[tuple[str, dict]]:
        calls = await self.brain.think(job.words, audio, self.situation(job.words))
        return self._checked(as_meant(calls, job.words), job.words)

    def _checked(self, calls: list[tuple[str, dict]], words: str) -> list[tuple[str, dict]]:
        return [(name, {**args, "to": self._not_guessed(str(args["to"]), words)} if args.get("to") else args) for name, args in calls]

    @staticmethod
    def _maybe_more(words: str, last: str) -> bool:
        """Brains like to answer with the first step only. Worth asking again when something was just opened."""
        opened = last in ("open_app", "open_website", "open_settings", "open_chrome_profile", "open_again", "open_file", "click", "fill_in", "calculate")
        if last in ("search", "search_site"):  # "find it on Google and tell me how long it takes" isn't answered by a list of links
            return bool(re.search(r"\b(?:and|then)\b.*\b(?:tell|read|say|explain|summari[sz]e|open|play|what|how|who|when|which|compare)\b", words, re.I))
        return opened and bool(re.search(r"\b(?:and|then|after|so|to)\b|,", words, re.I))

    def _not_guessed(self, name: str, words: str) -> str:
        """The brain may turn "him" into the last person, but it may not choose between two people."""
        person = self.recent.last("person")
        if person and person.name == name and re.search(rf"\b{HIM}\b", words, re.I):
            return name
        return as_spoken(name, words)

    def _fill_in(self, args: dict) -> dict:
        """Puts the real person and message in place of "him" and "the same message"."""
        args = dict(args)
        if re.fullmatch(HIM, str(args.get("to", "")).strip(), re.I):
            person = self.recent.last("person")
            if not person:
                raise Failed("Who do you mean? Say the name.")
            args["to"] = person.name
        if str(args.get("message", "")).strip() == SAME_MESSAGE:
            message = self.recent.last("message")
            if not message:
                raise Failed("I haven't sent a message yet, so I don't know which one you mean.")
            args["message"] = message.name
        return args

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
            results, queue = [], list(calls)
            while queue:
                name, raw = queue.pop(0)
                args = check_args(name, self._fill_in(raw))
                await self._my_turn(job, REGISTRY[name].uses)
                job.now = REGISTRY[name].uses
                result = await REGISTRY[name].run(Context(self, job), **args)
                results.append(result)
                self.store.remember(words, name, args, True, result)
                job.now = ""
                if not queue and job.by_brain and len(results) < MOST_ROUNDS and self._maybe_more(words, name):
                    more = await self.brain.what_is_left(words, results, self.recent.for_brain(words))
                    queue = [call for call in more if call not in calls]  # doing it twice never helped anyone
                    calls = [*calls, *queue]
                    self._last = (words, calls)
                    job.left = ["", *(REGISTRY[n].uses if n in REGISTRY else QUIET for n, _ in queue)]
                job.left.pop(0)
                await self._tell_others()
            ok, result = True, in_short(results)
        except asyncio.CancelledError:
            result = job.why_stopped
        except (Failed, Stopped, Refused) as error:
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
        job.ok, job.result = ok, result
        log.info("%s in %.1f s by %s: %s", "done" if ok else "NOT DONE", time.monotonic() - began, ", ".join(dict.fromkeys(call for call, _ in calls)) or "nobody", result[:200].replace("\n", " "))
        self.recent.said(words, result, ok)
        self.jobs.pop(job.id, None)
        await self._tell_others()
        self.emit({"t": "result", "ok": ok, "text": result, "secs": math.ceil((time.monotonic() - began) * 10) / 10, "j": job.id})
        return ok


OPENS = ("open_website", "search", "search_site", "play_video", "play_more", "open_app", "open_chrome_profile", "open_file", "open_again")


OPENED_BY_ITSELF = re.compile(r"\b(?:code|vs ?code|visual studio|codium|cursor|word|writer|libreoffice|text editor|notepad)\b|^this$", re.I)


def as_meant(calls: list[tuple[str, dict]], words: str) -> list[tuple[str, dict]]:
    """Brains often answer "open a new blank window" with the window that is open already, or with a tab."""
    from .actions.apps import WANTS_NEW
    from .actions.code import A_LETTER, CODE_WORDS

    names = [name for name, _ in calls]
    if "write_document" in names and "write_code" not in names and CODE_WORDS.search(words) and not A_LETTER.search(words):
        calls = [("write_code", {"task": words}) if name == "write_document" else (name, args) for name, args in calls]
    if any(name in ("write_code", "write_document") for name, _ in calls):  # these open their program themselves
        calls = [call for call in calls if call[0] not in ("open_app", "type_text", "shortcut") or (call[0] == "open_app" and not OPENED_BY_ITSELF.search(str(call[1].get("name", ""))))]
        return calls
    opens = [args for name, args in calls if name == "open_app"]
    if WANTS_NEW.search(words):
        if not opens and not re.search(r"\btab\b", words, re.I):
            calls = [("open_app", {"name": "this", "new": "yes"}) if call == ("shortcut", {"what": "new_tab"}) else call for call in calls]
        elif len(opens) == 1 and len(calls) == 1:
            calls = [("open_app", {**opens[0], "new": "yes"})]
    return calls


def in_order(calls: list[tuple[str, dict]], words: str) -> list[tuple[str, dict]]:
    """'On the right side open another tab' places the new window, so it has to be there first."""
    if any(name == "open_website" and "youtube" in str(args.get("site", "")).lower() for name, args in calls):
        # Opening YouTube and then clicking around for a song is the slow way to play one.
        song = next((re.match(r"(?:find and )?play (?P<q>.+?)(?: (?:in|on|from) .*)?$", str(args.get("goal", "")).strip(" ."), re.I) for name, args in calls if name == "operate"), None)
        if song:
            calls = [("play_video", {"query": song["q"]}) if name == "operate" else (name, args) for name, args in calls if name != "open_website"]
    opens = lambda call: call[0] in ("open_website", "search", "search_site", "play_video")  # noqa: E731
    if any(map(opens, calls)):  # the page brings its own new tab
        new_tab = ("shortcut", {"what": "new_tab"})
        if new_tab in calls and next(i for i, c in enumerate(calls) if c == new_tab) < max(i for i, c in enumerate(calls) if opens(c)):
            after = calls.index(new_tab)
            follower = next(i for i, c in enumerate(calls) if opens(c) and i > after)
            calls = [(name, {**args, "another": args.get("another", "yes")}) if i == follower else (name, args) for i, (name, args) in enumerate(calls) if i != after]
    places = lambda call: call[0] == "window" and call[1].get("move") in ("left", "right", "maximise")  # noqa: E731
    fresh = lambda call: call[0] in OPENS  # noqa: E731
    new = re.search(r"\b(?:another|new|second|also open|side,? (?:open|play|search|show|start))\b", words, re.I)
    first = next((i for i, call in enumerate(calls) if places(call)), None)
    if first is None or not new or not any(map(fresh, calls)):
        return calls  # "put it left and open mail" is meant in that order
    if not any(map(fresh, calls[:first])):
        moved = (calls[first][0], {**calls[first][1], "name": "it"})
        calls = [*calls[:first], *calls[first + 1:], moved]
        first = len(calls) - 1
    before = next(i for i in range(first - 1, -1, -1) if fresh(calls[i]))
    if opens(calls[before]) and calls[first][1]["move"] != "maximise":  # to stand on one side it needs a window of its own
        calls[before] = (calls[before][0], {**calls[before][1], "another": "window"})
    return calls


def in_short(results: list[str]) -> str:
    """'Files is open' says nothing new next to 'Files is on the left'."""
    results = list(dict.fromkeys(results))
    return ". ".join(r for r in results if not (r.endswith(" is open") and any(o != r and o.startswith(r.removesuffix("open")) for o in results)))


def as_spoken(name: str, words: str) -> str:
    """Undoes a guess by the brain. If the user only said "Zohaib", then "Zohaib Khan" was not theirs to choose."""
    from .words import likeness

    said = re.findall(r"[^\W\d_]+", words)
    parts = name.split()
    heard = [part for part in parts if any(likeness(word, part) >= 78 for word in said)]
    return " ".join(heard) if heard and len(heard) < len(parts) else name


ORDINALS = {"first": 0, "1st": 0, "one": 0, "second": 1, "2nd": 1, "two": 1, "third": 2, "3rd": 2, "three": 2,
            "fourth": 3, "4th": 3, "four": 3, "fifth": 4, "5th": 4, "five": 4}


# "Send this" is missing on purpose: the phone's own question ends that way, and it must not answer itself.
AGREES = re.compile(
    r"(?:(?:yes|yeah|yep|yup|yah|haan|han|ji|jee|okay|ok|sure|right|correct|perfect|good|alright)[\s,.!]*)+(?:please|send it|send|go ahead|do it|bhej do|bhejo|that's (?:right|good|fine|correct))?|"
    r"(?:please )?(?:send it|send|go ahead|do it|confirm(?:ed)?|bhej do|bhejo)(?: (?:now|please))?", re.I)


def which_option(words: str, options: list[str]) -> int | None:
    from .words import likeness

    said = tidy(words).lower()
    if AGREES.fullmatch(said) or AGREES.fullmatch(re.sub(r"[\s.,!?]+$", "", words.strip())):
        return next((i for i, o in enumerate(options) if o.lower().startswith("yes")), None)
    if said.startswith(("yes", "yeah", "haan")) and options and options[-1].lower().startswith("yes"):
        return len(options) - 1
    if said in ("no", "nope", "none", "none of them", "none of these", "nahi"):
        return next((i for i, o in enumerate(options) if o.lower().startswith(("no", "none", "leave"))), None)
    inside = [i for i, o in enumerate(options) if len(o) > 5 and o.lower() in said]
    if len(inside) == 1:
        return inside[0]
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
