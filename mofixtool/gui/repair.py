"""Repair screen — detect a software fault and run the safe fix steps.

Detection and the auto (non-destructive) steps run on worker threads. Steps
that erase data are never run here; they are shown tagged and handed off.
"""
from __future__ import annotations

import dataclasses

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView,
                               QMessageBox, QProgressBar, QPushButton,
                               QTableWidget, QTableWidgetItem, QTextBrowser,
                               QVBoxLayout, QWidget)

from ..core.device import Device
from ..core.jobs import Job
from ..software import faults as faults_mod
from ..software.faults import FaultReport, FixAction
from . import theme
from .context import AppContext
from .widgets import Panel, label
from .workers import FnWorker

TAG_COLOR = {"TOOS": theme.OK_DOT, "GACANTA": theme.MUTED, "XOG-TIRTIR": "#FCA5A5"}


def step_tag(action: FixAction, destructive: bool, auto: bool) -> str:
    if destructive:
        return "XOG-TIRTIR"
    if auto:
        return "TOOS"
    return "GACANTA"


class RepairPage(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("Page")
        self.ctx = ctx
        self.report: FaultReport | None = None
        self.worker: FnWorker | None = None
        self.device: Device | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(18)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.crumb = label("Guddiga / – / Hagaajin", "Muted")
        titles.addWidget(self.crumb)
        titles.addWidget(label("Hagaajinta software", "H1"))
        head.addLayout(titles)
        head.addStretch(1)
        self.btn_detect = QPushButton("Baar cilladaha")
        self.btn_detect.setObjectName("Primary")
        self.btn_detect.clicked.connect(self.detect)
        self.btn_run = QPushButton("Fuli tallaabo ammaan ah")
        self.btn_run.clicked.connect(self.run_safe)
        self.btn_run.setEnabled(False)
        head.addWidget(self.btn_detect)
        head.addWidget(self.btn_run)
        root.addLayout(head)

        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        root.addWidget(self.bar)

        body = QHBoxLayout()
        body.setSpacing(18)

        self.plan_panel = Panel("Qorshaha hagaajinta", padding=0)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["NOOC", "TALLAABO"])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setWordWrap(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        hh = self.table.horizontalHeader()
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.plan_panel.body.addWidget(self.table)
        body.addWidget(self.plan_panel, 3)

        self.detail_panel = Panel("Natiijo")
        self.detail = QTextBrowser()
        self.detail.setObjectName("Detail")
        self.detail_panel.body.addWidget(self.detail)
        body.addWidget(self.detail_panel, 2)
        root.addLayout(body, 1)

        ctx.device_selected.connect(self.on_selected)
        self.on_selected(ctx.current())
        self._render(None)

    @Slot(object)
    def on_selected(self, dev: Device | None) -> None:
        self.crumb.setText(f"Guddiga / {dev.label if dev else '–'} / Hagaajin")
        self._sync()

    def _sync(self) -> None:
        idle = self.worker is None
        has_dev = self.ctx.current() is not None
        self.btn_detect.setEnabled(idle and has_dev)
        auto_steps = (self.report is not None
                      and any(s.auto for s in self.report.steps))
        self.btn_run.setEnabled(idle and has_dev and auto_steps)

    # --- detect ---
    @Slot()
    def detect(self) -> None:
        dev = self.ctx.current()
        if dev is None or self.worker is not None:
            return
        self.device = dataclasses.replace(dev)
        self.report = None
        self._fill([])
        self.bar.setRange(0, 0)
        snap = self.device
        self.worker = FnWorker(lambda: faults_mod.detect(snap, self.ctx.adb))
        self.worker.done.connect(self.on_detected)
        self.worker.failed.connect(self.on_failed)
        self.worker.finished.connect(self._worker_done)
        self._sync()
        self.worker.start()

    @Slot(object)
    def on_detected(self, report: FaultReport) -> None:
        self.report = report
        self._fill(report.steps)
        parts = [f'<p><b>Cillad:</b> {report.fault.value} '
                 f'<span style="color:{theme.MUTED}">({report.confidence})</span></p>',
                 f'<p>{report.evidence}</p>']
        if report.metrics:
            import json
            parts.append(f'<pre style="color:{theme.TEXT_2}">'
                         f'{json.dumps(report.metrics, indent=2, default=str)}</pre>')
        self.detail.setHtml("".join(parts))

    # --- run safe steps ---
    @Slot()
    def run_safe(self) -> None:
        if self.report is None or self.device is None or self.worker is not None:
            return
        report, dev = self.report, self.device
        runner = faults_mod.RepairRunner(self.ctx.cfg, self.ctx.log)
        job = self.ctx.track(Job("repair", dev.serial,
                                  data={"fault": report.fault.value}))
        self.bar.setRange(0, 0)
        self.worker = FnWorker(lambda: runner.run(report, dev, self.ctx.adb, job=job))
        self.worker.done.connect(self.on_ran)
        self.worker.failed.connect(self.on_failed)
        self.worker.finished.connect(self._worker_done)
        self._sync()
        self.worker.start()

    @Slot(object)
    def on_ran(self, out) -> None:
        parts = ['<p><b>Fulinta:</b></p>']
        for s in out.done_steps:
            parts.append(f'<p style="color:{theme.OK_DOT}">✓ {s}</p>')
        if out.stopped_at:
            parts.append(f'<p style="color:#FBC96B"><b>Waa la joojiyay:</b> '
                         f'{out.stopped_at}</p>')
            parts.append(f'<p style="color:{theme.MUTED}">U baahan: {out.needs}</p>')
        parts.append(f'<p>{out.message}</p>')
        parts.append(f'<p style="color:{theme.MUTED}">Job {out.job.id} · '
                     f'{out.job.state.value}</p>')
        self.detail.setHtml("".join(parts))

    @Slot(str)
    def on_failed(self, msg: str) -> None:
        QMessageBox.warning(self, "Hagaajin", f"Khalad:\n{msg}")

    @Slot()
    def _worker_done(self) -> None:
        self.bar.setRange(0, 1)
        self.bar.setValue(1 if self.report else 0)
        self.worker = None
        self._sync()

    # --- table ---
    def _fill(self, steps) -> None:
        self.table.setRowCount(len(steps))
        for row, s in enumerate(steps):
            tag = step_tag(s.action, s.destructive, s.auto)
            it = QTableWidgetItem(f"  {tag}  ")
            it.setForeground(QColor(TAG_COLOR[tag]))
            f = it.font()
            f.setBold(True)
            it.setFont(f)
            title = QTableWidgetItem(s.title + (f"\n{s.detail}" if s.detail else ""))
            self.table.setItem(row, 0, it)
            self.table.setItem(row, 1, title)
        self.table.resizeRowsToContents()

    def _render(self, _) -> None:
        self.detail.setHtml(f'<p style="color:{theme.MUTED}">Riix “Baar cilladaha” '
                            f'si aad u aragto cilladaha software iyo qorshaha '
                            f'hagaajinta.</p>')

    def busy(self) -> bool:
        return self.worker is not None
