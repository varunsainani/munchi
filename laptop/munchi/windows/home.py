"""Munchi's own window on Windows: the invite code or key, the phone, the Chrome profile, and how things stand.

The bar shows what Munchi does. This window is for setting it up once, and can be closed
afterwards. The small red band next to the clock brings it back.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import webbrowser
import winreg

import qrcode
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QScrollArea, QSystemTrayIcon, QVBoxLayout, QWidget

from .. import config, google, update
from ..profiles import profiles
from ..report import version
from .desktop import program
from .text import _families

MADDER, MARIGOLD, INDIGO, COTTON, PISTA, INK, LEAF = "#8C1C3B", "#F6A82B", "#163161", "#FFF4E3", "#CCE3A7", "#2B0B18", "#214F2E"
KEY_PAGE = "https://aistudio.google.com/apikey"
AUTOSTART = r"Software\Microsoft\Windows\CurrentVersion\Run"

LOOK = f"""
QWidget#home {{ background: {COTTON}; }}
QScrollArea#area {{ background: {COTTON}; border: none; }}
QLabel {{ color: {INK}; font-family: 'Anek Latin'; font-size: 16px; }}
QLabel#name {{ color: {MADDER}; font-family: 'Rozha One'; font-size: 44px; }}
QLabel#head {{ font-size: 19px; font-weight: 600; }}
QLabel#small {{ font-size: 13px; }}
QFrame#cloth {{ background: {MADDER}; border: 2px dashed {MARIGOLD}; border-radius: 22px; }}
QFrame#cloth QLabel {{ color: {COTTON}; }}
QLineEdit, QComboBox {{ background: white; color: {INK}; border: 2px solid {INDIGO}; border-radius: 10px; padding: 8px 12px; font-family: 'Anek Latin'; font-size: 15px; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {MARIGOLD}; }}
QPushButton {{ background: {INDIGO}; color: {COTTON}; border: none; border-radius: 10px; padding: 10px 18px; font-family: 'Anek Latin'; font-size: 15px; font-weight: 600; }}
QPushButton:hover {{ background: {MADDER}; }}
QPushButton:focus {{ outline: none; border: 2px solid {MARIGOLD}; }}
QPushButton#update {{ background: {MARIGOLD}; color: {INK}; }}
QPushButton#update:hover {{ background: {PISTA}; }}
QPushButton:disabled {{ background: {COTTON}; color: {INK}; border: 2px dashed {MARIGOLD}; }}
QPushButton#quiet {{ background: transparent; color: {MADDER}; text-decoration: underline; padding: 6px 0; }}
QCheckBox {{ color: {INK}; font-family: 'Anek Latin'; font-size: 15px; spacing: 10px; }}
"""


def band_icon(colour: str = MADDER) -> QIcon:
    """The band as a small picture: a ring of thread around a knot."""
    picture = QPixmap(64, 64)
    picture.fill(Qt.transparent)
    pen = QPainter(picture)
    pen.setRenderHint(QPainter.Antialiasing)
    pen.setPen(QPen(QColor(colour), 9))
    pen.drawEllipse(QRectF(8, 8, 48, 48))
    pen.setPen(Qt.NoPen)
    pen.setBrush(QColor(MARIGOLD))
    pen.drawEllipse(QRectF(22, 22, 20, 20))
    pen.end()
    return QIcon(picture)


def code_picture(words: str, side: int = 232) -> QPixmap:
    code = qrcode.QRCode(border=2)
    code.add_data(words)
    rows = code.get_matrix()
    picture = QPixmap(side, side)
    picture.fill(QColor("white"))
    pen, cell = QPainter(picture), side / len(rows)
    pen.setPen(Qt.NoPen)
    pen.setBrush(QColor(INK))
    for y, row in enumerate(rows):
        for x, dark in enumerate(row):
            if dark:
                pen.drawRect(QRectF(x * cell, y * cell, cell + 0.4, cell + 0.4))
    pen.end()
    return picture


def starts_with_windows() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART) as key:
            return bool(winreg.QueryValueEx(key, "Munchi")[0])
    except OSError:
        return False


def start_with_windows(on: bool) -> None:
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, AUTOSTART, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            program = f'"{sys.executable}" --quiet' if getattr(sys, "frozen", False) else f'"{sys.executable}" -m munchi --quiet'
            winreg.SetValueEx(key, "Munchi", 0, winreg.REG_SZ, program)
        else:
            try:
                winreg.DeleteValue(key, "Munchi")
            except FileNotFoundError:
                pass


class Home(QWidget):
    told = Signal(dict)
    checked = Signal(str, str)
    newer = Signal(object, str)  # the version that was found, or what went wrong
    fetched = Signal(float)

    def __init__(self, settings, pair_link, leave):
        super().__init__(None)
        _families()
        self.settings, self.pair_link, self.leave = settings, pair_link, leave
        self.setObjectName("home")
        self.setWindowTitle("Munchi")
        self.setWindowIcon(band_icon())
        self.setStyleSheet(LOOK)
        self.told.connect(self._hear)
        self.checked.connect(self._key_checked)
        self.newer.connect(self._looked)
        self.fetched.connect(lambda part: self.renew.setText(f"Fetching the new version: {round(part * 100)}%"))
        self.sheet = QWidget()  # everything is on it, and on a small screen it can be scrolled
        self.sheet.setObjectName("home")
        page = QHBoxLayout(self.sheet)
        page.setContentsMargins(34, 28, 34, 28)
        page.setSpacing(34)
        page.addLayout(self._left(), 1)
        page.addWidget(self._right())
        area = QScrollArea()
        area.setObjectName("area")
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setWidget(self.sheet)
        around = QVBoxLayout(self)
        around.setContentsMargins(0, 0, 0, 0)
        around.addWidget(area)
        self.setMinimumWidth(740)
        self.tray = QSystemTrayIcon(band_icon(), self)
        menu = QMenu()
        menu.addAction("Open Munchi", self.bring)
        menu.addAction("Quit", self.leave)
        self.tray.setContextMenu(menu)
        self._menu = menu  # Windows only borrows it
        self.tray.setToolTip("Munchi")
        self.tray.activated.connect(lambda why: self.bring() if why == QSystemTrayIcon.Trigger else None)
        self.tray.show()
        self._show_key()
        self._found, self._asked, self._told_about = None, False, ""
        self._clock = QTimer(self)
        self._clock.timeout.connect(self._look)
        if update.possible():
            self._clock.start(update.EVERY * 1000)
            QTimer.singleShot(4000, self._look)

    # What is on it

    def _label(self, text: str, name: str = "", wrap: bool = True) -> QLabel:
        label = QLabel(text)
        label.setObjectName(name)
        label.setWordWrap(wrap)
        return label

    def _left(self) -> QVBoxLayout:
        side = QVBoxLayout()
        side.setSpacing(10)
        side.addWidget(self._label("Munchi", "name"))
        side.addWidget(self._label("Speak into your phone. This computer does it."))
        self.renew = QPushButton()
        self.renew.setObjectName("update")
        self.renew.setCursor(Qt.PointingHandCursor)
        self.renew.clicked.connect(self._update)
        self.renew.hide()
        side.addWidget(self.renew)
        self.renew_state = self._label("", "small")
        self.renew_state.hide()
        side.addWidget(self.renew_state)
        side.addSpacing(10)
        side.addWidget(self._label("Your invite code", "head"))
        self.key_state = self._label("")
        side.addWidget(self.key_state)
        row = QHBoxLayout()
        self.key = QLineEdit()
        self.key.setPlaceholderText("Paste the key here")
        self.key.returnPressed.connect(self._save_key)
        self.save = QPushButton("Save")
        self.save.clicked.connect(self._save_key)
        row.addWidget(self.key, 1)
        row.addWidget(self.save)
        side.addLayout(row)
        get = QPushButton("No code? Use your own free Google key")
        get.setObjectName("quiet")
        get.setCursor(Qt.PointingHandCursor)
        get.clicked.connect(lambda: webbrowser.open(KEY_PAGE))
        side.addWidget(get, 0, Qt.AlignLeft)
        side.addSpacing(6)
        side.addWidget(self._label("Chrome profile to use", "head"))
        self.profile = QComboBox()
        known = [p.label for p in profiles()]
        self.profile.addItems(known or ["Open Chrome once, then start Munchi again" if program("chrome") else "Install Google Chrome first"])
        now = self.settings.get("CHROME_PROFILE") or self.settings.get("HANDS_PROFILES").split("|")[0].strip()
        if now in known:
            self.profile.setCurrentText(now)
        elif known:
            self._choose(known[0])
        self.profile.textActivated.connect(self._choose)
        side.addWidget(self.profile)
        side.addSpacing(6)
        self.auto = QCheckBox("Start Munchi with Windows")
        self.auto.setChecked(starts_with_windows())
        self.auto.toggled.connect(start_with_windows)
        side.addWidget(self.auto)
        self.report = QPushButton("Something doesn't work? Save a report")
        self.report.setObjectName("quiet")
        self.report.setCursor(Qt.PointingHandCursor)
        self.report.clicked.connect(self._save_report)
        side.addWidget(self.report, 0, Qt.AlignLeft)
        self.report_state = self._label("", "small")
        self.report_state.hide()
        side.addWidget(self.report_state)
        self.look = QPushButton(f"Version {version()}. Look for a new one")
        self.look.setObjectName("quiet")
        self.look.setCursor(Qt.PointingHandCursor)
        self.look.clicked.connect(lambda: self._look(asked=True))
        self.look.setVisible(update.possible())
        side.addWidget(self.look, 0, Qt.AlignLeft)
        side.addStretch(1)
        side.addWidget(self._label(
            "While Munchi listens, the sound from your phone goes to Google (with a code, by way of Munchi's server), and so does a picture of the screen when you ask what is on it. It never deletes, pays or types passwords.", "small"))
        return side

    def _right(self) -> QFrame:
        cloth = QFrame()
        cloth.setObjectName("cloth")
        cloth.setFixedWidth(320)
        inside = QVBoxLayout(cloth)
        inside.setContentsMargins(26, 24, 26, 24)
        inside.setSpacing(12)
        self.phone = self._label("Connect your phone", "head")
        inside.addWidget(self.phone)
        code = QLabel()
        code.setPixmap(code_picture(self.pair_link()))
        inside.addWidget(code, 0, Qt.AlignHCenter)
        self.hint = self._label("Open Munchi on your phone, tap “Scan the code” and point it here. Nobody else should see this code: it controls this computer.")
        inside.addWidget(self.hint)
        inside.addStretch(1)
        self.state = self._label("Starting", "small")
        inside.addWidget(self.state)
        return cloth

    # What happens

    def _choose(self, label: str) -> None:
        for name in ("CHROME_PROFILE", "HANDS_PROFILES"):
            self.settings.values[name] = label
            config.save_value(name, label)

    # New versions

    def _look(self, asked: bool = False) -> None:
        if self.renew.isVisible() and not self.renew.isEnabled():
            return  # one is on its way
        self._asked = asked

        def work():
            try:
                update.tidy()
                self.newer.emit(update.look(), "")
            except update.NoUpdate as problem:
                self.newer.emit(None, str(problem))

        threading.Thread(target=work, daemon=True).start()

    def _looked(self, found, problem: str) -> None:
        self._found = found or (self._found if problem else None)
        self.renew.setEnabled(True)
        self.renew.setVisible(bool(self._found))
        if self._found:
            self.renew.setText(f"Update to version {self._found.version}")
            self._say("A new version is here. Your code and your phone stay as they are." if not problem else problem)
            if self._told_about != self._found.version and not self.isVisible():
                self.tray.showMessage("Munchi", f"Version {self._found.version} is here. Open Munchi to update.", band_icon())
            self._told_about = self._found.version
        elif self._asked:
            self._say(problem or "You have the newest version.")
        else:
            self.renew_state.hide()
        QTimer.singleShot(0, self._fit)

    def _say(self, words: str) -> None:
        self.renew_state.setText(words)
        self.renew_state.show()
        QTimer.singleShot(0, self._fit)

    def _update(self) -> None:
        found = self._found
        self.renew.setEnabled(False)
        self._say("Munchi closes for a moment and comes back by itself.")

        def work():
            try:
                update.install(update.fetch(found, self.fetched.emit))
            except (update.NoUpdate, OSError) as problem:
                self.newer.emit(None, str(problem) if isinstance(problem, update.NoUpdate) else "The new version could not be started. Try again in a moment.")
            else:
                self.leave()

        threading.Thread(target=work, daemon=True).start()

    def _save_report(self) -> None:
        from ..report import save

        try:
            place = save()
        except OSError as error:
            words = f"The report could not be saved: {error.strerror or type(error).__name__}"
        else:
            words = "“Munchi report” is on your desktop. Send it to the person who gave you Munchi. Messages, addresses and keys are left out."
            subprocess.Popen(["explorer.exe", "/select,", str(place)])
        self.report_state.setText(words)
        self.report_state.show()
        QTimer.singleShot(0, self._fit)

    def _show_key(self) -> None:
        own, code = self.settings.has("GEMINI_API_KEY"), google.invited(self.settings)
        self.key_state.setText("Your own Google key works and stays on this computer." if own else "Your code works." if code
                               else "Paste the code you were given, such as MUNCHI-7K2P-M9QX. A Google key works here too.")
        self.key.setPlaceholderText("Paste another one to change it" if own or code else "Code or key")
        QTimer.singleShot(0, self._fit)

    def _save_key(self) -> None:
        typed = self.key.text().strip()
        if not typed:
            return
        self.save.setEnabled(False)
        code = google.tidy_code(typed)
        self.key_state.setText("Checking the code" if code else "Checking the key with Google")

        def check():
            from ..__main__ import key_problem

            self.checked.emit(code or typed, google.code_problem(self.settings, code)[0] if code else key_problem("GEMINI_API_KEY", typed))

        threading.Thread(target=check, daemon=True).start()

    def _key_checked(self, typed: str, problem: str) -> None:
        self.save.setEnabled(True)
        if problem:
            self.key_state.setText(problem)
            QTimer.singleShot(0, self._fit)
            return
        kept = {"INVITE_CODE": typed, "GEMINI_API_KEY": ""} if google.tidy_code(typed) else {"GEMINI_API_KEY": typed}
        for name, value in kept.items():
            self.settings.values[name] = value
            config.save_value(name, value)
        self.key.clear()
        self._show_key()

    def tell(self, event: dict) -> None:
        """What Munchi reports, from any thread."""
        if event.get("t") in ("phone", "model", "state"):
            self.told.emit(event)

    def _hear(self, event: dict) -> None:
        if event["t"] == "phone":
            on = event["on"]
            self.phone.setText("Your phone is connected" if on else "Connect your phone")
            self.hint.setText("Tap the big button on it and speak. You can close this window: Munchi stays next to the clock." if on
                              else "Open Munchi on your phone, tap “Scan the code” and point it here. Nobody else should see this code: it controls this computer.")
        elif event["t"] == "model":
            self.state.setText(f"Fetching the speech model: {round(event['part'] * 100)}%. You can use Munchi already." if event["part"] < 1 else "Ready")
        elif event.get("j") is None and event["s"] in ("starting", "idle"):
            self.state.setText("Starting" if event["s"] == "starting" else "Ready")

    def _fit(self) -> None:
        """Lines come and go, and the window grows with them, as far as the screen allows."""
        page = self.sheet.layout()
        page.activate()
        needed = max(page.totalHeightForWidth(self.width()), page.totalMinimumSize().height())
        room = self.screen().availableGeometry()
        frame = self.frameGeometry().height() - self.height()
        self.resize(self.width(), min(needed, room.height() - frame))
        if self.frameGeometry().bottom() > room.bottom():
            self.move(self.x(), max(room.top(), room.bottom() - self.frameGeometry().height()))

    def bring(self) -> None:
        self.show()
        QTimer.singleShot(0, self._fit)
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event) -> None:  # noqa: N802  Qt's name
        event.ignore()
        self.hide()
