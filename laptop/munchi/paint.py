"""How Munchi looks on the laptop.

A munshi is the clerk who writes your letters and keeps your red cloth ledger.
The bar is a strap of that cloth, stitched along its edges like the wrist band.
Its colour says what Munchi is doing, so it can be read from the back of a room:

    marigold  listening        indigo  working
    cotton    asking           pista   done
    madder    it didn't work

The ring on the left is the band itself, made of threads that move with the voice.
"""

from __future__ import annotations

import math
import sysconfig
from dataclasses import dataclass, field
from pathlib import Path

import cairo
import gi

# Setup puts the drawing bridge here when Ubuntu's python3-gi-cairo is not installed.
BRIDGE = Path(sysconfig.get_path("purelib")) / "gi_cairo_bridge"
if BRIDGE.exists():
    gi.__path__.append(str(BRIDGE))

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402

WIDTH, HEIGHT = 1180, 480
BAR_WIDTH, MARGIN = 1120, 30

MADDER, MARIGOLD, INDIGO = (0.549, 0.110, 0.231), (0.965, 0.659, 0.169), (0.086, 0.192, 0.380)
COTTON, PISTA, INK = (1.0, 0.957, 0.890), (0.800, 0.890, 0.655), (0.169, 0.043, 0.094)
LEAF = (0.129, 0.310, 0.180)

#        cloth     words   thread
LOOKS = {
    "starting": (INDIGO, COTTON, MARIGOLD),
    "listening": (MARIGOLD, INK, MADDER),
    "thinking": (INDIGO, COTTON, MARIGOLD),
    "working": (INDIGO, COTTON, MARIGOLD),
    "asking": (COTTON, MADDER, MADDER),
    "done": (PISTA, LEAF, LEAF),
    "failed": (MADDER, COTTON, MARIGOLD),
    "alarm": (MARIGOLD, INK, MADDER),
}


@dataclass
class Step:
    number: int
    text: str
    state: str
    since: float


@dataclass
class Model:
    """Everything the bar needs to draw one frame."""

    state: str = "idle"
    words: str = ""
    note: str = ""
    seconds: float = 0
    steps: list[Step] = field(default_factory=list)
    question: str = ""
    options: list[str] = field(default_factory=list)
    card: dict | None = None
    card_since: float = 0
    table: dict | None = None
    level: float = 0
    shown: float = 0  # 0 hidden, 1 fully up
    colours: tuple = LOOKS["starting"]


def ease(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def blend(a, b, amount: float):
    return tuple(tuple(x + (y - x) * amount for x, y in zip(c, d)) for c, d in zip(a, b))


def rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, math.pi * 1.5)
    cr.close_path()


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


def ring(cr, x, y, radius, colour, t, energy, turning=False, closed=0.0):
    """The band: five threads woven around one circle. Your voice loosens the weave."""
    cr.save()
    cr.translate(x, y)
    if turning:
        cr.rotate(t * 1.4)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    for thread in range(5):
        swing = (0.055 + energy * 0.17) * radius * (1 - closed)
        phase = thread * math.tau / 5 + t * (0.9 + energy * 2.2) * (1 if thread % 2 else -1)
        for i in range(145):
            angle = i / 144 * math.tau
            r = radius + swing * math.sin(8 * angle + phase) + swing * 0.45 * math.sin(3 * angle - phase * 0.7)
            point = (r * math.cos(angle), r * math.sin(angle))
            cr.line_to(*point) if i else cr.move_to(*point)
        cr.close_path()
        cr.set_source_rgba(*colour, 0.95 if thread == 0 else 0.62)
        cr.set_line_width(3.0 if thread == 0 else 2.0)
        cr.stroke()
    cr.restore()


def stitches(cr, x, y, w, h, colour):
    rounded(cr, x + 9, y + 9, w - 18, h - 18, 23)
    cr.set_source_rgba(*colour, 0.75)
    cr.set_line_width(2)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_dash([9, 7])
    cr.stroke()
    cr.set_dash([])


def tick(cr, x, y, size, colour, amount=1.0):
    cr.set_source_rgb(*colour)
    cr.set_line_width(size * 0.17)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    points = [(-0.42, 0.02), (-0.12, 0.32), (0.44, -0.32)]
    cr.move_to(x + points[0][0] * size, y + points[0][1] * size)
    if amount <= 0.4:
        part = amount / 0.4
        cr.line_to(x + (points[0][0] + (points[1][0] - points[0][0]) * part) * size, y + (points[0][1] + (points[1][1] - points[0][1]) * part) * size)
    else:
        part = (amount - 0.4) / 0.6
        cr.line_to(x + points[1][0] * size, y + points[1][1] * size)
        cr.line_to(x + (points[1][0] + (points[2][0] - points[1][0]) * part) * size, y + (points[1][1] + (points[2][1] - points[1][1]) * part) * size)
    cr.stroke()


def cross(cr, x, y, size, colour):
    cr.set_source_rgb(*colour)
    cr.set_line_width(size * 0.17)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    for a, b in (((-1, -1), (1, 1)), ((-1, 1), (1, -1))):
        cr.move_to(x + a[0] * size * 0.3, y + a[1] * size * 0.3)
        cr.line_to(x + b[0] * size * 0.3, y + b[1] * size * 0.3)
    cr.stroke()


STRIP = 50


@dataclass
class Strip:
    """A smaller job that is going on, or has just ended, above the main bar."""

    state: str
    words: str
    shown: float = 0


def draw(cr, model: Model, t: float, strips: list[Strip] = ()) -> None:
    if model.shown <= 0.001:
        return
    cloth, words, thread = model.colours
    has_steps = bool(model.steps) and model.state in ("thinking", "working", "done", "failed", "asking")
    bar_h = 150 if has_steps or model.options else 112
    x, y = (WIDTH - BAR_WIDTH) / 2, HEIGHT - MARGIN - bar_h + (1 - ease(model.shown)) * (bar_h + MARGIN + 10)

    paper = model.card or model.table
    if model.card:
        _chit(cr, model, x + BAR_WIDTH - 520, y, t)
    elif model.table:
        _ledger(cr, model, x + BAR_WIDTH - 520, y, t)
    above = y - 10
    for strip in strips:
        rise = ease(strip.shown) * ease(model.shown)
        if rise > 0.01:
            above -= STRIP * rise
            _strip(cr, strip, x + 14, above, BAR_WIDTH - 550 if paper else BAR_WIDTH - 28, rise, t)
            above -= 8 * rise

    for i in range(10):  # soft shadow, so the bar stands off any wallpaper
        rounded(cr, x - i, y - i + 7, BAR_WIDTH + i * 2, bar_h + i * 2, 30 + i)
        cr.set_source_rgba(0.08, 0.02, 0.06, 0.028)
        cr.fill()
    rounded(cr, x, y, BAR_WIDTH, bar_h, 30)
    cr.set_source_rgb(*cloth)
    cr.fill()
    stitches(cr, x, y, BAR_WIDTH, bar_h, thread)

    ring_x, ring_y = x + 74, y + bar_h / 2
    if model.state == "done":
        ring(cr, ring_x, ring_y, 33, thread, t, 0, closed=0.8)
        tick(cr, ring_x, ring_y, 34, words)
    elif model.state == "failed":
        ring(cr, ring_x, ring_y, 33, thread, t, 0)
        cross(cr, ring_x, ring_y, 34, words)
    else:
        energy = model.level if model.state == "listening" else 0.25 if model.state in ("thinking", "starting") else 0.1
        ring(cr, ring_x, ring_y, 33, thread, t, energy, turning=model.state in ("thinking", "working", "starting"))

    left, room = x + 136, BAR_WIDTH - 136 - 44
    if model.state == "asking":
        _question(cr, model, left, y, room, words)
        return
    side = f"{model.seconds:.1f} s" if model.state == "done" and model.seconds else ""
    if side:
        write(cr, side, x + BAR_WIDTH - 150, y + bar_h / 2 - 16, 24, words, 500, max_width=110, align="right", alpha=0.75)
        room -= 110
    headline = model.words or {"starting": "Waking up", "listening": "I'm listening", "thinking": "Let me see", "working": "On it"}.get(model.state, "")
    if has_steps:
        write(cr, headline, left, y + 23, 32, words, 640, 92, room)
        _knots(cr, model, left, y + 98, room, words, thread, t)
    elif model.note:
        write(cr, headline, left, y + 17, 32, words, 640, 92, room)
        write(cr, model.note, left, y + 63, 21, words, 450, 100, room, alpha=0.85)
    else:
        size = 34 if measure(cr, headline, 34, 640, 92) <= room else 27
        write(cr, headline, left, 0, size, words, 640, 92, room, lines=2, middle=y + bar_h / 2)


def _strip(cr, strip: Strip, x, y, room, rise, t):
    cloth, words, thread = LOOKS.get(strip.state, LOOKS["working"])
    wide = min(room, 76 + measure(cr, strip.words, 22, 560, 96) + 24)
    h = STRIP - 2
    cr.save()
    cr.push_group()
    for i in range(6):
        rounded(cr, x - i, y - i + 3, wide + i * 2, h + i * 2, h / 2 + i)
        cr.set_source_rgba(0.08, 0.02, 0.06, 0.03)
        cr.fill()
    rounded(cr, x, y, wide, h, h / 2)
    cr.set_source_rgb(*cloth)
    cr.fill()
    middle = y + h / 2
    ring(cr, x + 27, middle, 13, thread, t, 0.1, turning=strip.state in ("thinking", "working"), closed=0.85 if strip.state == "done" else 0)
    if strip.state == "done":
        tick(cr, x + 27, middle, 15, words)
    elif strip.state == "failed":
        cross(cr, x + 27, middle, 16, words)
    write(cr, strip.words, x + 54, 0, 22, words, 560, 96, wide - 74, middle=middle)
    cr.pop_group_to_source()
    cr.paint_with_alpha(rise)
    cr.restore()


def _knots(cr, model, x, y, room, words, thread, t):
    """Each step is a knot tied on one thread."""
    steps = model.steps[-4:]
    if model.note and model.state == "working":
        write(cr, model.note, x, y - 4, 21, words, 450, 100, room, alpha=0.9)
        return
    widths = [measure(cr, step.text, 21, 520, 96) for step in steps]
    while len(steps) > 1 and sum(widths) + 80 * len(widths) > room:
        steps, widths = steps[1:], widths[1:]
    at = x
    for i, (step, wide) in enumerate(zip(steps, widths)):
        born = ease((t - step.since) / 0.35)
        middle = y + 8
        cr.new_path()
        cr.arc(at + 8, middle, 7.5 * born, 0, math.tau)
        if step.state == "run":
            cr.set_source_rgba(*thread, 0.55 + 0.45 * math.sin(t * 6))
            cr.set_line_width(3.2)
            cr.stroke()
        elif step.state == "ok":
            cr.set_source_rgb(*thread)
            cr.fill()
        else:
            cr.new_path()
            cross(cr, at + 8, middle, 22, words)
        shown = min(wide, room - (at - x) - 30)
        write(cr, step.text, at + 26, 0, 21, words, 520, 96, shown + 2, alpha=born, middle=middle)
        at += 26 + wide + 16
        if i < len(steps) - 1:  # the thread runs on to the next knot
            cr.move_to(at, middle)
            cr.curve_to(at + 10, middle + 9, at + 22, middle - 9, at + 34, middle)
            cr.set_source_rgba(*thread, 0.9)
            cr.set_line_width(2.6)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.stroke()
            at += 40


def _question(cr, model, x, y, room, words):
    write(cr, model.question, x, y + 20, 30, words, 640, 92, room)
    at = x
    for number, option in enumerate(model.options, 1):
        wide = min(44 + 34 + len(option) * 11.5, room / max(len(model.options), 1) - 12)
        rounded(cr, at, y + 78, wide, 48, 24)
        cr.set_source_rgb(*MADDER)
        cr.fill()
        cr.arc(at + 25, y + 102, 15, 0, math.tau)
        cr.set_source_rgb(*MARIGOLD)
        cr.fill()
        write(cr, str(number), at + 15, y + 90, 22, INK, 700, max_width=20, align="center")
        write(cr, option, at + 50, y + 89, 22, COTTON, 560, 96, wide - 64)
        at += wide + 12


def _paper(cr, x, y, w, h, rise):
    cr.translate(x + w / 2, y + h / 2 + (1 - rise) * 60)
    cr.rotate(-0.008)
    cr.translate(-w / 2, -h / 2)
    for i in range(8):
        rounded(cr, -i, -i + 5, w + i * 2, h + i * 2, 14 + i)
        cr.set_source_rgba(0.08, 0.02, 0.06, 0.03 * rise)
        cr.fill()
    rounded(cr, 0, 0, w, h, 14)
    cr.set_source_rgba(*COTTON, rise)
    cr.fill()


APPS = {"whatsapp": "WhatsApp", "email": "Email", "slack": "Slack", "telegram": "Telegram"}


def _chit(cr, model, x, bar_y, t):
    """The message on a slip of paper, stamped once it has really gone."""
    card = model.card
    page = card["app"] == "page"
    w, h = 480, 262 if page else 196
    rise = ease((t - model.card_since) / 0.45) * ease(model.shown)
    cr.save()
    _paper(cr, x, bar_y - h - 18, w, h, rise)
    write(cr, card["to"] if page else f"{APPS.get(card['app'], '')} to {card['to']}", 26, 18, 21, MADDER, 620, max_width=w - 52, alpha=rise)
    top = 52
    if card.get("subject"):
        write(cr, card["subject"], 26, 48, 21, INK, 640, max_width=w - 52, alpha=rise)
        top = 78
    write(cr, card["message"], 26, top, 20 if page else 23, INK, 450, max_width=w - 52, lines=7 if page else 3, alpha=rise)
    if card["state"] in ("sent", "failed"):
        stamp(cr, "SENT" if card["state"] == "sent" else "NOT SENT", w - 104, h - 42, t - card.get("stamped", t), LEAF if card["state"] == "sent" else MADDER)
    cr.restore()


def stamp(cr, text, x, y, age, colour):
    drop = ease(age / 0.22)
    cr.save()
    cr.translate(x, y)
    cr.rotate(-0.13)
    cr.scale(1.7 - 0.7 * drop, 1.7 - 0.7 * drop)
    wide = 46 + len(text) * 17
    rounded(cr, -wide / 2, -25, wide, 50, 9)
    cr.set_source_rgba(*colour, 0.92 * drop)
    cr.set_line_width(3.5)
    cr.stroke()
    write(cr, text, -wide / 2, -19, 32, colour, family="Rozha One", max_width=wide, align="center", alpha=0.92 * drop)
    cr.restore()


def _ledger(cr, model, x, bar_y, t):
    rows = model.table["rows"][-6:]
    w, h = 480, 66 + len(rows) * 32
    rise = ease((t - model.card_since) / 0.45) * ease(model.shown)
    cr.save()
    _paper(cr, x, bar_y - h - 18, w, h, rise)
    write(cr, model.table["title"], 26, 10, 30, MADDER, family="Rozha One", alpha=rise)
    for i, (first, second) in enumerate(rows):
        line = 56 + i * 32
        cr.set_source_rgba(*INDIGO, 0.22 * rise)
        cr.set_line_width(1)
        cr.move_to(26, line - 2)
        cr.line_to(w - 26, line - 2)
        cr.stroke()
        write(cr, first, 26, line + 3, 19, INDIGO, 600, max_width=112, alpha=rise)
        write(cr, second, 142, line + 3, 19, INK, 450, max_width=w - 168, alpha=rise)
    cr.restore()
