"""What the bar shows and when: the listening, one job in the big bar, and the others as strips above it.

This part is the same on every system. The bar of each system brings the window: `place`,
`redraw` and `start_ticking`, which calls `_tick` every 25 milliseconds until it says no.
"""

from __future__ import annotations

import time

from . import paint
from .paint import LOOKS, Model, Step, Strip

STAY = {"done": 5.0, "failed": 7.0, "alarm": 12.0}
STRIP_STAY = {"done": 2.5, "failed": 5.0}
MOST_STRIPS = 3
MIC, LAPTOP = 0, -1  # what the main bar shows when it is not a job


class Stage:
    def set_up(self, on_ready=lambda: None) -> None:
        self.model = Model()  # what the main bar shows now
        self.views: dict[int, Model] = {MIC: self.model}
        self.ended: dict[int, float] = {}
        self.strips: dict[int, Strip] = {}
        self.focus = MIC
        self.on_ready = on_ready
        self._target = 0.0
        self._look = LOOKS["starting"]
        self._hide_at = 0.0
        self._level = 0.0
        self._last = time.monotonic()
        self._ticking = False

    # Events

    def _apply(self, event: dict) -> bool:
        kind, now, job = event["t"], time.monotonic(), event.get("j")
        if kind == "state" and job is None:
            self._own_state(event["s"])
        elif kind in ("partial", "heard"):
            if self.focus == MIC:
                self.model.words, self.model.note = event["text"], ""
        elif kind == "missed":
            self._look_at(MIC)
            self.model.words = event["text"]
            self._show("failed")
        elif kind == "alarm":
            self._look_at(LAPTOP)
            self.model.words = event["text"]
            self._show("alarm")
        elif kind == "note" and job is None:
            self.model.note = event["text"]
        elif kind == "phone":
            if not event["on"] and self.focus == MIC and self.model.state == "listening":
                self._target = 0
        elif job is not None:
            self._job(kind, event, job, now)
        self._wake()
        return False

    def _own_state(self, state: str) -> None:
        if state == "listening":
            asking = next((j for j, v in self.views.items() if j > 0 and v.state == "asking"), None)
            if asking is None:  # otherwise keep the question on screen while the answer is spoken
                self._look_at(MIC, fresh=True)
                self._show("listening")
        elif state in ("thinking", "starting"):
            if self.focus == MIC:
                self._show(state)
        elif self.focus == MIC and self.model.state not in STAY:
            self._leave_mic()

    def _leave_mic(self) -> None:
        busy = [j for j in self.views if j > 0 and j not in self.ended]
        if busy:
            self._look_at(max(busy))
        else:
            self._target = 0

    def _job(self, kind: str, event: dict, job: int, now: float) -> None:
        m = self.views.get(job)
        if m is None:
            m = self.views[job] = Model(state="thinking", words=event.get("heard", ""), shown=self.model.shown, colours=self.model.colours)
        if kind == "state":
            m.words = event.get("heard") or m.words
            if m.state != "asking":
                m.state = event["s"]
            if event["s"] == "thinking" and self.views.get(self.focus, m).state != "asking":
                self._look_at(job)  # the newest command gets the big bar
        elif kind == "note":
            m.note = event["text"]
        elif kind == "step":
            m.note = "" if event["state"] == "run" else m.note
            for step in m.steps:
                if step.number == event["n"]:
                    step.state = event["state"]
                    break
            else:
                m.steps.append(Step(event["n"], event["text"], event["state"], now))
        elif kind == "ask":
            m.question, m.options, m.state = event["q"], event["options"], "asking"
            self._look_at(job)
        elif kind == "ask_done":
            m.options, m.state = [], "working"
        elif kind == "card":
            fresh = m.card is None or m.card.get("to") != event["to"] or m.card["state"] in ("sent", "failed")
            m.card_since = now if fresh else m.card_since
            m.card, m.table = {**event, "stamped": now}, None
        elif kind == "table":
            m.table, m.card, m.card_since = event, None, now
        elif kind == "result":
            m.words, m.seconds, m.note, m.options = event["text"], event.get("secs", 0), "", []
            m.state = "done" if event["ok"] else "failed"
            self.ended[job] = now
        if job == self.focus:
            self._show(m.state)

    def _look_at(self, job: int, fresh: bool = False) -> None:
        old = self.model
        if fresh or job not in self.views:
            self.views[job] = Model()
        if self.views[job] is not old:
            view = self.views[job]
            view.shown, view.colours, view.level = old.shown, old.colours, old.level
            self.model, self.focus = view, job
        if job > 0:
            self._show(self.model.state)

    def _show(self, state: str) -> None:
        self.model.state = state
        self._look, self._target = LOOKS[state], 1.0
        self._hide_at = time.monotonic() + STAY[state] + (3 if self.model.card or self.model.table else 0) if state in STAY else 0

    def _tidy(self, now: float, passed: float) -> None:
        """Jobs that are not on the big bar live in strips above it, for a while after they end."""
        others = [j for j in self.views if j > 0 and j != self.focus]
        # Running jobs matter more than finished ones, and newer more than older.
        chosen = set(sorted(others, key=lambda j: (j not in self.ended, j))[-MOST_STRIPS:])
        for job, view in list(self.views.items()):
            if job <= 0:
                continue
            old = self.ended.get(job)
            wanted = job in chosen and (old is None or now - old < STRIP_STAY.get(view.state, 4))
            strip = self.strips.get(job)
            if wanted and strip is None:
                strip = self.strips[job] = Strip(view.state, view.words)
            if strip:
                strip.state, strip.words = view.state, (view.note if view.note and old is None else view.words)
                strip.shown += max(-passed * 5, min(passed * 5, (1 if wanted else 0) - strip.shown))
                if not wanted and strip.shown <= 0.01:
                    del self.strips[job]
            if old is not None and not wanted and job != self.focus and job not in self.strips:
                del self.views[job], self.ended[job]

    # Animation, only while something is visible

    def _wake(self) -> None:
        if not self._ticking:
            self.place()  # a projector may have been plugged in since last time
            self._ticking, self._last = True, time.monotonic()
            self.start_ticking()

    def _tick(self) -> bool:
        now, m = time.monotonic(), self.model
        passed, self._last = min(now - self._last, 0.1), now
        if self._hide_at and now > self._hide_at:
            self._hide_at = 0
            busy = [j for j in self.views if j > 0 and j not in self.ended and j != self.focus]
            if busy:
                self._look_at(max(busy))
            else:
                self._target = 0
        self._tidy(now, passed)
        m = self.model
        speed = passed / (0.32 if self._target else 0.25)
        m.shown += max(-speed, min(speed, self._target - m.shown))
        m.level += (self._level - m.level) * min(1, passed * 12)
        # The dye spreads through the cloth when the state changes.
        m.colours = self._look if m.shown < 0.02 else paint.blend(m.colours, self._look, min(1, passed * 9))
        self.redraw()
        if m.shown <= 0.001 and self._target == 0:
            for job in [j for j in self.views if j in self.ended or j <= 0]:
                self.views.pop(job), self.ended.pop(job, None)
            self.strips.clear()
            self.model = self.views.setdefault(MIC, Model())
            self.focus = MIC
            self._ticking = False
            return False
        return True
