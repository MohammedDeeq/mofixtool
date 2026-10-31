"""Screen 1 — Guddiga: connected devices, device info, live log, recent jobs."""
from __future__ import annotations

import datetime as _dt
import html

from PySide6.QtCore import QSize, Qt, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView,
                               QListView, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QPushButton, QStackedWidget,
                               QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ..core.device import Device, Mode
from ..core.logbus import LogLine
from ..diagnostics.result import Status
from . import theme
from .context import AppContext
from .widgets import KeyValueGrid, Panel, label, phone_icon

MODE_LABEL = {
    Mode.NORMAL: ("ADB · oggol", "#4ADE80"),
    Mode.UNAUTHORIZED: ("Sug: oggolow USB debugging", "#F5B544"),
    Mode.RECOVERY: ("Recovery", "#7DD3FC"),
    Mode.FASTBOOT: ("Fastboot / bootloader", "#A78BFA"),
    Mode.OFFLINE: ("Offline", "#FCA5A5"),
    Mode.UNKNOWN: ("Lama garanayo", "#9AA3AD"),
}

TICKET_STATUS = {"open": Status.WARN, "done": Status.PASS, "closed": Status.PASS,
                 "failed": Status.FAIL}


def bootloader_text(dev: Device) -> str:
    if dev.bootloader_unlocked is None:
        return "–"
    return "Furan" if dev.bootloader_unlocked else "Xiran"


class DashboardPage(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("Page")
        self.ctx = ctx

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(18)

        # header
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(label("Qalabka ku xiran", "H1"))
        self.subtitle = label("Raadinaya qalab…", "Muted")
        titles.addWidget(self.subtitle)
        head.addLayout(titles)
        head.addStretch(1)
        refresh = QPushButton("Cusboonaysii")
        refresh.clicked.connect(ctx.scan_requested.emit)
        head.addWidget(refresh)
        root.addLayout(head)

        # device cards (or the empty state)
        self.cards = QListWidget()
        self.cards.setViewMode(QListView.ViewMode.ListMode)
        self.cards.setFlow(QListView.Flow.LeftToRight)
        self.cards.setWrapping(True)
        self.cards.setResizeMode(QListView.ResizeMode.Adjust)
        self.cards.setMovement(QListView.Movement.Static)
        self.cards.setIconSize(QSize(38, 48))
        self.cards.setGridSize(QSize(300, 96))
        self.cards.setSpacing(0)
        self.cards.setUniformItemSizes(True)
        self.cards.setFixedHeight(104)
        self.cards.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.cards.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.cards.itemSelectionChanged.connect(self._on_pick)

        empty = label("⎓   Ku xir teleefan USB — USB debugging waa inuu shidan yahay", "Muted")
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty.setFixedHeight(96)
        empty.setStyleSheet(f"border: 1.5px dashed {theme.BORDER_STRONG}; border-radius: 12px;")
        self.cards_stack = QStackedWidget()
        self.cards_stack.addWidget(empty)
        self.cards_stack.addWidget(self.cards)
        self.cards_stack.setFixedHeight(104)
        root.addWidget(self.cards_stack)

        # detail + live log
        mid = QHBoxLayout()
        mid.setSpacing(18)

        self.detail = Panel("Xogta qalabka")
        self.info = KeyValueGrid([
            ("model", "Model"), ("serial", "Serial"), ("brand", "Brand"),
            ("android", "Android"), ("build", "Firmware / build"),
            ("imei", "IMEI"), ("bootloader", "Bootloader"), ("mode", "Mode"),
        ])
        self.detail.body.addWidget(self.info)
        self.detail.body.addWidget(label("FICILLO DEGDEG AH", "Eyebrow"))
        actions = QHBoxLayout()
        self.btn_diag = QPushButton("Baar qalabka")
        self.btn_diag.setObjectName("Primary")
        self.btn_diag.clicked.connect(lambda: ctx.navigate.emit("diagnose"))
        self.btn_fw = QPushButton("Firmware rasmi ah")
        self.btn_fw.clicked.connect(lambda: ctx.navigate.emit("firmware"))
        actions.addWidget(self.btn_diag)
        actions.addWidget(self.btn_fw)
        actions.addStretch(1)
        self.detail.body.addLayout(actions)
        self.detail.body.addStretch(1)
        mid.addWidget(self.detail, 3)

        live = label("●  Wuu socdaa", "Muted")
        live.setStyleSheet(f"color: {theme.OK_DOT};")
        log_panel = Panel("Log toos ah", right=live, padding=0, name="LogPanel")
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("Log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        log_panel.body.addWidget(self.log_view, 1)
        foot = QHBoxLayout()
        foot.setContentsMargins(14, 0, 14, 10)
        open_logs = QPushButton("Fur folder-ka log")
        open_logs.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(ctx.cfg.logs_dir))))
        foot.addStretch(1)
        foot.addWidget(open_logs)
        log_panel.body.addLayout(foot)
        mid.addWidget(log_panel, 2)
        root.addLayout(mid, 3)

        # recent tickets
        reload_btn = QPushButton("Cusboonaysii")
        reload_btn.clicked.connect(self.reload_tickets)
        tickets = Panel("Shaqooyinkii u dambeeyay", right=reload_btn, padding=0)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["TIKIDH", "SERIAL", "CABASHO", "FARSAMAYAQAAN", "XAALAD", "TAARIIKH"])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)
        tickets.body.addWidget(self.table)
        root.addWidget(tickets, 2)

        ctx.devices_changed.connect(self.on_devices)
        ctx.device_selected.connect(self.on_selected)
        ctx.log_line.connect(self.on_log)
        ctx.tickets_changed.connect(self.reload_tickets)
        self.on_selected(None)
        self.reload_tickets()

    # --- devices ---
    @Slot(list)
    def on_devices(self, devices: list[Device]) -> None:
        n = len(devices)
        now = _dt.datetime.now().strftime("%H:%M:%S")
        self.subtitle.setText(
            f"{n} qalab ayaa ku xiran · la cusboonaysiiyay {now}" if n
            else f"Qalab lama helin · la cusboonaysiiyay {now}")
        self.cards_stack.setCurrentIndex(1 if n else 0)

        self.cards.blockSignals(True)
        self.cards.clear()
        for d in devices:
            text_mode, color = MODE_LABEL[d.mode]
            sub = " · ".join(x for x in (d.serial, f"Android {d.android}" if d.android else "") if x)
            item = QListWidgetItem(phone_icon(color), f"{d.label}\n{sub}\n{text_mode}")
            item.setData(Qt.ItemDataRole.UserRole, d.serial)
            item.setSizeHint(QSize(288, 84))
            item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            item.setToolTip(f"{d.label} — {text_mode}")
            self.cards.addItem(item)
            if d.serial == self.ctx.selected:
                item.setSelected(True)
        self.cards.blockSignals(False)
        # auto-select the only device
        if self.ctx.selected is None and n == 1:
            self.ctx.select(devices[0].serial)
            self.cards.item(0).setSelected(True)

    def _on_pick(self) -> None:
        items = self.cards.selectedItems()
        self.ctx.select(items[0].data(Qt.ItemDataRole.UserRole) if items else None)

    @Slot(object)
    def on_selected(self, dev: Device | None) -> None:
        has = dev is not None
        self.btn_diag.setEnabled(has)
        self.btn_fw.setEnabled(has)
        self.detail.title.setText(f"{dev.label} — Xogta qalabka" if has else "Xogta qalabka")
        if not has:
            for key in self.info.values:
                self.info.set(key, "")
            return
        self.info.set("model", dev.model)
        self.info.set("serial", dev.serial)
        self.info.set("brand", dev.brand)
        self.info.set("android", dev.android)
        self.info.set("build", dev.build_id)
        self.info.set("imei", dev.imei)
        self.info.set("bootloader", bootloader_text(dev))
        self.info.set("mode", MODE_LABEL[dev.mode][0])

    # --- log ---
    @Slot(object)
    def on_log(self, line: LogLine) -> None:
        color = theme.LOG_LEVEL_COLORS.get(line.level, theme.LINK)
        jid = f' <span style="color:{theme.FAINT}">[{line.job_id}]</span>' if line.job_id else ""
        self.log_view.appendHtml(
            f'<span style="color:{theme.FAINT}">{line.ts}</span> '
            f'<span style="color:{color}">{html.escape(line.level):<5}</span>{jid} '
            f'{html.escape(line.message)}')

    # --- tickets ---
    @Slot()
    def reload_tickets(self) -> None:
        rows = self.ctx.store.recent_tickets(20)
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            created = _dt.datetime.fromtimestamp(row["created"]).strftime("%Y-%m-%d %H:%M")
            values = [row["id"], row["serial"] or "", row["complaint"] or "",
                      row["technician"] or "", row["status"], created]
            for c, val in enumerate(values):
                it = QTableWidgetItem(str(val))
                if c in (0, 1, 5):
                    it.setFont(theme.mono_font(9))
                if c == 4:
                    bg, fg = theme.STATUS_COLORS[TICKET_STATUS.get(str(val), Status.SKIP)]
                    it.setForeground(QColor(fg))
                    it.setText(str(val).upper())
                self.table.setItem(r, c, it)
        if not rows:
            self.table.setRowCount(1)
            it = QTableWidgetItem("Weli tikidh lama furin.")
            it.setForeground(QColor(theme.MUTED))
            self.table.setItem(0, 0, it)
            self.table.setSpan(0, 0, 1, 6)
        else:
            self.table.clearSpans()
