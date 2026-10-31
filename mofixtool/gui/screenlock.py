"""Screenlock screen — forgotten-lock recovery plan (owner-first).

Shows the ordered, data-preserving-first plan from software.screenlock. It
never unlocks or bypasses anything; it guides the owner to official recovery.
"""
from __future__ import annotations

import dataclasses
import html

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (QHBoxLayout, QMessageBox, QProgressBar,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ..core.device import Device
from ..software import screenlock as screenlock_mod
from . import theme
from .context import AppContext
from .widgets import Panel, label, rule
from .workers import FnWorker


class ScreenlockPage(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("Page")
        self.ctx = ctx
        self.worker: FnWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(18)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.crumb = label("Guddiga / – / Quful la iloobay", "Muted")
        titles.addWidget(self.crumb)
        titles.addWidget(label("Quful la iloobay — qorshe soo celin", "H1"))
        head.addLayout(titles)
        head.addStretch(1)
        self.btn = QPushButton("Samee qorshe")
        self.btn.setObjectName("Primary")
        self.btn.clicked.connect(self.build)
        head.addWidget(self.btn)
        root.addLayout(head)

        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        root.addWidget(self.bar)

        # a boundary banner that is always visible
        banner = Panel(padding=14)
        banner.body.addWidget(label(
            "Mofixtool kama gudbo qufulka ama account-ka (FRP). Habka kaliya ee "
            "sharciga ah waa account-ka milkiilaha ama reset consent leh.",
            "WarnText", wrap=True))
        banner.setStyleSheet(f"QFrame#Panel {{ background: #221A0C; "
                             f"border: 1px solid #5C4415; border-radius: 12px; }}")
        root.addWidget(banner)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.holder = QWidget()
        self.holder.setObjectName("Page")
        self.steps_lay = QVBoxLayout(self.holder)
        self.steps_lay.setContentsMargins(0, 0, 0, 0)
        self.steps_lay.setSpacing(14)
        self.steps_lay.addStretch(1)
        scroll.setWidget(self.holder)
        root.addWidget(scroll, 1)

        ctx.device_selected.connect(self.on_selected)
        self.on_selected(ctx.current())

    @Slot(object)
    def on_selected(self, dev: Device | None) -> None:
        self.crumb.setText(f"Guddiga / {dev.label if dev else '–'} / Quful la iloobay")
        self.btn.setEnabled(dev is not None and self.worker is None)

    @Slot()
    def build(self) -> None:
        dev = self.ctx.current()
        if dev is None or self.worker is not None:
            return
        snap = dataclasses.replace(dev)
        self._clear()
        self.bar.setRange(0, 0)
        self.btn.setEnabled(False)
        self.worker = FnWorker(lambda: screenlock_mod.build_plan(snap, self.ctx.adb))
        self.worker.done.connect(self.on_plan)
        self.worker.failed.connect(lambda m: QMessageBox.warning(self, "Quful", m))
        self.worker.finished.connect(self._done)
        self.worker.start()

    @Slot(object)
    def on_plan(self, result) -> None:
        plan, frp = result
        self._clear()
        header = Panel("Xogta qalabka")
        header.body.addWidget(label(
            f"Qalab: {plan.device_label} · Android {plan.lock.android or '-'} · "
            f"Brand {plan.lock.vendor.value}", wrap=True))
        header.body.addWidget(label(plan.lock.detail, "Muted", wrap=True))
        header.body.addWidget(label(f"FRP: {frp.state.value} — {frp.detail}",
                                    "Muted", wrap=True))
        header.body.addWidget(label(
            f"Habab xog-ilaalin ah: {plan.data_preserving_options} "
            "(isku day kuwan HORE inta aanad gaarin reset).", wrap=True))
        self.steps_lay.insertWidget(self.steps_lay.count() - 1, header)

        for s in plan.steps:
            self.steps_lay.insertWidget(self.steps_lay.count() - 1,
                                        self._step_card(s))

    def _step_card(self, s) -> QWidget:
        color = theme.OK_DOT if s.preserves_data else "#FCA5A5"
        card = Panel()
        row = QHBoxLayout()
        row.addWidget(label(f"{s.order}.  {s.title}", "H2"))
        row.addStretch(1)
        chip = label(f"  {s.badge}  ")
        chip.setStyleSheet(f"color: {theme.BG}; background: {color}; "
                           f"border-radius: 6px; font-weight: 600;")
        row.addWidget(chip)
        card.body.addLayout(row)
        card.body.addWidget(rule())
        card.body.addWidget(label(f"U baahan: {s.requires}", "Muted", wrap=True))
        card.body.addWidget(label(s.instructions, wrap=True))
        return card

    def _clear(self) -> None:
        while self.steps_lay.count() > 1:
            item = self.steps_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    @Slot()
    def _done(self) -> None:
        self.bar.setRange(0, 1)
        self.bar.setValue(1)
        self.worker = None
        self.btn.setEnabled(self.ctx.current() is not None)

    def busy(self) -> bool:
        return self.worker is not None
