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

from .. import paint  # noqa: E402
from ..paint import HEIGHT, WIDTH  # noqa: E402
from ..stage import Stage  # noqa: E402

GAP = 18  # above the bottom edge of the screen


class Bar(Gtk.Application, Stage):
    def __init__(self, on_ready=lambda: None):
        super().__init__(application_id="pk.munchi.bar", flags=0)
        self.set_up(on_ready)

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

    # What the stage needs

    def post(self, event: dict) -> None:
        """From any thread."""
        GLib.idle_add(self._apply, event)

    def leave(self) -> None:
        """From any thread."""
        GLib.idle_add(self.quit)

    def place(self) -> None:
        if getattr(self, "xid", None):
            self._put()

    def redraw(self) -> None:
        self.canvas.queue_draw()

    def start_ticking(self) -> None:
        GLib.timeout_add(25, self._tick)
