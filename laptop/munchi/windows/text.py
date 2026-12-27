"""The words on the bar, set by Qt and handed over as small pictures."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cairo
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QImage, QPainter, QTextLayout, QTextOption

SHARP = 2  # drawn at twice the size, so it stays clear when it is turned or grows
SIDES = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}


@lru_cache
def _families() -> dict[str, str]:
    """Munchi's own fonts, without installing them on the laptop."""
    found = {}
    for file in (Path(__file__).parents[1] / "fonts").glob("*.ttf"):
        number = QFontDatabase.addApplicationFont(str(file))
        for family in QFontDatabase.applicationFontFamilies(number):
            found[family] = family
    return found


@lru_cache(maxsize=64)
def _font(size: float, weight: int, width: int, family: str) -> QFont:
    font = QFont(_families().get(family, "Segoe UI"))
    font.setPixelSize(max(round(size * SHARP), 1))
    if family == "Anek Latin":
        font.setVariableAxis(QFont.Tag("wght"), weight)
        font.setVariableAxis(QFont.Tag("wdth"), width)
    return font


def measure(cr, text, size, weight=500, width=100) -> float:
    return QFontMetricsF(_font(size, weight, width, "Anek Latin")).horizontalAdvance(text) / SHARP


def _rows(text: str, font: QFont, room: float | None, lines: int) -> list[str]:
    """Breaks the text into lines, and ends the last one with dots if there is no room."""
    metrics, parts = QFontMetricsF(font), text.split("\n")
    if room is None:
        return parts
    rows: list[str] = []
    for n, part in enumerate(parts):
        layout = QTextLayout(part, font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(room)
            start = line.textStart()
            if len(rows) == lines - 1:
                rest = part[start:] + (" " + " ".join(parts[n + 1:]) if n + 1 < len(parts) else "")
                layout.endLayout()
                return [*rows, metrics.elidedText(rest, Qt.ElideRight, room)]
            rows.append(part[start:start + line.textLength()].rstrip())
        layout.endLayout()
        if not part:
            rows.append("")
    return rows


@lru_cache(maxsize=160)
def _drawn(text, size, colour, weight, width, room, lines, family, align) -> tuple[cairo.ImageSurface, float, float]:
    font = _font(size, weight, width, family)
    metrics = QFontMetricsF(font)
    wide = room * SHARP if room else None
    rows = _rows(text, font, wide, lines)
    used = max((metrics.horizontalAdvance(row) for row in rows), default=0)
    high = metrics.height() * len(rows)
    canvas_wide = round((wide or used) + 4 * SHARP)
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, max(canvas_wide, 1), max(round(high + 2 * SHARP), 1))
    surface.flush()
    image = QImage(surface.get_data(), surface.get_width(), surface.get_height(), surface.get_stride(), QImage.Format_ARGB32_Premultiplied)
    pen = QPainter(image)
    pen.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    pen.setFont(font)
    pen.setPen(QColor.fromRgbF(*colour))
    for n, row in enumerate(rows):
        if wide:
            pen.drawText(QRectF(0, n * metrics.height(), wide, metrics.height()), int(SIDES[align] | Qt.AlignTop) | int(Qt.TextDontClip.value if hasattr(Qt.TextDontClip, "value") else Qt.TextDontClip), row)
        else:
            pen.drawText(QPointF(0, n * metrics.height() + metrics.ascent()), row)
    pen.end()
    surface.mark_dirty()
    return surface, used / SHARP, high / SHARP


def write(cr, text, x, y, size, colour, weight=500, width=100, max_width=None, lines=1, family="Anek Latin", alpha=1.0, align="left", middle=None):
    surface, wide, high = _drawn(str(text), float(size), tuple(round(c, 3) for c in colour), int(weight), int(width), float(max_width) if max_width else None, int(lines), family, align)
    if middle is not None:
        y = middle - high / 2
    cr.save()
    cr.translate(x, y)
    cr.scale(1 / SHARP, 1 / SHARP)
    cr.set_source_surface(surface, 0, 0)
    cr.paint_with_alpha(alpha)
    cr.restore()
    cr.new_path()
    return round(wide), round(high)
