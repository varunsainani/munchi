"""The words on the bar, set by Pango."""

from __future__ import annotations

import sysconfig
from pathlib import Path

import gi

# Setup puts the drawing bridge here when Ubuntu's python3-gi-cairo is not installed.
BRIDGE = Path(sysconfig.get_path("purelib")) / "gi_cairo_bridge"
if BRIDGE.exists():
    gi.__path__.append(str(BRIDGE))

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402


def _layout(cr, text, size, weight, width, family="Anek Latin"):
    layout = PangoCairo.create_layout(cr)
    font = Pango.FontDescription()
    font.set_family(family)
    font.set_absolute_size(size * Pango.SCALE)
    if family == "Anek Latin":
        font.set_variations(f"wght={weight},wdth={width}")
    layout.set_font_description(font)
    layout.set_text(text, -1)
    return layout


def measure(cr, text, size, weight=500, width=100) -> float:
    return _layout(cr, text, size, weight, width).get_pixel_size()[0]


def write(cr, text, x, y, size, colour, weight=500, width=100, max_width=None, lines=1, family="Anek Latin", alpha=1.0, align="left", middle=None):
    layout = _layout(cr, text, size, weight, width, family)
    if max_width:
        layout.set_width(int(max_width * Pango.SCALE))
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_height(-lines)
        if align != "left":
            layout.set_alignment({"center": Pango.Alignment.CENTER, "right": Pango.Alignment.RIGHT}[align])
    used = layout.get_pixel_size()
    if middle is not None:
        y = middle - used[1] / 2
    cr.set_source_rgba(*colour, alpha)
    cr.move_to(x, y)
    PangoCairo.show_layout(cr, layout)
    cr.new_path()
    return used
