"""Main window: sidebar navigation + the three screens."""
from __future__ import annotations

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel,
                               QMainWindow, QMessageBox, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import __version__
from . import theme
from .context import AppContext
from .backup import BackupPage
from .dashboard import DashboardPage
from .diagnose import DiagnosePage
from .firmware import FirmwarePage
from .repair import RepairPage
from .screenlock import ScreenlockPage
from .widgets import label

NAV = [("dashboard", "▦   Guddiga"), ("diagnose", "∿   Baaritaan"),
       ("repair", "⚒   Hagaajin"), ("firmware", "ϟ   Firmware"),
       ("backup", "⭳   Backup"), ("screenlock", "⚿   Quful")]


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle("Mofixtool")
        self.resize(1440, 900)
        self.setMinimumSize(1100, 700)

        central = QWidget()
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.setCentralWidget(central)

        self.pages = {
            "dashboard": DashboardPage(ctx),
            "diagnose": DiagnosePage(ctx),
            "repair": RepairPage(ctx),
            "firmware": FirmwarePage(ctx),
            "backup": BackupPage(ctx),
            "screenlock": ScreenlockPage(ctx),
        }
        self.stack = QStackedWidget()
        for page in self.pages.values():
            self.stack.addWidget(page)

        lay.addWidget(self._sidebar())
        lay.addWidget(self.stack, 1)
        ctx.navigate.connect(self.go)
        self.go("dashboard")

    def _sidebar(self) -> QWidget:
        side = QWidget()
        side.setObjectName("Sidebar")
        side.setFixedWidth(232)
        v = QVBoxLayout(side)
        v.setContentsMargins(14, 20, 14, 20)
        v.setSpacing(4)

        brand = QHBoxLayout()
        logo = QLabel("▯")
        logo.setFixedSize(32, 32)
        logo.setStyleSheet(f"background: {theme.ACCENT}; color: {theme.BG}; "
                           f"border-radius: 8px; font-size: 16pt; font-weight: 700;")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(label("Mofixtool", "Brand"))
        names.addWidget(label(f"Dukaanka · v{__version__}", "Muted"))
        brand.addLayout(names, 1)
        v.addLayout(brand)
        v.addSpacing(18)

        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        self.nav_buttons: dict[str, QPushButton] = {}
        for key, text in NAV:
            b = QPushButton(text)
            b.setObjectName("Nav")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            self.nav.addButton(b)
            self.nav_buttons[key] = b
            v.addWidget(b)
        v.addStretch(1)

        services = QFrame()
        services.setObjectName("Services")
        sv = QVBoxLayout(services)
        sv.setContentsMargins(12, 12, 12, 12)
        sv.setSpacing(6)
        sv.addWidget(label("ADEEGYADA", "Eyebrow"))
        for tool in ("adb", "fastboot", "heimdall"):
            ok = self.ctx.cfg.tool_available(tool)
            color = theme.OK_DOT if ok else theme.WARN_DOT
            row = label(f'<span style="color:{color}">●</span>&nbsp; {tool} · '
                        f'{"diyaar" if ok else "lama helin"}')
            row.setStyleSheet("font-size: 9pt;")
            sv.addWidget(row)
        v.addWidget(services)
        return side

    @Slot(str)
    def go(self, key: str) -> None:
        self.stack.setCurrentWidget(self.pages[key])
        self.nav_buttons[key].setChecked(True)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.pages["firmware"].busy():
            QMessageBox.warning(self, "Mofixtool",
                                "Flash ayaa socda. Ha xirin barnaamijka ilaa uu dhammaado.")
            event.ignore()
            return
        busy = [k for k in ("diagnose", "repair", "backup", "screenlock")
                if self.pages[k].busy()]
        if busy:
            QMessageBox.warning(self, "Mofixtool",
                                "Hawl ayaa socota — sug inta ay dhammaanayso.")
            event.ignore()
            return
        event.accept()
