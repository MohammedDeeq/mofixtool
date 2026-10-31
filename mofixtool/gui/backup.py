"""Backup screen — create an encrypted backup and list existing ones.

Create runs on a worker thread (adb pull + AES-GCM encrypt). The per-ticket
key and the metadata handling all live in software.backup; this screen only
drives it and shows progress via the live log.
"""
from __future__ import annotations

import dataclasses
import datetime as _dt

from PySide6.QtCore import Qt, QUrl, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView,
                               QLineEdit, QMessageBox, QProgressBar,
                               QPushButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ..core.device import Device, Mode
from ..software.backup import BackupManager, BackupResult
from . import theme
from .context import AppContext
from .widgets import Panel, label
from .workers import BackupWorker


class BackupPage(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("Page")
        self.ctx = ctx
        self.manager = BackupManager(ctx.cfg, adb=ctx.adb, log=ctx.log)
        self.worker: BackupWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(18)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.crumb = label("Guddiga / – / Backup", "Muted")
        titles.addWidget(self.crumb)
        titles.addWidget(label("Backup (sawir, xiriir, apps)", "H1"))
        head.addLayout(titles)
        head.addStretch(1)
        self.ticket = QLineEdit()
        self.ticket.setPlaceholderText("Tikidh (tusaale T-0142) — furaha ayaa lagu xiraa")
        self.ticket.setFixedWidth(260)
        self.ticket.textChanged.connect(self._sync)
        self.btn = QPushButton("Samee backup")
        self.btn.setObjectName("Primary")
        self.btn.clicked.connect(self.start)
        head.addWidget(self.ticket)
        head.addWidget(self.btn)
        root.addLayout(head)

        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        root.addWidget(self.bar)
        self.status = label("", "Muted")
        root.addWidget(self.status)

        reload_btn = QPushButton("Cusboonaysii")
        reload_btn.clicked.connect(self.reload)
        open_btn = QPushButton("Fur folder-ka backups")
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(ctx.cfg.backups_dir))))
        header_row = QHBoxLayout()
        header_row.addStretch(1)
        header_row.addWidget(open_btn)
        header_row.addWidget(reload_btn)
        panel = Panel("Backups-ka jira", padding=0)
        panel.body.addLayout(header_row)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["TAARIIKH", "SERIAL", "TIKIDH", "CABBIR"])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        hh = self.table.horizontalHeader()
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        panel.body.addWidget(self.table)
        root.addWidget(panel, 1)

        ctx.device_selected.connect(self.on_selected)
        self.on_selected(ctx.current())
        self.reload()

    @Slot(object)
    def on_selected(self, dev: Device | None) -> None:
        self.crumb.setText(f"Guddiga / {dev.label if dev else '–'} / Backup")
        self._sync()

    def _sync(self) -> None:
        dev = self.ctx.current()
        ready = (dev is not None and dev.mode == Mode.NORMAL
                 and bool(self.ticket.text().strip()) and self.worker is None)
        self.btn.setEnabled(ready)
        if dev is None:
            self.btn.setToolTip("Dooro qalab Guddiga.")
        elif dev.mode != Mode.NORMAL:
            self.btn.setToolTip("Qalabku waa inuu booted yahay oo ADB la oggolaaday.")
        elif not self.ticket.text().strip():
            self.btn.setToolTip("Geli tikidh — furaha backup-ka ayaa lagu xiraa.")
        else:
            self.btn.setToolTip("")

    @Slot()
    def start(self) -> None:
        dev = self.ctx.current()
        ticket = self.ticket.text().strip()
        if dev is None or not ticket or self.worker is not None:
            return
        if QMessageBox.question(
                self, "Backup",
                f"Samee backup?\nQalab: {dev.label}\nTikidh: {ticket}\n\n"
                "Sawir, xiriirro iyo liiska apps ayaa la kaydin (encrypted).",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        self.bar.setRange(0, 0)
        self.status.setText("Backup wuu socdaa… (adb pull + encrypt)")
        self.worker = BackupWorker(self.manager, dataclasses.replace(dev), ticket)
        self.worker.done.connect(self.on_done)
        self.worker.failed.connect(self.on_failed)
        self.worker.finished.connect(self._worker_done)
        self._sync()
        self.worker.start()

    @Slot(object)
    def on_done(self, res: BackupResult) -> None:
        if res.ok:
            self.status.setText(f"✓ Backup dhammaaday · {res.total_bytes / 1e6:.1f} MB "
                                f"· {res.path}")
            items = ", ".join(f"{i.name}({i.files})" for i in res.items if i.ok)
            self.ctx.log.info(f"backup GUI: {items}")
        else:
            self.status.setText(f"✗ Backup fashilmay: {res.error}")
        self.reload()

    @Slot(str)
    def on_failed(self, msg: str) -> None:
        self.status.setText("✗ Khalad")
        QMessageBox.warning(self, "Backup", f"Khalad:\n{msg}")

    @Slot()
    def _worker_done(self) -> None:
        self.bar.setRange(0, 1)
        self.bar.setValue(1)
        self.worker = None
        self._sync()

    @Slot()
    def reload(self) -> None:
        rows = self.manager.list_backups()
        self.table.setRowCount(len(rows))
        for r, info in enumerate(rows):
            created = _dt.datetime.fromtimestamp(info.created).strftime("%Y-%m-%d %H:%M")
            vals = [created, info.serial, info.ticket_id,
                    f"{info.total_bytes / 1e6:.1f} MB"]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if c in (0, 1, 3):
                    it.setFont(theme.mono_font(9))
                self.table.setItem(r, c, it)
        if not rows:
            self.table.setRowCount(1)
            it = QTableWidgetItem("Weli backup lama samayn.")
            self.table.setItem(0, 0, it)
            self.table.setSpan(0, 0, 1, 4)
        else:
            self.table.clearSpans()

    def busy(self) -> bool:
        return self.worker is not None
