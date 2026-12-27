"""The floating bar. It never takes focus and clicks pass straight through it."""

from __future__ import annotations

import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkX11", "4.0")
import cairo  # noqa: E402
from gi.repository import Gdk, GdkX11, GLib, Gtk  # noqa: E402
from Xlib import X, Xatom, Xutil, display  # noqa: E402

from . import paint  # noqa: E402
from .paint import HEIGHT, LOOKS, WIDTH, Model, Step, Strip  # noqa: E402

STAY = {"done": 5.0, "failed": 7.0, "alarm": 12.0}
STRIP_STAY = {"done": 2.5, "failed": 5.0}
MOST_STRIPS = 3
MIC, LAPTOP = 0, -1  # what the main bar shows when it is not a job
GAP = 18  # above the bottom edge of the screen


class Bar(Gtk.Application):
    def __init__(self, on_ready=lambda: None):
        super().__init__(application_id="pk.munchi.bar", flags=0)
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

    # Window

    def do_activate(self) -> None:
        style = Gtk.CssProvider()
        style.load_from_data(b"window.munchi, window.munchi > * { background: transparent; box-shadow: none; border: none; }")
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.window = Gtk.ApplicationWindow(application=self, title="Munchi", decorated=False, resizable=False)
        self.window.add_css_class("munchi")
        self.window.set_default_size(WIDTH, HEIGHT)
        self.window.set_focusable(False)
        self.canvas = Gtk.DrawingArea(content_width=WIDTH, content_height=HEIGHT)
        self.canvas.set_draw_func(lambda _, cr, w, h: paint.draw(cr, self.model, time.monotonic(), list(self.strips.values())))
        self.window.set_child(self.canvas)
        self.window.connect("realize", self._float)
        self.window.connect("map", self._place)
        self.window.present()
        self.on_ready()

    def _float(self, _) -> None:
        self.xid = GdkX11.X11Surface.get_xid(self.window.get_surface())
        self._x = display.Display()
        me = self._x.create_resource_object("window", self.xid)
        atom = self._x.intern_atom
        # A dock stays on top on every workspace and never takes the keyboard.
        me.change_property(atom("_NET_WM_WINDOW_TYPE"), Xatom.ATOM, 32, [atom("_NET_WM_WINDOW_TYPE_DOCK")])
        me.set_wm_hints(flags=Xutil.InputHint | Xutil.StateHint, input=0, initial_state=Xutil.NormalState)
        self._x.sync()

    def _place(self, *_) -> None:
        GLib.timeout_add(60, self._put)

    def _put(self) -> bool:
        """Sits at the bottom of the screen people are looking at: the one with the window in front."""
        root = self._x.screen().root
        try:
            screens = [(m.x, m.y, m.width_in_pixels, m.height_in_pixels) for m in root.xrandr_get_monitors().monitors]
            front = root.get_full_property(self._x.intern_atom("_NET_ACTIVE_WINDOW"), X.AnyPropertyType)
            window = self._x.create_resource_object("window", front.value[0])
            size, at = window.get_geometry(), window.translate_coords(root, 0, 0)
            middle = (-at.x + size.width // 2, -at.y + size.height // 2)
        except Exception:  # noqa: BLE001  no window in front, or it has just closed
            middle = (0, 0)
            screens = screens if "screens" in locals() and screens else [(0, 0, self._x.screen().width_in_pixels, self._x.screen().height_in_pixels)]
        x, y, wide, high = next((s for s in screens if s[0] <= middle[0] < s[0] + s[2] and s[1] <= middle[1] < s[1] + s[3]), screens[0])
        self._x.create_resource_object("window", self.xid).configure(x=x + (wide - WIDTH) // 2, y=y + high - HEIGHT - GAP, stack_mode=X.Above)
        self._x.sync()
        self.window.get_surface().set_input_region(cairo.Region())
        return False

    # Events, from any thread

    def post(self, event: dict) -> None:
        GLib.idle_add(self._apply, event)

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
            if getattr(self, "xid", None):
                self._put()  # a projector may have been plugged in since last time
            self._ticking, self._last = True, time.monotonic()
            GLib.timeout_add(25, self._tick)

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
        self.canvas.queue_draw()
        if m.shown <= 0.001 and self._target == 0:
            for job in [j for j in self.views if j in self.ended or j <= 0]:
                self.views.pop(job), self.ended.pop(job, None)
            self.strips.clear()
            self.model = self.views.setdefault(MIC, Model())
            self.focus = MIC
            self._ticking = False
            return False
        return True
