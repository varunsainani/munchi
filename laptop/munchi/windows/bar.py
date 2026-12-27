"""The floating bar on Windows. It never takes focus and clicks pass straight through it."""

from __future__ import annotations

import sys
import time

import cairo
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication, QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from .. import paint
from ..paint import HEIGHT, WIDTH
from ..stage import Stage
from .desktop import Desktop

GAP = 18  # above the bottom edge of the screen


class _Cloth(QWidget):
    said = Signal(dict)
    gone = Signal()

    def __init__(self, bar: Bar):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.bar = bar
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Munchi")
        self.fit = 1.0
        self.setFixedSize(WIDTH, HEIGHT)

    def fit_into(self, room: int) -> None:
        """On a small screen the whole bar gets smaller."""
        fit = min(1.0, room / WIDTH)
        if fit != self.fit:
            self.fit = fit
            self.setFixedSize(round(WIDTH * fit), round(HEIGHT * fit))

    def paintEvent(self, _) -> None:  # noqa: N802  Qt's name
        sharp = self.devicePixelRatioF()
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, round(self.width() * sharp), round(self.height() * sharp))
        cr = cairo.Context(surface)
        cr.scale(sharp * self.fit, sharp * self.fit)
        paint.draw(cr, self.bar.model, time.monotonic(), list(self.bar.strips.values()))
        surface.flush()
        image = QImage(surface.get_data(), surface.get_width(), surface.get_height(), surface.get_stride(), QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(sharp)
        pen = QPainter(self)
        pen.setCompositionMode(QPainter.CompositionMode_Source)
        pen.drawImage(0, 0, image)
        pen.end()


class Bar(Stage):
    def __init__(self, on_ready=lambda: None):
        self.app = QApplication.instance() or QApplication(sys.argv[:1])
        self.app.setQuitOnLastWindowClosed(False)
        self.set_up(on_ready)
        self.cloth = _Cloth(self)
        self.cloth.said.connect(self._apply)
        self.cloth.gone.connect(self.app.quit)
        self.timer = QTimer(self.cloth)
        self.timer.setInterval(25)
        self.timer.timeout.connect(self._again)
        self._desk = Desktop()

    def run(self, _=()) -> int:
        self.place()
        QTimer.singleShot(0, lambda: self.on_ready())
        return self.app.exec()

    def _again(self) -> None:
        if not self._tick():
            self.timer.stop()
            self.cloth.hide()

    # What the stage needs

    def post(self, event: dict) -> None:
        """From any thread."""
        self.cloth.said.emit(event)

    def leave(self) -> None:
        """From any thread."""
        self.cloth.gone.emit()

    def place(self) -> None:
        """Sits at the bottom of the screen people are looking at: the one with the window in front."""
        front, screens = self._desk.active(), QGuiApplication.screens()
        screen = QGuiApplication.primaryScreen()
        if front:
            x, y, wide, high = self._desk.box(front.id)
            for one in screens:
                at, sharp = one.geometry(), one.devicePixelRatio()
                left, top = at.x(), at.y()  # Qt keeps the corner of each screen in real pixels
                if left <= x + wide // 2 < left + at.width() * sharp and top <= y + high // 2 < top + at.height() * sharp:
                    screen = one
        elif here := QGuiApplication.screenAt(QCursor.pos()):
            screen = here
        area = screen.availableGeometry()
        self.cloth.fit_into(area.width())
        self.cloth.move(area.x() + (area.width() - self.cloth.width()) // 2, area.y() + area.height() - self.cloth.height() - GAP)

    def redraw(self) -> None:
        self.cloth.update()

    def start_ticking(self) -> None:
        self.cloth.show()
        self.timer.start()
