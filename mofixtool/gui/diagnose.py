"""Screen 2 — Baaritaan: run the diagnostic suite and show coloured results."""
from __future__ import annotations

import dataclasses
import datetime as _dt
import html
import json
import re

from PySide6.QtCore import Qt, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QHBoxLayout,
                               QHeaderView, QLineEdit, QMessageBox,
                               QProgressBar, QPushButton, QTableWidget,
                               QTableWidgetItem, QTextBrowser, QVBoxLayout,
                               QWidget)

from ..core.device import Device, Mode
from ..core.jobs import Job
from ..diagnostics import runner
from ..diagnostics.result import DiagResult, Status
from ..report import builder
from . import theme
from .context import AppContext
from .widgets import Panel, StatTile, label
from .workers import DiagWorker


class DiagnosePage(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("Page")
        self.ctx = ctx
        self.worker: DiagWorker | None = None
        self.results: list[DiagResult] = []
        self.device: Device | None = None      # snapshot the results belong to

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(18)

        # header
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.crumb = label("Guddiga / – / Baaritaan", "Muted")
        titles.addWidget(self.crumb)
        titles.addWidget(label("Baaritaanka cilladaha", "H1"))
        head.addLayout(titles)
        head.addStretch(1)
        self.tech = QLineEdit()
        self.tech.setPlaceholderText("Farsamayaqaanka")
        self.tech.setFixedWidth(180)
        self.guided = QCheckBox("Guided (helper app)")
        self.guided.setToolTip("Touch grid, sensor-yada, kamarada iyo speaker→mic. "
                               "Waxay u baahan tahay so.mofix.helper oo teleefanka ku rakiban.")
        self.btn_run = QPushButton("Bilow baaritaan")
        self.btn_run.setObjectName("Primary")
        self.btn_run.clicked.connect(self.start)
        self.btn_report = QPushButton("Soo saar warbixin")
        self.btn_report.clicked.connect(self.export_report)
        self.btn_report.setEnabled(False)
        for w in (self.tech, self.guided, self.btn_run, self.btn_report):
            head.addWidget(w)
        root.addLayout(head)

        # summary tiles
        tiles = QHBoxLayout()
        tiles.setSpacing(14)
        progress_tile = Panel(padding=16)
        progress_tile.body.setSpacing(8)
        progress_tile.body.addWidget(label("HORUMARKA", "Eyebrow"))
        self.state_text = label("Diyaar", "H2")
        progress_tile.body.addWidget(self.state_text)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        progress_tile.body.addWidget(self.bar)
        tiles.addWidget(progress_tile, 2)
        self.tiles = {
            Status.PASS: StatTile("Gudbay", theme.STATUS_COLORS[Status.PASS][1]),
            Status.WARN: StatTile("Digniin", theme.STATUS_COLORS[Status.WARN][1]),
            Status.FAIL: StatTile("Cillad", theme.STATUS_COLORS[Status.FAIL][1]),
            Status.SKIP: StatTile("La booday", theme.STATUS_COLORS[Status.SKIP][1]),
        }
        for t in self.tiles.values():
            tiles.addWidget(t, 1)
        root.addLayout(tiles)

        # results table + detail
        body = QHBoxLayout()
        body.setSpacing(18)
        table_panel = Panel("Tijaabooyinka", right=label("Baaritaanku wax ma beddelo — wuu akhriyaa oo kaliya", "Hint"), padding=0)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["XAALAD", "TIJAABO", "NATIIJO"])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setWordWrap(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        hh = self.table.horizontalHeader()
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self.show_detail)
        table_panel.body.addWidget(self.table)
        body.addWidget(table_panel, 3)

        self.detail_panel = Panel("Faahfaahin")
        self.detail = QTextBrowser()
        self.detail.setObjectName("Detail")
        self.detail.setOpenExternalLinks(False)
        self.detail_panel.body.addWidget(self.detail)
        body.addWidget(self.detail_panel, 2)
        root.addLayout(body, 1)

        ctx.device_selected.connect(self.on_selected)
        self.on_selected(ctx.current())
        self._render_detail(None)

    # --- device ---
    @Slot(object)
    def on_selected(self, dev: Device | None) -> None:
        self.crumb.setText(f"Guddiga / {dev.label if dev else '–'} / Baaritaan")
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        dev = self.ctx.current()
        running = self.worker is not None
        self.btn_run.setEnabled(dev is not None and not running)
        if dev is None:
            self.btn_run.setToolTip("Dooro qalab Guddiga.")
        elif dev.mode != Mode.NORMAL:
            self.btn_run.setToolTip("Qalabku waa inuu booted yahay oo ADB la oggolaaday; "
                                    "haddii kale tijaabooyinku waa la boodayaa.")
        else:
            self.btn_run.setToolTip("")
        self.btn_report.setEnabled(bool(self.results) and not running)

    # --- run ---
    @Slot()
    def start(self) -> None:
        dev = self.ctx.current()
        if dev is None or self.worker is not None:
            return
        self.device = dataclasses.replace(dev)
        job = self.ctx.track(Job("diagnose", dev.serial))
        self.ctx.log.emit("JOB", f"baaritaan bilaabay · {dev.label}", job.id)
        self.results = []
        self._fill_table()
        self.state_text.setText("Wuu socdaa…")
        self.bar.setRange(0, 0)          # busy
        self.worker = DiagWorker(job, self.device, self.ctx.adb, self.ctx.log,
                                 self.guided.isChecked())
        self.worker.done.connect(self.on_done)
        self.worker.progress.connect(self.on_progress)
        self.worker.error.connect(self.on_error)
        self.worker.finished.connect(self._worker_finished)
        self._sync_buttons()
        self.worker.start()

    @Slot(int, int, str, bool)
    def on_progress(self, step: int, total: int, label: str, finished: bool) -> None:
        self.bar.setRange(0, total)
        self.bar.setValue(step if finished else step - 1)
        self.state_text.setText(f"{step} / {total} · {label}…")

    @Slot(object, list)
    def on_done(self, job: Job, results: list[DiagResult]) -> None:
        self.results = results
        self.ctx.store.save_diagnostics(job.ticket_id, job.serial, results)
        for r in results:
            if r.check == "battery" and isinstance(r.metrics.get("level"), int):
                self.ctx.battery_seen[job.serial] = r.metrics["level"]
        counts = runner.summarize(results)
        self.state_text.setText(f"Dhammaaday · {len(results)} tijaabo")
        self._fill_table()
        for status, tile in self.tiles.items():
            tile.set(counts[status.value])
        if results:
            self.table.selectRow(0)

    @Slot(object, str)
    def on_error(self, job: Job, msg: str) -> None:
        self.state_text.setText("Khalad")
        QMessageBox.warning(self, "Baaritaan", f"Baaritaanku wuu fashilmay:\n{msg}")

    @Slot()
    def _worker_finished(self) -> None:
        self.bar.setRange(0, 1)
        self.bar.setValue(1 if self.results else 0)
        self.worker = None
        self._sync_buttons()

    # --- rendering ---
    def _fill_table(self) -> None:
        self.table.setRowCount(len(self.results))
        for row, r in enumerate(self.results):
            bg, fg = theme.STATUS_COLORS[r.status]
            badge = QTableWidgetItem(f"  {r.badge}  ")
            badge.setBackground(QColor(bg))
            badge.setForeground(QColor(fg))
            f = badge.font()
            f.setBold(True)
            badge.setFont(f)
            title = QTableWidgetItem(r.title)
            summary = QTableWidgetItem(r.summary)
            summary.setFont(theme.mono_font(9))
            summary.setForeground(QColor(fg if r.status in (Status.WARN, Status.FAIL)
                                         else theme.TEXT_2))
            for col, it in enumerate((badge, title, summary)):
                self.table.setItem(row, col, it)
        self.table.resizeRowsToContents()
        if not self.results:
            for tile in self.tiles.values():
                tile.set("–")
            self._render_detail(None)

    @Slot()
    def show_detail(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        self._render_detail(self.results[rows[0].row()] if rows else None)

    def _render_detail(self, r: DiagResult | None) -> None:
        if r is None:
            self.detail_panel.title.setText("Faahfaahin")
            self.detail.setHtml(f'<p style="color:{theme.MUTED}">Dooro tijaabo si aad u '
                                f'aragto sababta iyo talada.</p>')
            return
        self.detail_panel.title.setText(r.title)
        parts = [f"<p>{theme.chip_html(r.badge, r.status)}</p>",
                 f'<p style="color:{theme.TEXT}">{html.escape(r.summary)}</p>']
        if r.likely_cause:
            parts.append(f'<p style="color:#FBC96B"><b>Sabab:</b> {html.escape(r.likely_cause)}</p>')
        if r.recommendation:
            parts.append(f'<p style="color:{theme.TEXT}"><b>Talo:</b> {html.escape(r.recommendation)}</p>')
        if r.metrics:
            metrics = json.dumps(r.metrics, indent=2, ensure_ascii=False, default=str)
            parts.append(f'<p style="color:{theme.MUTED}">METRICS</p>'
                         f'<pre style="font-family:\'{theme.MONO}\';color:{theme.TEXT_2}">'
                         f'{html.escape(metrics)}</pre>')
        self.detail.setHtml("".join(parts))

    # --- report ---
    @Slot()
    def export_report(self) -> None:
        if not self.results or self.device is None:
            return
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        safe = re.sub(r"[^\w.-]", "_", self.device.serial)   # e.g. "192.168.1.5:5555"
        out = self.ctx.cfg.reports_dir / f"{safe}-{stamp}.html"
        builder.write_report(out, self.device, self.results,
                             technician=self.tech.text().strip())
        self.ctx.log.info(f"warbixin · {out}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))

    def busy(self) -> bool:
        return self.worker is not None
