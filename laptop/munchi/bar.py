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
from .paint import HEIGHT, LOOKS, WIDTH, Model, Step  # noqa: E402

STAY = {"done": 5.0, "failed": 7.0, "alarm": 12.0}
GAP = 18  # above the bottom edge of the screen


class Bar(Gtk.Application):
    def __init__(self, on_ready=lambda: None):
        super().__init__(application_id="pk.munchi.bar", flags=0)
        self.model = Model()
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
        self.canvas.set_draw_func(lambda _, cr, w, h: paint.draw(cr, self.model, time.monotonic()))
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

    def _place(self, _) -> None:
        def put():
            screen = self._x.screen()
            me = self._x.create_resource_object("window", self.xid)
            me.configure(x=(screen.width_in_pixels - WIDTH) // 2, y=screen.height_in_pixels - HEIGHT - GAP, stack_mode=X.Above)
            self._x.sync()
            self.window.get_surface().set_input_region(cairo.Region())
            return False

        GLib.timeout_add(60, put)

    # Events, from any thread

    def post(self, event: dict) -> None:
        GLib.idle_add(self._apply, event)

    def _apply(self, event: dict) -> bool:
        kind, m, now = event["t"], self.model, time.monotonic()
        if kind == "state":
            self._state(event["s"], event.get("heard"))
        elif kind in ("partial", "heard"):
            m.words, m.note = event["text"], ""
        elif kind == "level":
            self._level = event["value"]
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
            m.question, m.options = event["q"], event["options"]
            self._show("asking")
        elif kind == "ask_done":
            m.options = []
            self._show("working")
        elif kind == "card":
            fresh = m.card is None or m.card.get("to") != event["to"] or m.card["state"] in ("sent", "failed")
            m.card_since = now if fresh else m.card_since
            m.card = {**event, "stamped": now}
            m.table = None
        elif kind == "table":
            m.table, m.card, m.card_since = event, None, now
        elif kind == "result":
            m.words, m.seconds, m.note, m.options = event["text"], event.get("secs", 0), "", []
            self._show("done" if event["ok"] else "failed")
        elif kind == "alarm":
            self._clear()
            m.words = event["text"]
            self._show("alarm")
        elif kind == "phone" and event["on"] is False and m.state == "listening":
            self._target = 0
        self._wake()
        return False

    def _state(self, state: str, heard: str | None) -> None:
        if state == "idle":
            if self.model.state not in STAY:
                self._target = 0
            return
        if state == "listening" and self.model.state == "asking":
            return  # keep the question on screen while the answer is spoken
        if state == "listening" or (state == "thinking" and self.model.state not in ("listening", "thinking", "asking")):
            self._clear()
        if state == "thinking" and self.model.state == "asking":
            return
        if heard:
            self.model.words = heard
        self._show(state)

    def _clear(self) -> None:
        m = self.model
        m.words, m.note, m.steps, m.options, m.card, m.table, m.seconds = "", "", [], [], None, None, 0

    def _show(self, state: str) -> None:
        self.model.state = state
        self._look, self._target = LOOKS[state], 1.0
        self._hide_at = time.monotonic() + STAY[state] + (3 if self.model.card or self.model.table else 0) if state in STAY else 0

    # Animation, only while something is visible

    def _wake(self) -> None:
        if not self._ticking:
            self._ticking, self._last = True, time.monotonic()
            GLib.timeout_add(25, self._tick)

    def _tick(self) -> bool:
        now, m = time.monotonic(), self.model
        passed, self._last = min(now - self._last, 0.1), now
        if self._hide_at and now > self._hide_at:
            self._hide_at, self._target = 0, 0
        speed = passed / (0.32 if self._target else 0.25)
        m.shown += max(-speed, min(speed, self._target - m.shown))
        m.level += (self._level - m.level) * min(1, passed * 12)
        # The dye spreads through the cloth when the state changes.
        m.colours = self._look if m.shown < 0.02 else paint.blend(m.colours, self._look, min(1, passed * 9))
        self.canvas.queue_draw()
        if m.shown <= 0.001 and self._target == 0:
            m.state = "idle"
            self._clear()
            self._ticking = False
            return False
        return True
