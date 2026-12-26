"""MisterOperator Manager: the window."""
import os
import random
import re
import sys
import tempfile
import threading
import traceback

from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtCore import Qt

from . import __version__, cabinet, card, games, setup, target

HERE = os.path.dirname(os.path.abspath(__file__))
W = QtWidgets

STYLE = """
* { font-size: 10pt; color: #DEE2E0; }
QMainWindow, QDialog, QMessageBox, #page, QScrollArea, #scroll { background: #1A1C1B; }
#side { background: #121413; }
#side QPushButton { text-align: left; padding: 12px 18px; border: none; border-left: 4px solid transparent;
  background: transparent; font-size: 11pt; }
#side QPushButton:hover { background: #1F2321; }
#side QPushButton:checked { background: #232826; border-left: 4px solid #289655; color: #FFFFFF; font-weight: bold; }
#h1 { font-size: 17pt; font-weight: bold; color: #FFFFFF; }
#dim { color: #9BA5A0; }
#warn { color: #F0C060; }
#now { font-size: 14pt; font-weight: bold; color: #FFFFFF; }
QGroupBox { border: 1px solid #333A37; border-radius: 6px; margin-top: 12px; padding: 10px 8px 6px 8px; background: #1F2221; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 5px; color: #5FCB8B; font-weight: bold; }
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTableWidget, QListWidget { background: #121413; border: 1px solid #3A423E;
  border-radius: 4px; padding: 5px; selection-background-color: #289655; selection-color: #FFFFFF; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border: 1px solid #289655; }
QComboBox QAbstractItemView { background: #121413; selection-background-color: #289655; border: 1px solid #3A423E; }
QPushButton { background: #2E3532; border: 1px solid #414A46; border-radius: 4px; padding: 6px 14px; }
QPushButton:hover { background: #39423E; }
QPushButton:focus { border: 1px solid #5FCB8B; }
QPushButton:disabled, QCheckBox:disabled, QRadioButton:disabled, QLineEdit:disabled, QComboBox:disabled { color: #69716D; }
QPushButton#go { background: #289655; border: 1px solid #289655; color: #FFFFFF; font-weight: bold; padding: 9px 26px; }
QPushButton#go:hover { background: #31AD64; }
QPushButton#go:disabled { background: #26352C; border-color: #26352C; color: #7F8C85; }
QPushButton#danger { background: #7A2E2A; border-color: #7A2E2A; color: #FFFFFF; font-weight: bold; padding: 9px 26px; }
QPushButton#danger:disabled { background: #352524; border-color: #352524; color: #8C7F7E; }
QProgressBar { background: #121413; border: 1px solid #3A423E; border-radius: 4px; text-align: center; min-height: 20px; }
QProgressBar::chunk { background: #289655; border-radius: 3px; }
QHeaderView::section { background: #2A2F2D; border: none; padding: 6px; font-weight: bold; }
QTableWidget { gridline-color: #2A2F2D; padding: 0; }
QTabWidget::pane { border: 1px solid #333A37; }
QTabBar::tab { background: #232826; padding: 8px 18px; }
QTabBar::tab:selected { background: #289655; color: #FFFFFF; }
QScrollBar { background: #1A1C1B; width: 12px; height: 12px; border: none; }
QScrollBar::handle { background: #3F4A45; border-radius: 4px; min-height: 28px; min-width: 28px; margin: 2px; }
QScrollBar::handle:hover { background: #289655; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: none; border: none; width: 0; height: 0; }
QCheckBox::indicator, QRadioButton::indicator { width: 15px; height: 15px; border: 1px solid #66716C; background: #121413; border-radius: 3px; }
QRadioButton::indicator { border-radius: 8px; }
QCheckBox::indicator:checked { background: #289655; border: 1px solid #5FCB8B; image: url(@TICK@); }
QRadioButton::indicator:checked { border: 1px solid #5FCB8B; background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
  stop:0 #5FCB8B, stop:0.5 #5FCB8B, stop:0.6 #121413, stop:1 #121413); }
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled { border-color: #3A423E; }
QToolTip { background: #2A2F2D; color: #FFFFFF; border: 1px solid #414A46; }
"""


STYLE = STYLE.replace("@TICK@", os.path.join(HERE, "tick.png").replace("\\", "/"))


def dark():
    p = QtGui.QPalette()
    for r, c in ((p.Window, "#1A1C1B"), (p.Base, "#121413"), (p.AlternateBase, "#1F2221"), (p.Button, "#2E3532"),
                 (p.Text, "#DEE2E0"), (p.WindowText, "#DEE2E0"), (p.ButtonText, "#DEE2E0"), (p.Highlight, "#289655"),
                 (p.HighlightedText, "#FFFFFF"), (p.ToolTipBase, "#2A2F2D"), (p.ToolTipText, "#FFFFFF"),
                 (p.PlaceholderText, "#7D8782")):
        p.setColor(r, QtGui.QColor(c))
    return p


class Job(QtCore.QThread):
    """Runs fn(job) in the background. job.progress(p, text), job.say(line), job.stopped()"""
    progressed = QtCore.pyqtSignal(float, str)
    said = QtCore.pyqtSignal(object)
    ok = QtCore.pyqtSignal(object)
    failed = QtCore.pyqtSignal(str)

    def __init__(self, parent, fn, done=None, fail=None):
        super().__init__(parent)
        self.fn, self._stop = fn, threading.Event()
        if done:
            self.ok.connect(done)
        if fail:
            self.failed.connect(fail)
        self.finished.connect(self.deleteLater)

    def progress(self, p, text=""):
        self.progressed.emit(p, text)

    def say(self, x):
        self.said.emit(x)

    def stopped(self):
        return self._stop.is_set()

    def stop(self):
        self._stop.set()

    def run(self):
        try:
            self.ok.emit(self.fn(self))
        except Exception as e:
            if not isinstance(e, (card.CardError, setup.SetupError, target.TargetError, cabinet.CabinetError, OSError, ValueError)):
                traceback.print_exc()
            self.failed.emit(str(e) or repr(e))


def label(text, name=None, wrap=True):
    x = W.QLabel(text)
    x.setWordWrap(wrap)
    if name:
        x.setObjectName(name)
    return x


def button(text, fn, name=None, tip=None):
    b = W.QPushButton(text)
    b.clicked.connect(lambda: fn())
    if name:
        b.setObjectName(name)
    if tip:
        b.setToolTip(tip)
    return b


def row(*items, stretch=True):
    h = W.QHBoxLayout()
    for i in items:
        h.addLayout(i) if isinstance(i, W.QLayout) else h.addWidget(i)
    if stretch:
        h.addStretch(1)
    return h


class Folder(W.QWidget):
    """A folder box with a Browse button."""
    changed = QtCore.pyqtSignal(str)

    def __init__(self, hint="", title="Choose a folder"):
        super().__init__()
        h = W.QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        self.box = W.QLineEdit()
        self.box.setPlaceholderText(hint)
        self.title = title
        h.addWidget(self.box, 1)
        h.addWidget(button("Browse…", self.pick))
        self.box.textChanged.connect(self.changed)

    def pick(self):
        d = W.QFileDialog.getExistingDirectory(self, self.title, self.text() or os.path.expanduser("~"))
        if d:
            self.box.setText(os.path.normpath(d))

    def text(self):
        return self.box.text().strip()

    def set(self, t):
        self.box.setText(t)


class Page(W.QWidget):
    def __init__(self, app, title, blurb):
        super().__init__()
        self.app, self.job = app, None
        self.setObjectName("page")
        self.v = W.QVBoxLayout(self)
        self.v.setContentsMargins(22, 16, 22, 16)
        self.v.addWidget(label(title, "h1"))
        self.v.addWidget(label(blurb, "dim"))

    def shown(self):
        pass

    def run(self, fn, done, bar=None, say=None, busy=()):
        """Start a background job; `busy` widgets are switched off until it ends."""
        if self.job:
            return
        for b in busy:
            b.setEnabled(False)

        def end():
            self.job = None
            for b in busy:
                b.setEnabled(True)

        def ok(r):
            end()
            done(r)

        def fail(m):
            end()
            if bar:
                bar.setValue(0)
                bar.setFormat("Stopped" if m.startswith("Stopped") else "Didn't finish")
            W.QMessageBox.warning(self, "MisterOperator Manager", m)
        self.job = Job(self, fn, ok, fail)
        if bar:
            bar.setRange(0, 1000)
            bar.setValue(0)
            self.job.progressed.connect(lambda p, t: (bar.setValue(int(p * 1000)), bar.setFormat(t.replace("%", "%%") + "   %p%")))
        if say:
            self.job.said.connect(say)
        self.job.start()

    def stop(self):
        if self.job:
            self.job.stop()


# ============================================================================ SD card
class CardPage(Page):
    def __init__(self, app):
        super().__init__(app, "Set up an SD card",
                         "Makes a card that boots straight into MisterOperator, with your games, Wi-Fi and settings already on it.")
        inner = W.QWidget()
        inner.setObjectName("scroll")
        g = W.QVBoxLayout(inner)
        g.setContentsMargins(0, 0, 8, 0)
        sc = W.QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(W.QFrame.NoFrame)
        sc.setWidget(inner)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.v.addWidget(sc, 1)

        b = W.QGroupBox("1. The card")
        f = W.QVBoxLayout(b)
        self.fresh = W.QRadioButton("New card: erase it and install MiSTer")
        self.keep = W.QRadioButton("The card already has MiSTer on it: keep everything and add or update MisterOperator")
        self.fresh.setChecked(True)
        f.addWidget(self.fresh)
        self.cards = W.QComboBox()
        self.cards.setMinimumWidth(300)
        self.re = button("Look again", self.refresh)
        self.cardrow = W.QWidget()
        h = W.QHBoxLayout(self.cardrow)
        h.setContentsMargins(24, 0, 0, 0)
        h.addWidget(self.cards, 1)
        h.addWidget(self.re)
        f.addWidget(self.cardrow)
        f.addWidget(self.keep)
        self.where = Folder("The card's drive or folder", "Choose the card")
        self.where.layout().setContentsMargins(24, 0, 0, 0)
        f.addWidget(self.where)
        self.fresh.toggled.connect(self.mode)
        g.addWidget(b)

        b = W.QGroupBox("2. The cabinet")
        f = W.QFormLayout(b)
        self.title = W.QLineEdit("ARCADE")
        self.title.setMaxLength(24)
        f.addRow("Heading on the game list", self.title)
        self.screen = W.QComboBox()
        for t, k in (("Landscape", "yoko"), ("Vertical, turned clockwise (lists vertical games only)", "tate_cw"),
                     ("Vertical, turned anticlockwise (lists vertical games only)", "tate_ccw")):
            self.screen.addItem(t, k)
        f.addRow("Monitor is mounted", self.screen)
        self.crt = W.QComboBox()
        self.crt.addItems(["15 kHz arcade monitor or CRT (analog output)", "HDMI screen"])
        self.csync = W.QCheckBox("Composite sync (SCART, JAMMA)")
        self.crt.currentIndexChanged.connect(lambda i: self.csync.setEnabled(i == 0))
        f.addRow("Screen type", row(self.crt, self.csync))
        g.addWidget(b)

        b = W.QGroupBox("3. Network (leave Wi-Fi blank for a network cable)")
        f = W.QFormLayout(b)
        self.ssid, self.pw = W.QLineEdit(), W.QLineEdit()
        self.pw.setEchoMode(W.QLineEdit.Password)
        self.country = W.QLineEdit("AU")
        self.country.setMaxLength(2)
        self.country.setFixedWidth(50)
        show = W.QCheckBox("Show")
        show.toggled.connect(lambda on: self.pw.setEchoMode(W.QLineEdit.Normal if on else W.QLineEdit.Password))
        f.addRow("Wi-Fi name", self.ssid)
        h = row(self.pw, show, label("Country", wrap=False), self.country, stretch=False)
        h.setStretch(0, 1)
        f.addRow("Wi-Fi password", h)
        self.remote = W.QCheckBox("Let this program and phones control the cabinet, with PIN")
        self.remote.setChecked(True)
        self.pin = W.QLineEdit("%06d" % random.SystemRandom().randrange(1000000))
        self.pin.setFixedWidth(90)
        self.pin.setMaxLength(8)
        self.pin.setValidator(QtGui.QRegExpValidator(QtCore.QRegExp(r"\d{4,8}")))
        self.remote.toggled.connect(self.pin.setEnabled)
        f.addRow("Remote control", row(self.remote, self.pin))
        g.addWidget(b)

        b = W.QGroupBox("4. Games (optional, you can add them later)")
        f = W.QFormLayout(b)
        self.games = Folder("Folder with your .mra and .mgl files", "Choose the games folder")
        self.art = Folder("Folder with the .rgb pictures (filled in for a folder made on the Games page)", "Choose the art folder")
        self.roms = Folder("Folder with your ROM .zip files", "Choose the ROM folder")
        self.games.changed.connect(self.guess_art)
        self.only = W.QCheckBox("List only these games, not everything MiSTer's updater downloads")
        self.only.setChecked(True)
        f.addRow("Games", self.games)
        f.addRow("Pictures", self.art)
        f.addRow("ROMs", self.roms)
        f.addRow("", self.only)
        g.addWidget(b)
        g.addStretch(1)

        self.bar = W.QProgressBar()
        self.bar.setFormat("")
        self.go = button("Set up the card", self.start, "go")
        self.halt = button("Stop", self.stop)
        self.halt.setEnabled(False)
        h = W.QHBoxLayout()
        h.addWidget(self.bar, 1)
        h.addWidget(self.halt)
        h.addWidget(self.go)
        self.v.addLayout(h)
        self.mode()

    def shown(self):
        if not self.cards.count():
            self.refresh()

    def mode(self):
        new = self.fresh.isChecked()
        self.cardrow.setEnabled(new)
        self.where.setEnabled(not new)
        self.go.setObjectName("danger" if new else "go")
        self.go.setText("Erase and set up the card" if new else "Install on the card")
        self.go.style().unpolish(self.go)
        self.go.style().polish(self.go)

    def refresh(self):
        self.cards.clear()
        try:
            found = card.list_cards()
        except OSError:
            found = []
        for c in found:
            at = " at " + ", ".join(c["mounts"]) if c["mounts"] else ""
            self.cards.addItem("%s   %s%s" % (card.human(c["size"]), c["name"], at), c)
        if not found:
            self.cards.addItem("No SD card found. Put one in, then press Look again.", None)
        for c in found:
            for m in c["mounts"]:
                if os.path.exists(os.path.join(m, "menu.rbf")) and not self.where.text():
                    self.where.set(m)

    def guess_art(self, d):
        a = os.path.join(os.path.dirname(d.rstrip("/\\")), "art")
        if os.path.isdir(a):
            self.art.set(a)

    def start(self):
        new, c = self.fresh.isChecked(), self.cards.currentData()
        pin = self.pin.text()
        bad = None
        if new and not c:
            bad = "Put an SD card in, press Look again, and choose it."
        elif not new and not os.path.exists(os.path.join(self.where.text() or "?", "MiSTer")):
            bad = "That folder isn't a MiSTer card (there's no MiSTer file in it). Choose the card's top folder."
        elif self.remote.isChecked() and not re.match(r"^\d{4,8}$", pin):
            bad = "The PIN needs 4 to 8 digits."
        elif self.pw.text() and not self.ssid.text().strip():
            bad = "Type the Wi-Fi name as well as its password."
        elif self.ssid.text().strip() and self.pw.text() and not 8 <= len(self.pw.text()) <= 63:
            bad = "A Wi-Fi password has 8 to 63 characters."
        for x, n in ((self.games, "games"), (self.art, "pictures"), (self.roms, "ROMs")):
            if x.text() and not os.path.isdir(x.text()):
                bad = bad or "The %s folder doesn't exist." % n
        if bad:
            W.QMessageBox.information(self, "MisterOperator Manager", bad)
            return
        if new and not EraseDialog(self, c).exec_():
            return
        opt = {"title": self.title.text().strip().upper(), "screen": self.screen.currentData(),
               "crt": self.crt.currentIndex() == 0, "csync": self.csync.isChecked(), "ssid": self.ssid.text().strip(),
               "password": self.pw.text(), "country": self.country.text().strip(), "remote": self.remote.isChecked(),
               "pin": pin, "games": self.games.text(), "art": self.art.text(), "roms": self.roms.text(),
               "only_these": self.only.isChecked()}
        where = self.where.text()

        def work(job):
            # everything is downloaded before the card is touched
            job.progress(0, "Downloading MisterOperator")
            ver, opt["kiosk_zip"] = setup.kiosk_release()
            root = where
            if new:
                opt["mister_files"] = setup.mister_files(lambda p, m: job.progress(0.35 * p, m), job.stopped)
                if job.stopped():
                    raise setup.SetupError("Stopped. The card wasn't touched.")
                with tempfile.TemporaryDirectory() as tmp:
                    card.format_card(c, os.path.join(opt["mister_files"], "linux", "uboot.img"), tmp,
                                     lambda p, m: job.progress(0.35 + 0.1 * p, m))
                job.progress(0.46, "Waiting for the card")
                root = card.wait_mounted(c)
            t = target.CardTarget(root)
            notes = setup.prepare(t, opt, lambda p, m: job.progress(0.48 + 0.5 * p, m), job.stopped, fresh=new)
            job.progress(0.99, "Finishing writing to the card (this can take a minute)")
            t.close()
            return ver, notes, card.eject(root)

        self.halt.setEnabled(True)
        self.run(work, self.done, self.bar, busy=(self.go, self.re))
        self.job.finished.connect(lambda: self.halt.setEnabled(False))

    def done(self, r):
        ver, notes, out = r
        self.bar.setValue(1000)
        self.bar.setFormat("The card is ready")
        t = "MisterOperator %s is on the card.%s\n\n" % (ver, " " + "; ".join(notes) + "." if notes else "")
        t += "You can take the card out now." if out else "Use your computer's \"Eject\" or \"Safely remove\" before taking the card out."
        if self.fresh.isChecked():
            t += ("\n\nNext:\n1. Put it in the MiSTer and switch on. It asks for the MENU button, then the OPERATOR button.\n"
                  "2. On this program's Cabinet page, press Find cabinets and connect%s.\n"
                  "3. Press \"Update MiSTer and cores\" there. Games can't start until that has downloaded the cores."
                  % (" (PIN %s)" % self.pin.text() if self.remote.isChecked() else ""))
            if self.remote.isChecked():
                self.app.cab.pin.setText(self.pin.text())
        W.QMessageBox.information(self, "The card is ready", t)
        self.refresh()


class EraseDialog(W.QDialog):
    def __init__(self, parent, c):
        super().__init__(parent)
        self.setWindowTitle("Erase this card?")
        self.setMinimumWidth(480)
        v = W.QVBoxLayout(self)
        v.addWidget(label("Everything on this card will be erased", "h1"))
        inside = []
        for m in c["mounts"]:
            try:
                inside += [x for x in sorted(os.listdir(m)) if not x.startswith((".", "$", "System Volume"))]
            except OSError:
                pass
        t = "Card:  %s, %s\nPlace:  %s" % (c["name"], card.human(c["size"]), ", ".join(c["mounts"]) or c["id"])
        if inside:
            t += "\nOn it now:  " + ", ".join(inside[:8]) + (" and %d more" % (len(inside) - 8) if len(inside) > 8 else "")
        v.addWidget(label(t))
        v.addWidget(label("This can't be undone. Type ERASE to go ahead.", "warn"))
        self.box = W.QLineEdit()
        v.addWidget(self.box)
        self.yes = button("Erase the card", self.accept, "danger")
        self.yes.setEnabled(False)
        self.box.textChanged.connect(lambda x: self.yes.setEnabled(x.strip().upper() == "ERASE"))
        h = W.QHBoxLayout()
        h.addStretch(1)
        no = button("Cancel", self.reject)
        no.setDefault(True)
        h.addWidget(no)
        h.addWidget(self.yes)
        v.addLayout(h)


# ============================================================================ Games
class GamesPage(Page):
    def __init__(self, app):
        super().__init__(app, "Games", "Fills in each game's name, year, maker and genre from MAME, and gets a screenshot for "
                                       "the kiosk's list. Your original files are never changed.")
        b = W.QGroupBox("Folders")
        f = W.QFormLayout(b)
        self.src = Folder("Folder with .mra and .mgl files", "Choose the games folder")
        self.dst = Folder("Where the finished files go", "Choose the output folder")
        self.src.changed.connect(lambda d: self.dst.set(os.path.join(os.path.normpath(d), "Processed") if d.strip() else ""))
        self.sub = W.QCheckBox("Include subfolders")
        f.addRow("Games", self.src)
        f.addRow("Save to", self.dst)
        f.addRow("", self.sub)
        self.v.addWidget(b)
        self.c1 = W.QCheckBox("Names, years and makers")
        self.c2 = W.QCheckBox("Genres")
        self.c3 = W.QCheckBox("Screenshots and kiosk pictures")
        for c in (self.c1, self.c2, self.c3):
            c.setChecked(True)
        self.go = button("Process games", self.start, "go")
        self.halt = button("Stop", self.stop)
        self.halt.setEnabled(False)
        h = row(self.c1, self.c2, self.c3)
        h.addWidget(self.halt)
        h.addWidget(self.go)
        self.v.addLayout(h)
        self.bar = W.QProgressBar()
        self.bar.setFormat("")
        self.v.addWidget(self.bar)
        self.t = W.QTableWidget(0, 5)
        self.t.setHorizontalHeaderLabels(["File", "Name", "Genre", "Picture", "Changes"])
        self.t.verticalHeader().hide()
        self.t.setEditTriggers(W.QTableWidget.NoEditTriggers)
        self.t.setSelectionBehavior(W.QTableWidget.SelectRows)
        hh = self.t.horizontalHeader()
        for i, w in enumerate((230, 230, 120, 130)):
            self.t.setColumnWidth(i, w)
        hh.setStretchLastSection(True)
        self.v.addWidget(self.t, 1)
        self.sum = label("", "dim")
        self.openb = button("Open folder", lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(self.dst.text())))
        self.send = button("Send to the cabinet or a card…", self.send_on)
        for x in (self.openb, self.send):
            x.setEnabled(False)
        h = W.QHBoxLayout()
        h.addWidget(self.sum, 1)
        h.addWidget(self.openb)
        h.addWidget(self.send)
        self.v.addLayout(h)

    def start(self):
        src, dst = self.src.text(), self.dst.text()
        if not os.path.isdir(src) or not dst:
            W.QMessageBox.information(self, "Games", "Choose the folder with your games, and where to save the finished files.")
            return
        kw = dict(names=self.c1.isChecked(), genres=self.c2.isChecked(), pictures=self.c3.isChecked(),
                  subfolders=self.sub.isChecked())
        self.t.setRowCount(0)

        def work(job):
            job.progress(0, "Loading the MAME list")
            data = self.app.gamedata()

            def prog(i, n, r):
                job.progress(i / n, "%d of %d" % (i, n))
                job.say(r)
            rows = games.process_folder(data, src, dst, progress=prog, stop=job.stopped, **kw)
            if not rows:
                raise ValueError("There are no .mra or .mgl files in that folder." if not job.stopped() else "Stopped.")
            return rows
        self.halt.setEnabled(True)
        self.run(work, self.done, self.bar, self.add, busy=(self.go,))
        self.job.finished.connect(lambda: self.halt.setEnabled(False))

    def add(self, r):
        n = self.t.rowCount()
        self.t.insertRow(n)
        ch = r["error"] or "; ".join(r["changes"]) or "already right"
        for i, x in enumerate((r["file"], r["title"], r["genre"], r["picture"], ch)):
            it = W.QTableWidgetItem(x)
            it.setToolTip(x)
            if (i == 4 and r["error"]) or (i == 3 and x in ("none found", "download failed", "no internet")):
                it.setForeground(QtGui.QColor("#F0C060"))
            self.t.setItem(n, i, it)
        if n % 10 == 0:
            self.t.scrollToBottom()

    def done(self, rows):
        pics = sum(r["picture"] in ("downloaded", "yours / already there") for r in rows)
        s = "%d games, %d updated" % (len(rows), sum(bool(r["changes"]) for r in rows))
        if self.c3.isChecked():
            s += ", %d with a picture" % pics
        bad = sum(bool(r["error"]) for r in rows)
        if bad:
            s += ", %d with a problem (see the list)" % bad
        self.sum.setText(s + ". Everything is listed in Changes.csv.")
        self.bar.setFormat("Finished")
        self.openb.setEnabled(True)
        self.send.setEnabled(True)

    def send_on(self):
        SendDialog(self, self.app, os.path.join(self.dst.text(), "Games"), os.path.join(self.dst.text(), "art")).exec_()


class SendDialog(W.QDialog):
    """Copy games, pictures and ROMs to a card or a cabinet."""

    def __init__(self, parent, app, gdir="", art=""):
        super().__init__(parent)
        self.app, self.job = app, None
        self.setWindowTitle("Send games")
        self.setMinimumWidth(620)
        v = W.QVBoxLayout(self)
        f = W.QFormLayout()
        self.to = W.QComboBox()
        self.to.addItems(["The cabinet on the network", "An SD card in this computer"])
        self.where = Folder("The card's drive or folder", "Choose the card")
        self.where.hide()
        self.to.currentIndexChanged.connect(lambda i: self.where.setVisible(i == 1))
        self.g, self.a, self.r = Folder("Folder with .mra and .mgl files"), Folder("Folder with .rgb files"), \
            Folder("Folder with ROM .zip files (optional)")
        self.g.set(gdir)
        self.a.set(art)
        self.only = W.QCheckBox("List only the games sent from here")
        self.only.setChecked(True)
        f.addRow("Send to", self.to)
        f.addRow("", self.where)
        f.addRow("Games", self.g)
        f.addRow("Pictures", self.a)
        f.addRow("ROMs", self.r)
        f.addRow("", self.only)
        v.addLayout(f)
        self.bar = W.QProgressBar()
        self.bar.setFormat("")
        v.addWidget(self.bar)
        self.go = button("Send", self.start, "go")
        self.no = button("Close", self.reject)
        h = W.QHBoxLayout()
        h.addStretch(1)
        h.addWidget(self.no)
        h.addWidget(self.go)
        v.addLayout(h)

    def reject(self):
        if self.job:
            self.job.stop()
        else:
            super().reject()

    def start(self):
        gdir, art, roms = self.g.text(), self.a.text(), self.r.text()
        for d in (gdir, art, roms):
            if d and not os.path.isdir(d):
                W.QMessageBox.information(self, "Send games", "This folder doesn't exist:\n" + d)
                return
        net = self.to.currentIndex() == 0
        if net:
            get = self.app.cab.net_opener()
            if not get:
                W.QMessageBox.information(self, "Send games", "Type the cabinet's address on the Cabinet page first.")
                return
        else:
            root = self.where.text()
            if not os.path.exists(os.path.join(root or "?", "arcade_kiosk", "kiosk.ini")):
                W.QMessageBox.information(self, "Send games", "That isn't a card with MisterOperator on it.")
                return
            get = lambda: target.CardTarget(root)
        only = self.only.isChecked()

        def work(job):
            job.progress(0, "Connecting")
            t = get()
            try:
                todo, names = setup.plan_games(gdir, art, roms)
                if not todo:
                    raise setup.SetupError("There's nothing to send in those folders.")
                have = set(n.lower() for n in t.names("games/mame")) | {os.path.basename(b).lower() for _, b in todo}
                need = setup.needed_roms(gdir, names) if gdir else {}
                n = setup.copy_games(t, todo, names, only, job.progress, job.stopped)
                missing = sorted(g for z, gs in need.items()
                                 if not any(x.strip().lower().rsplit("/", 1)[-1] in have for x in z.split("|")) for g in gs)
                if net and names:
                    t.run("python3 /media/fat/arcade_kiosk/arcadekiosk.py --rescan; /media/fat/arcade_kiosk/run.sh restart")
                return n, len(names), sorted(set(missing))
            finally:
                t.close()

        def end():
            self.job = None
            self.go.setEnabled(True)
            self.no.setText("Close")

        def ok(r):
            end()
            self.bar.setValue(1000)
            self.bar.setFormat("Sent")
            m = "%d files sent (%d games)." % r[:2]
            if r[2]:
                m += "\n\n%d games have no ROM .zip in games/mame, so they won't start until you add it:\n%s" % (
                    len(r[2]), "\n".join(r[2][:12]) + ("\n…" if len(r[2]) > 12 else ""))
            W.QMessageBox.information(self, "Send games", m)

        def fail(m):
            end()
            self.bar.setFormat("Didn't finish")
            W.QMessageBox.warning(self, "Send games", m)
        self.go.setEnabled(False)
        self.no.setText("Stop")
        self.bar.setRange(0, 1000)
        self.job = Job(self, work, ok, fail)
        self.job.progressed.connect(lambda p, t: (self.bar.setValue(int(p * 1000)), self.bar.setFormat(t.replace("%", "%%"))))
        self.job.start()


# ============================================================================ Settings
def secs(*v):
    names = {0: "Off"}
    return [(str(x), names.get(x) or ("%d min" % (x // 60) if x >= 60 and x % 60 == 0 else "%d s" % x)) for x in v]


FRIENDLY = [
    ("Game list", [
        ("title", "Heading", None),
        ("orientation", "Games to show", [("all", "All"), ("horizontal", "Horizontal only"), ("vertical", "Vertical only")]),
        ("theme", "Theme", [("green", "Green"), ("phosphor", "Phosphor"), ("classic", "Classic")]),
        ("screen", "Monitor", [("yoko", "Landscape"), ("tate_cw", "Vertical, clockwise"), ("tate_ccw", "Vertical, anticlockwise")]),
        ("exclude_genres", "Hide these genres", None),
        ("game_list", "Only list games in this file", None)]),
    ("Play", [
        ("game_idle_exit_s", "Quit an untouched game after", secs(0, 120, 180, 300, 600, 900)),
        ("menu_hold_ms", "MENU button quits", [("0", "At once"), ("500", "Held 0.5 s"), ("800", "Held 0.8 s"), ("1500", "Held 1.5 s")]),
        ("coin_delay_s", "Held credits go in after", secs(5, 10, 20, 30, 45, 60)),
        ("max_credits", "Most credits held", [(str(i), str(i)) for i in (1, 3, 5, 9, 20)]),
        ("save_nvram", "Save high scores", [("always", "Every time"), ("once", "Once per game"), ("off", "Never")])]),
    ("Demos", [
        ("attract_idle_s", "Start demos after", secs(0, 30, 60, 120, 180, 300, 600)),
        ("attract_game_s", "Length of each demo", secs(30, 60, 90, 120, 180)),
        ("attract_mute", "Demo sound", [("0", "On"), ("1", "Muted")])]),
    ("Cabinet", [
        ("remote", "Remote control", [("0", "Off"), ("1", "On")]),
        ("remote_pin", "Remote control PIN", None),
        ("auto_update", "Update by itself", [("0", "No"), ("1", "Yes, when nobody's playing")]),
        ("lock_on_boot", "Start locked", [("1", "Yes"), ("0", "No")])]),
]


class SettingsPage(Page):
    def __init__(self, app):
        super().__init__(app, "Settings", "Everything in the kiosk's settings file, on a card or straight on a running cabinet.")
        self.text, self.src, self.guard = None, None, False
        self.b1 = button("Load from the cabinet", lambda: self.load(True), "go")
        self.b2 = button("Load from a card…", lambda: self.load(False))
        self.info = label("Nothing loaded yet.", "dim")
        h = row(self.b1, self.b2, stretch=False)
        h.addWidget(self.info, 1)
        self.v.addLayout(h)
        self.tabs = W.QTabWidget()
        self.tabs.setEnabled(False)
        self.v.addWidget(self.tabs, 1)
        self.edits = {}
        inner = W.QWidget()
        inner.setObjectName("scroll")
        grid = W.QGridLayout(inner)
        for i, (name, items) in enumerate(FRIENDLY):
            b = W.QGroupBox(name)
            f = W.QFormLayout(b)
            for key, text, choices in items:
                if choices:
                    e = W.QComboBox()
                    for k, t in choices:
                        e.addItem(t, k)
                    e.currentIndexChanged.connect(lambda _, k=key, e=e: self.changed(k, e.currentData()))
                else:
                    e = W.QLineEdit()
                    e.textEdited.connect(lambda t, k=key: self.changed(k, t.strip()))
                self.edits[key] = e
                f.addRow(text, e)
            grid.addWidget(b, i // 2, i % 2)
        grid.setRowStretch(2, 1)
        sc = W.QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(W.QFrame.NoFrame)
        sc.setWidget(inner)
        self.tabs.addTab(sc, "Main settings")
        self.t = W.QTableWidget(0, 3)
        self.t.setHorizontalHeaderLabels(["Setting", "Value (double-click to change)", "What it does"])
        self.t.verticalHeader().hide()
        self.t.setColumnWidth(0, 170)
        self.t.setColumnWidth(1, 250)
        self.t.horizontalHeader().setStretchLastSection(True)
        self.t.itemChanged.connect(self.cell)
        self.tabs.addTab(self.t, "All settings")
        self.saveb = button("Save", self.save, "go")
        self.saveb.setEnabled(False)
        self.state = label("", "dim")
        h = W.QHBoxLayout()
        h.addWidget(self.state, 1)
        h.addWidget(self.saveb)
        self.v.addLayout(h)
        self.new = {}

    def load(self, net):
        if self.new and W.QMessageBox.question(self, "Settings", "Drop the changes you haven't saved?") != W.QMessageBox.Yes:
            return
        if net:
            get = self.app.cab.net_opener()
            if not get:
                W.QMessageBox.information(self, "Settings", "Type the cabinet's address on the Cabinet page first.")
                return
        else:
            d = W.QFileDialog.getExistingDirectory(self, "Choose the card")
            if not d:
                return
            get = lambda: target.CardTarget(d)

        def work(job):
            t = get()
            try:
                if not t.exists("arcade_kiosk/kiosk.ini"):
                    raise setup.SetupError("MisterOperator isn't installed on the %s." % t.label)
                return t.read("arcade_kiosk/kiosk.ini").decode("utf-8", "replace"), t.label
            finally:
                t.close()

        def done(r):
            self.text, self.src = r[0], (get, net)
            self.info.setText("Loaded from the " + r[1])
            self.fill()
        self.run(work, done, busy=(self.b1, self.b2))

    def fill(self):
        self.guard = True
        self.new = {}
        items = setup.ini_items(self.text)
        vals = {k: v for k, v, _ in items}
        for k, e in self.edits.items():
            v = vals.get(k, "")
            if isinstance(e, W.QComboBox):
                i = e.findData(v)
                if i < 0:
                    e.addItem(v or "(not set)", v)
                    i = e.count() - 1
                e.setCurrentIndex(i)
            else:
                e.setText(v)
        self.t.setRowCount(len(items))
        for i, (k, v, note) in enumerate(items):
            a, b, c = W.QTableWidgetItem(k), W.QTableWidgetItem(v), W.QTableWidgetItem(note)
            a.setFlags(Qt.ItemIsEnabled)
            c.setFlags(Qt.ItemIsEnabled)
            c.setToolTip("<qt>%s</qt>" % games.esc(note))
            for j, x in enumerate((a, b, c)):
                self.t.setItem(i, j, x)
        self.guard = False
        self.tabs.setEnabled(True)
        self.mark()

    def changed(self, k, v):
        if self.guard:
            return
        self.new[k] = v
        self.guard = True
        for i in range(self.t.rowCount()):
            if self.t.item(i, 0).text() == k:
                self.t.item(i, 1).setText(v)
        self.guard = False
        self.mark()

    def cell(self, it):
        if self.guard or it.column() != 1:
            return
        k, v = self.t.item(it.row(), 0).text(), it.text().strip()
        self.new[k] = v
        e = self.edits.get(k)
        if e:
            self.guard = True
            if isinstance(e, W.QComboBox):
                if e.findData(v) < 0:
                    e.addItem(v, v)
                e.setCurrentIndex(e.findData(v))
            else:
                e.setText(v)
            self.guard = False
        self.mark()

    def mark(self):
        old = {k: v for k, v, _ in setup.ini_items(self.text)}
        self.new = {k: v for k, v in self.new.items() if old.get(k, "") != v}
        self.saveb.setEnabled(bool(self.new))
        self.state.setText("%d change%s not saved yet" % (len(self.new), "" if len(self.new) == 1 else "s") if self.new else "")

    def save(self):
        pin = self.new.get("remote_pin")
        if pin and not re.match(r"^\d{4,8}$", pin):
            W.QMessageBox.information(self, "Settings", "The PIN needs 4 to 8 digits (or leave it blank and the kiosk makes one up).")
            return
        get, net = self.src
        new = dict(self.new)
        if net and W.QMessageBox.question(self, "Settings", "Save and restart the kiosk? A game being played will end.") != W.QMessageBox.Yes:
            return

        def work(job):
            t = get()
            try:
                setup.set_kiosk(t, new)              # onto the file as it is now, not as it was loaded
                if net:
                    t.run("/media/fat/arcade_kiosk/run.sh restart")
                return t.read("arcade_kiosk/kiosk.ini").decode("utf-8", "replace")
            finally:
                t.close()

        def done(r):
            self.text = r
            self.fill()
            self.state.setText("Saved" + (". The kiosk is restarting." if net else "."))
        self.run(work, done, busy=(self.saveb,))


# ============================================================================ Cabinet
class CabinetPage(Page):
    def __init__(self, app):
        super().__init__(app, "Cabinet", "See and control a cabinet on the same network as this computer.")
        self.c, self.list, self.tag, self.artid, self.polling = None, [], None, None, False
        s = app.store
        self.host = W.QComboBox()
        self.host.setEditable(True)
        self.host.setMinimumWidth(190)
        self.host.lineEdit().setPlaceholderText("Address, e.g. 192.168.1.50")
        self.host.setEditText(s.value("host", ""))
        self.pin = W.QLineEdit()
        self.pin.setPlaceholderText("PIN")
        self.pin.setFixedWidth(100)
        self.pin.returnPressed.connect(self.connect_)
        self.find = button("Find cabinets", self.search)
        self.con = button("Connect", self.connect_, "go")
        self.st = label("Not connected", "dim", False)
        h = row(self.host, self.find, self.pin, self.con, stretch=False)
        h.addWidget(self.st, 1)
        self.v.addLayout(h)
        tabs = W.QTabWidget()
        self.v.addWidget(tabs, 1)

        # -- control
        self.ctl = W.QWidget()
        self.ctl.setObjectName("page")
        g = W.QHBoxLayout(self.ctl)
        left = W.QVBoxLayout()
        self.pic = W.QLabel()
        self.pic.setFixedSize(300, 225)
        self.pic.setAlignment(Qt.AlignCenter)
        self.pic.setStyleSheet("background:#121413; border:1px solid #333A37;")
        self.now = label("", "now")
        self.sub = label("", "dim")
        self.quit = button("Quit game", lambda: self.act("quit"))
        left.addWidget(self.pic)
        left.addWidget(self.now)
        left.addWidget(self.sub)
        left.addWidget(self.quit)
        self.cr, self.vol = label("Credits: –", wrap=False), label("Volume: –", wrap=False)
        gr = W.QGridLayout()
        for i, (lab, minus, plus) in enumerate(((self.cr, ("credit", -1), ("credit", 1)), (self.vol, ("volume", -1), ("volume", 1)))):
            gr.addWidget(lab, i, 0)
            for j, (a, d) in enumerate((minus, plus)):
                x = button("−" if d < 0 else "+", lambda a=a, d=d: self.act(a, delta=d))
                x.setFixedWidth(48)
                gr.addWidget(x, i, j + 1)
        self.mute = button("Mute", lambda: self.act("mute"))
        gr.addWidget(self.mute, 1, 3)
        gr.setColumnStretch(0, 1)
        left.addLayout(gr)
        self.lock = button("Unlock", lambda: self.act("unlock" if self.locked else "lock"))
        left.addLayout(row(self.lock, button("Start demo", lambda: self.act("attract"))))
        left.addLayout(row(button("Rescan games", lambda: self.act("rescan")), button("Reboot", self.reboot)))
        left.addStretch(1)
        g.addLayout(left)
        right = W.QVBoxLayout()
        self.q = W.QLineEdit()
        self.q.setPlaceholderText("Search games")
        self.gen = W.QComboBox()
        self.gen.setMinimumWidth(160)
        self.q.textChanged.connect(self.show_games)
        self.gen.currentIndexChanged.connect(self.show_games)
        h = W.QHBoxLayout()
        h.addWidget(self.q, 1)
        h.addWidget(self.gen)
        right.addLayout(h)
        self.lst = W.QListWidget()
        self.lst.itemDoubleClicked.connect(lambda _: self.play())
        right.addWidget(self.lst, 1)
        self.playb = button("Play on the cabinet", self.play, "go")
        right.addWidget(self.playb)
        g.addLayout(right, 1)
        self.locked = True
        self.ctl.setEnabled(False)
        tabs.addTab(self.ctl, "Control")

        # -- maintenance
        m = W.QWidget()
        m.setObjectName("page")
        v = W.QVBoxLayout(m)
        v.addWidget(label("These use the MiSTer's own SSH login (root and 1, unless you've changed it).", "dim"))
        self.user, self.pw = W.QLineEdit("root"), W.QLineEdit("1")
        self.user.setFixedWidth(110)
        self.pw.setFixedWidth(150)
        self.pw.setEchoMode(W.QLineEdit.Password)
        v.addLayout(row(label("User", wrap=False), self.user, label("Password", wrap=False), self.pw))
        self.m = [button("Turn on remote control", self.remote_on, tip="Switches the remote on and reads its PIN"),
                  button("Install or update MisterOperator", self.kiosk_update),
                  button("Update MiSTer and cores", self.mister_update),
                  button("Send games…", lambda: SendDialog(self, app).exec_()),
                  button("Show the kiosk's log", self.show_log)]
        gr = W.QGridLayout()
        for i, b in enumerate(self.m):
            gr.addWidget(b, i // 3, i % 3)
        self.halt = button("Stop", self.stop)
        self.halt.setEnabled(False)
        gr.addWidget(self.halt, 1, 2)
        v.addLayout(gr)
        self.log = W.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        f = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        self.log.setFont(f)
        self.log.setStyleSheet("font-family:'%s'; font-size:9pt;" % f.family())
        v.addWidget(self.log, 1)
        tabs.addTab(m, "Maintenance")
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.poll)

    # -- connection
    def addr(self):
        """(host, remote port) from what's typed: 1.2.3.4, 1.2.3.4:8080 or the address the kiosk shows."""
        t = re.sub(r"^https?://", "", self.host.currentText().strip()).split("/")[0]
        h, _, p = t.partition(":")
        return h, int(p) if p.isdigit() else 8080

    def net_opener(self):
        h, _ = self.addr()
        if not h:
            return None
        u, p, s = self.user.text().strip(), self.pw.text(), self.app.store
        known = s.value("hostkey/" + h, "")

        def opener():
            t = target.NetTarget(h, u, p, known_key=known or None)
            self.app.keyseen.emit(h, t.key)
            if t.key_changed:
                t.close()
                raise target.TargetError(
                    "The MiSTer at %s has a different identity from last time. That's normal after a MiSTer system update "
                    "or a new card. If you expected it, try again. If not, check the address." % h)
            return t
        return opener

    def search(self):
        self.st.setText("Looking…")

        def done(found):
            cur = self.host.currentText()
            self.host.clear()
            self.host.addItems(found)
            if not found:
                self.host.setEditText(cur)
                self.st.setText("None found")
                W.QMessageBox.information(self, "Cabinet", "No cabinet answered. Check that it's on, on the same network as this "
                                          "computer, and that Remote control is on (operator menu, or Turn on remote control "
                                          "under Maintenance if you know its address).")
            else:
                self.st.setText("%d found" % len(found))
        self.run(lambda job: cabinet.find_cabinets(), done, busy=(self.find,))

    def connect_(self):
        h, p = self.addr()
        pin = self.pin.text().strip()
        if not h or not pin:
            W.QMessageBox.information(self, "Cabinet", "Type the cabinet's address and PIN. Both are on its operator menu, "
                                      "under Remote control.")
            return

        def work(job):
            c = cabinet.Cabinet(h, p)
            c.login(pin)
            return c, c.status(), c.games()

        def done(r):
            self.c, st, self.list = r
            self.app.store.setValue("host", h if p == 8080 else "%s:%d" % (h, p))
            self.tag = st.get("games_tag")
            self.ctl.setEnabled(True)
            self.fill_games()
            self.show_status(st)
            self.timer.start(2000)
        self.run(work, done, busy=(self.con,))

    def lost(self, msg):
        self.timer.stop()
        self.c = None
        self.ctl.setEnabled(False)
        self.st.setText("Not connected")
        self.now.setText("")
        self.sub.setText(msg)

    # -- status
    def poll(self):
        if self.polling or not self.c or not self.isVisible():
            return
        self.polling = True
        c, tag = self.c, self.tag

        def work(job):
            last = None
            for _ in range(3):                  # the kiosk restarts now and then
                try:
                    st = c.status()
                    return st, (c.games() if st.get("games_tag") != tag else None)
                except cabinet.CabinetError as e:
                    last = e
                    if "signed" in str(e):
                        break
                    QtCore.QThread.msleep(1500)
            raise last

        def ok(r):
            self.polling = False
            if self.c is c:
                if r[1] is not None:
                    self.list, self.tag = r[1], r[0].get("games_tag")
                    self.fill_games()
                self.show_status(r[0])

        def bad(m):
            self.polling = False
            if self.c is c:
                self.lost(m)
        Job(self, work, ok, bad).start()

    MODES = {"wait": "Starting up", "launcher": "Game list", "game": "Playing", "returning": "Going back to the list",
             "unlocked": "MiSTer menu", "attract": "Demo", "operator": "Operator menu"}

    def show_status(self, st):
        g = st.get("game")
        self.locked = st.get("locked", True)
        self.st.setText("Connected: %s, version %s, %s" % (st.get("title") or "cabinet", st.get("version", "?"),
                                                          "locked" if self.locked else "unlocked"))
        self.now.setText(g["label"] if g else self.MODES.get(st.get("mode"), st.get("mode", "")))
        self.sub.setText("%s   %s %s" % (self.MODES.get(st["mode"], ""), g.get("maker", ""), g.get("year", "")) if g else
                         "%d games on the list" % len(self.list))
        self.cr.setText("Credits: %d" % st.get("credits", 0))
        v = st.get("volume", {})
        self.vol.setText("Volume: %s" % ("muted" if v.get("muted") else "–" if v.get("level") is None else v["level"]))
        self.mute.setText("Unmute" if v.get("muted") else "Mute")
        self.lock.setText("Unlock" if self.locked else "Lock")
        self.quit.setEnabled(st.get("mode") in ("game", "attract"))
        aid = g["id"] if g and g.get("art") else None
        if aid != self.artid:
            self.artid = aid
            self.pic.clear()
            if aid is not None:
                c = self.c

                def got(b):
                    if b and self.artid == aid:
                        pm = QtGui.QPixmap()
                        pm.loadFromData(b)
                        self.pic.setPixmap(pm.scaled(298, 223, Qt.KeepAspectRatio, Qt.FastTransformation))
                Job(self, lambda job: c.art(aid), got, lambda m: None).start()

    def fill_games(self):
        cur = self.gen.currentText()
        self.gen.blockSignals(True)
        self.gen.clear()
        self.gen.addItem("All genres")
        self.gen.addItems(sorted({g.get("genre") or "Other" for g in self.list}))
        self.gen.setCurrentIndex(max(0, self.gen.findText(cur)))
        self.gen.blockSignals(False)
        self.show_games()

    def show_games(self):
        q, gen = self.q.text().lower(), self.gen.currentText()
        self.lst.clear()
        for i, g in enumerate(self.list):
            if q in g.get("label", "").lower() and gen in ("All genres", g.get("genre") or "Other"):
                it = W.QListWidgetItem("%s   (%s)" % (g["label"], ", ".join(x for x in (str(g.get("year") or ""), g.get("genre") or "") if x)))
                it.setData(Qt.UserRole, g.get("id", i))
                self.lst.addItem(it)

    # -- actions
    def act(self, action, **kw):
        if not self.c:
            return
        c = self.c

        def ok(r):
            self.app.statusBar().showMessage(r[1], 5000)
            self.poll()
        Job(self, lambda job: c.act(action, **kw), ok, lambda m: self.app.statusBar().showMessage(m, 8000)).start()

    def play(self):
        it = self.lst.currentItem()
        if it:
            self.act("launch", id=it.data(Qt.UserRole))

    def reboot(self):
        if W.QMessageBox.question(self, "Reboot", "Reboot the cabinet? A game being played will end.") == W.QMessageBox.Yes:
            self.act("reboot", confirm=True)

    # -- maintenance
    def ssh(self, fn, done=None):
        get = self.net_opener()
        if not get:
            W.QMessageBox.information(self, "Cabinet", "Type the cabinet's address at the top first.")
            return
        self.log.clear()

        def work(job):
            t = get()
            try:
                return fn(job, t)
            finally:
                t.close()
        self.halt.setEnabled(True)
        self.run(work, done or (lambda r: self.log.appendPlainText("\n" + (r or "Finished."))),
                 say=lambda x: self.log.appendPlainText(re.sub(r"\x1b(\[[0-9;?]*[A-Za-z]|\(B|[=>])", "", x)), busy=self.m)
        self.job.finished.connect(lambda: self.halt.setEnabled(False))

    def remote_on(self):
        pin = "%06d" % random.SystemRandom().randrange(1000000)

        def fn(job, t):
            p = "arcade_kiosk/kiosk.ini"
            if not t.exists(p):
                raise setup.SetupError("MisterOperator isn't installed on that MiSTer. Use Install or update MisterOperator first.")
            ini = t.read(p).decode("utf-8", "replace")
            use = setup.ini_get(ini, "remote_pin") or pin
            if setup.ini_get(ini, "remote") != "1" or not setup.ini_get(ini, "remote_pin"):
                setup.set_kiosk(t, {"remote": "1", "remote_pin": use})
                t.run("/media/fat/arcade_kiosk/run.sh restart")
            return use

        def done(use):
            self.pin.setText(use)
            self.log.appendPlainText("Remote control is on. The PIN is %s (filled in at the top).\n"
                                     "Give the kiosk about 15 seconds, then press Connect." % use)
        if W.QMessageBox.question(self, "Remote control", "Turn on remote control? If it was off, the kiosk restarts and a game "
                                  "being played will end.") == W.QMessageBox.Yes:
            self.ssh(fn, done)

    def kiosk_update(self):
        if W.QMessageBox.question(self, "MisterOperator", "Install the newest MisterOperator on this cabinet? Settings are kept. "
                                  "The kiosk restarts, and a game being played will end.") != W.QMessageBox.Yes:
            return

        def fn(job, t):
            job.say("Downloading MisterOperator…")
            ver, z = setup.kiosk_release()
            fresh = not t.exists("arcade_kiosk/arcadekiosk.py")
            job.say("Installing version %s…" % ver)
            setup.install_kiosk(t, z)
            t.run("chmod +x /media/fat/arcade_kiosk/*.sh /media/fat/arcade_kiosk/arcadekiosk.py; sync")
            if fresh:
                return ("Version %s is installed. For the game list to show, MiSTer.ini also needs the lines in "
                        "arcade_kiosk/MiSTer_ini_additions.txt. Then reboot the MiSTer." % ver)
            t.run("/media/fat/arcade_kiosk/run.sh restart")
            return "Version %s is installed and the kiosk is restarting." % ver
        self.ssh(fn)

    def mister_update(self):
        if W.QMessageBox.question(self, "Update MiSTer", "Run MiSTer's own updater on the cabinet? The first time, it downloads "
                                  "every core and can take an hour or more. Leave the cabinet on.\n\nIt puts the stock MiSTer "
                                  "main program back: afterwards, install the kiosk build again from the operator menu "
                                  "(MiSTer main), if you use it.") != W.QMessageBox.Yes:
            return

        def fn(job, t):
            s = next((x for x in ("Scripts/update_all.sh", "Scripts/update.sh", "Scripts/downloader.sh") if t.exists(x)), None)
            if not s:
                raise setup.SetupError("There's no update script on that MiSTer (Scripts/update.sh).")
            job.say("Running %s\n" % s)
            code, _ = t.run("cd /media/fat/Scripts && bash /media/fat/" + s, line=job.say, timeout=1800, stop=job.stopped)
            if code:
                raise setup.SetupError("The updater ended with an error (%d). The log shows why." % code)
            t.run("python3 /media/fat/arcade_kiosk/arcadekiosk.py --rescan")
            return "The update finished. Reboot the cabinet if the log says so."
        self.ssh(fn)

    def show_log(self):
        def fn(job, t):
            job.say(t.run("tail -n 400 /tmp/arcadekiosk.log")[1])
            return " "
        self.ssh(fn)


# ============================================================================ the window
class Main(W.QMainWindow):
    keyseen = QtCore.pyqtSignal(str, str)

    def __init__(self):
        super().__init__()
        self.store = QtCore.QSettings("MisterOperator", "Manager")
        self.keyseen.connect(lambda h, k: self.store.setValue("hostkey/" + h, k))
        self.setWindowTitle("MisterOperator Manager")
        self.setWindowIcon(QtGui.QIcon(os.path.join(HERE, "icon.png")))
        self._data = None
        mid = W.QWidget()
        self.setCentralWidget(mid)
        h = W.QHBoxLayout(mid)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        side = W.QWidget()
        side.setObjectName("side")
        side.setFixedWidth(200)
        s = W.QVBoxLayout(side)
        s.setContentsMargins(0, 18, 0, 12)
        s.setSpacing(2)
        logo = W.QLabel()
        pm = QtGui.QPixmap(os.path.join(HERE, "logo.png"))
        r = self.devicePixelRatioF()
        pm = pm.scaledToWidth(int(172 * r), Qt.SmoothTransformation)
        pm.setDevicePixelRatio(r)
        logo.setPixmap(pm)
        logo.setAlignment(Qt.AlignCenter)
        s.addWidget(logo)
        s.addSpacing(16)
        self.stack = W.QStackedWidget()
        self.cab = CabinetPage(self)
        self.cardp, self.gamesp, self.setp = CardPage(self), GamesPage(self), SettingsPage(self)
        self.nav = W.QButtonGroup(self)
        for i, (t, p) in enumerate((("SD card", self.cardp), ("Games", self.gamesp), ("Settings", self.setp), ("Cabinet", self.cab))):
            b = W.QPushButton(t)
            b.setCheckable(True)
            self.nav.addButton(b, i)
            s.addWidget(b)
            self.stack.addWidget(p)
        self.nav.buttonClicked[int].connect(self.go)
        s.addStretch(1)
        v = label("Version " + __version__, "dim")
        v.setAlignment(Qt.AlignCenter)
        s.addWidget(v)
        h.addWidget(side)
        h.addWidget(self.stack, 1)
        self.statusBar().setStyleSheet("background:#121413;")
        self.resize(1060, 740)
        self.go(0)

    def go(self, i):
        self.nav.button(i).setChecked(True)
        self.stack.setCurrentIndex(i)
        self.stack.widget(i).shown()

    def gamedata(self):
        if self._data is None:
            self._data = games.GameData()
        return self._data

    def closeEvent(self, e):
        busy = [p for p in (self.cardp, self.gamesp, self.setp, self.cab) if p.job]
        if busy and W.QMessageBox.question(self, "MisterOperator Manager", "Work is still going on. Close anyway? A card being "
                                           "written won't be usable.") != W.QMessageBox.Yes:
            e.ignore()
            return
        for p in busy:
            p.job.stop()
            p.job.wait(3000)
        e.accept()
        if busy:
            os._exit(0)


def main():
    W.QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    W.QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = W.QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setPalette(dark())
    w = Main()
    w.show()
    return app.exec_()
