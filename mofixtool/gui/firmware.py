"""Screen 3 — Firmware wizard: pick official firmware, pre-flight, consent, flash.

The flash button stays disabled until every pre-flight check passes AND the
consent record is complete. The flash worker re-runs pre-flight and
require_consent() itself right before touching the device.
"""
from __future__ import annotations

import dataclasses

from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, Slot
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QHBoxLayout,
                               QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ..core.consent import ConsentRecord, ProofKind
from ..core.device import Device, Mode
from ..core.jobs import Job
from ..diagnostics.result import Status
from ..software.firmware import Firmware, FirmwareLibrary, PreflightResult
from . import theme
from .context import AppContext
from .widgets import Panel, label, wrapped_check
from .workers import FlashWorker, PreflightWorker

PROOF_LABELS = {
    ProofKind.PURCHASE_RECEIPT: "Rasiidka iibka asalka ah",
    ProofKind.ID_MATCH: "Aqoonsiga macmiilka = tikidhka",
    ProofKind.SHOP_SOLD: "Dukaankan ayaa iibiyay",
    ProofKind.OTHER: "Kale (qor faahfaahin)",
}
STEPS = ["Dooro firmware", "Hubin hore", "Consent", "Flash", "Xaqiijin"]


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return str(n)


def parse_partitions(text: str) -> dict[str, str]:
    """'boot = boot.img' (one per line) -> {"boot": "boot.img"}."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        part, _, image = line.replace("=", " ", 1).partition(" ")
        if part and image.strip():
            out[part.strip()] = image.strip()
    return out


class CallWorker(QThread):
    """Run one blocking engine call (e.g. adb reboot) off the UI thread."""

    def __init__(self, fn) -> None:
        super().__init__()
        self.fn = fn

    def run(self) -> None:
        self.fn()


class CheckRow(QWidget):
    def __init__(self, title: str) -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(12)
        self.icon = label("○")
        self.icon.setFixedSize(24, 24)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = label(title)
        self.title.setStyleSheet("font-weight: 500;")
        self.detail = label("Weli lama hubin", "Hint", wrap=True)
        col.addWidget(self.title)
        col.addWidget(self.detail)
        lay.addLayout(col, 1)
        self.set(None, "Weli lama hubin")

    def set(self, passed: bool | None, detail: str, title: str | None = None) -> None:
        if title:
            self.title.setText(title)
        self.detail.setText(detail)
        if passed is None:
            bg, fg, glyph = "transparent", theme.MUTED, "○"
            border = f"border: 1.5px solid #3A424B;"
        else:
            bg, fg = ("#12311F", "#6EE7A0") if passed else ("#3A1616", "#FCA5A5")
            glyph, border = ("✓" if passed else "✕"), "border: 0;"
        self.icon.setText(glyph)
        self.icon.setStyleSheet(f"background: {bg}; color: {fg}; border-radius: 12px; "
                                f"{border} font-weight: 700;")


class FirmwarePage(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("Page")
        self.ctx = ctx
        self.library = FirmwareLibrary(ctx.cfg)
        self.firmware: list[Firmware] = []
        self.preflight: PreflightResult | None = None
        self.preflight_key: tuple | None = None    # what the result was computed for
        self.battery_pct: int | None = None
        self.pf_worker: PreflightWorker | None = None
        self.flash_worker: FlashWorker | None = None
        self.reboot_worker: CallWorker | None = None
        self._last_dev: tuple[str, Mode] | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        page = QWidget()
        page.setObjectName("Page")
        scroll.setWidget(page)
        root = QVBoxLayout(page)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(18)

        self.crumb = label("Guddiga / – / Firmware", "Muted")
        root.addWidget(self.crumb)
        root.addWidget(label("Shub firmware rasmi ah", "H1"))

        # step strip
        steps = QHBoxLayout()
        steps.setSpacing(8)
        self.step_labels: list = []
        for i, name in enumerate(STEPS, 1):
            lb = label(f"  {i}   {name}")
            lb.setMinimumHeight(40)
            lb.setMinimumWidth(60)
            steps.addWidget(lb, 1)
            self.step_labels.append(lb)
        root.addLayout(steps)

        cols = QHBoxLayout()
        cols.setSpacing(18)
        left = QVBoxLayout()
        left.setSpacing(18)
        right = QVBoxLayout()
        right.setSpacing(18)
        cols.addLayout(left, 3)
        cols.addLayout(right, 2)
        root.addLayout(cols)

        # 1. firmware picker
        self.show_all = QCheckBox("Tus dhammaan")
        self.show_all.toggled.connect(self.reload_library)
        pick = Panel("1 · Dooro firmware", right=self.show_all)
        self.fw_list = QListWidget()
        self.fw_list.setMinimumHeight(150)
        self.fw_list.itemSelectionChanged.connect(self._fw_changed)
        pick.body.addWidget(self.fw_list)
        self.fw_info = label("", "Hint", wrap=True)
        self.fw_info.setFont(theme.mono_font(9))
        pick.body.addWidget(self.fw_info)
        lib_row = QHBoxLayout()
        lib_label = label("Library: firmware/index.json", "Hint")
        lib_label.setToolTip(str(self.library.index_path))
        lib_row.addWidget(lib_label, 1)
        add_btn = QPushButton("Ku dar firmware")
        add_btn.clicked.connect(self.add_firmware)
        reload_btn = QPushButton("Dib u akhri")
        reload_btn.clicked.connect(self.reload_library)
        lib_row.addWidget(add_btn)
        lib_row.addWidget(reload_btn)
        pick.body.addLayout(lib_row)
        left.addWidget(pick)

        # 2. pre-flight (the five technical checks)
        self.pf_count = label("", "Hint")
        pf = Panel("2 · Hubinta kahor (Pre-flight)", right=self.pf_count)
        self.check_rows = [CheckRow(t) for t in (
            "Firmware u dhigma model-ka", "Faylka firmware wuu jiraa",
            "Checksum SHA-256 waa sax",
            f"Batteri >= {ctx.cfg.min_battery_percent}%", "USB waa xasiloon")]
        for row in self.check_rows:
            pf.body.addWidget(row)
        pf_btns = QHBoxLayout()
        self.btn_check = QPushButton("Hubi hadda")
        self.btn_check.setObjectName("Primary")
        self.btn_check.clicked.connect(self.run_preflight)
        self.pf_busy = QProgressBar()
        self.pf_busy.setTextVisible(False)
        self.pf_busy.setRange(0, 0)
        self.pf_busy.hide()
        pf_btns.addWidget(self.btn_check)
        pf_btns.addWidget(self.pf_busy, 1)
        pf_btns.addStretch(1)
        pf.body.addLayout(pf_btns)
        left.addWidget(pf)
        left.addStretch(1)

        # 3. consent
        consent = Panel("3 · Milkiyadda + consent")
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        self.f_ticket = QLineEdit(); self.f_ticket.setPlaceholderText("T-0142")
        self.f_tech = QLineEdit(); self.f_tech.setPlaceholderText("Magaca farsamayaqaanka")
        self.f_customer = QLineEdit(); self.f_customer.setPlaceholderText("Magaca macmiilka")
        self.f_proof = QComboBox()
        for kind, text in PROOF_LABELS.items():
            self.f_proof.addItem(text, kind)
        self.f_note = QLineEdit(); self.f_note.setPlaceholderText("Lambarka rasiidka / aqoonsiga")
        self.f_sig = QLineEdit(); self.f_sig.setPlaceholderText("Macmiilku halkan ha ku qoro magaciisa")
        wipe_row, self.f_wipe = wrapped_check(
            "Macmiilku wuu aqbalay in xogta la tirtiri doono "
            "(backup waa la sameeyay ama wuu diiday)", "#FBD38D")
        form.addRow("Tikidh", self.f_ticket)
        form.addRow("Farsamayaqaan", self.f_tech)
        form.addRow("Macmiil", self.f_customer)
        form.addRow("Caddayn", self.f_proof)
        form.addRow("Faahfaahin", self.f_note)
        form.addRow("Saxiix", self.f_sig)
        consent.body.addLayout(form)
        consent.body.addWidget(wipe_row)
        self.consent_status = label("", wrap=True)
        consent.body.addWidget(self.consent_status)
        right.addWidget(consent)
        for w in (self.f_ticket, self.f_tech, self.f_customer, self.f_note, self.f_sig):
            w.textChanged.connect(self._consent_changed)
        self.f_proof.currentIndexChanged.connect(self._consent_changed)
        self.f_wipe.toggled.connect(self._consent_changed)

        # 4. flash
        flash = Panel("4 · Flash")
        flash.body.addWidget(label("Partitions (mid saf kasta: partition = image, "
                                   "magaca faylka ee firmware folder-ka)", "Hint", wrap=True))
        self.f_parts = QPlainTextEdit()
        self.f_parts.setObjectName("Input")
        self.f_parts.setPlaceholderText("boot = boot.img\nsystem = system.img\nvendor = vendor.img")
        self.f_parts.setFixedHeight(96)
        self.f_parts.textChanged.connect(self._sync)
        flash.body.addWidget(self.f_parts)
        ack_row, self.ack = wrapped_check(
            "Waan fahmay in xogta la tirtiri karo, iyo in aanan qalabka ka saarin "
            "USB inta flash-ku socdo.")
        self.ack.toggled.connect(self._sync)
        flash.body.addWidget(ack_row)
        self.btn_bootloader = QPushButton("Dib u kici → bootloader (fastboot)")
        self.btn_bootloader.clicked.connect(self.reboot_bootloader)
        flash.body.addWidget(self.btn_bootloader)
        self.btn_flash = QPushButton("Bilow flash-ka")
        self.btn_flash.setObjectName("Primary")
        self.btn_flash.setMinimumHeight(44)
        self.btn_flash.clicked.connect(self.start_flash)
        flash.body.addWidget(self.btn_flash)
        self.flash_busy = QProgressBar()
        self.flash_busy.setTextVisible(False)
        self.flash_busy.setRange(0, 0)
        self.flash_busy.hide()
        flash.body.addWidget(self.flash_busy)
        self.gate_hint = label("", "Hint", wrap=True)
        self.gate_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        flash.body.addWidget(self.gate_hint)
        right.addWidget(flash)
        right.addStretch(1)

        ctx.device_selected.connect(self.on_selected)
        self.reload_library()
        self.on_selected(ctx.current())
        self._consent_changed()

    # --- device / library ---
    @Slot(object)
    def on_selected(self, dev: Device | None) -> None:
        self.crumb.setText(f"Guddiga / {dev.label if dev else '–'} / Firmware")
        key = (dev.serial, dev.mode) if dev else None
        if key != self._last_dev:          # new device or mode change
            self._last_dev = key
            self.reload_library()
        self._consent_changed()      # the record carries the device serial

    @Slot()
    def add_firmware(self) -> None:
        """Pick a firmware file + its metadata, then register it (copies the
        file into the library on a worker thread)."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Dooro faylka firmware", "",
            "Firmware (*.zip *.tar *.tar.md5 *.img *.bin);;Dhammaan (*)")
        if not path:
            return
        dev = self.ctx.current()
        dlg = _AddDialog(self, Path(path).name,
                         default_model=(dev.model if dev else ""))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        meta = dlg.values()
        if not meta["model"] or not meta["version"]:
            QMessageBox.warning(self, "Firmware", "Model iyo Version waa qasab.")
            return
        self.fw_info.setText(f"Lagu darayaa… {Path(path).name} (koobiyeyn + sha256)")
        self._add_worker = _AddWorker(self.library, Path(path), meta)
        self._add_worker.done.connect(self._on_added)
        self._add_worker.failed.connect(
            lambda m: QMessageBox.warning(self, "Firmware", f"Ku dari waa fashilmay:\n{m}"))
        self._add_worker.start()

    @Slot(object)
    def _on_added(self, fw) -> None:
        self.fw_info.setText(f"✓ Lagu daray: {fw.model} · {fw.version} · "
                             f"{fw.size_bytes / 1e9:.2f} GB")
        self.ctx.log.info(f"firmware la daray: {fw.model} {fw.version}")
        self.reload_library()

    @Slot()
    def reload_library(self) -> None:
        dev = self.ctx.current()
        current = self.selected_fw()
        try:
            items = (self.library.load() if self.show_all.isChecked() or dev is None
                     else self.library.for_device(dev))
        except Exception as exc:     # malformed index.json
            items = []
            self.fw_info.setText(f"index.json lama akhrin karo: {exc}")
        self.firmware = items
        self.fw_list.blockSignals(True)
        self.fw_list.clear()
        for fw in items:
            it = QListWidgetItem(f"{fw.model}  ·  {fw.version}  ·  {fw.region}  ·  {fw.tool}")
            it.setFont(theme.mono_font(9))
            self.fw_list.addItem(it)
            if current and fw.file == current.file:
                it.setSelected(True)
        self.fw_list.blockSignals(False)
        if not items:
            self.fw_list.addItem(QListWidgetItem(
                "Firmware u dhigma lama helin. Ku dar faylal rasmi ah library-ga."))
            self.fw_list.item(0).setFlags(Qt.ItemFlag.NoItemFlags)
        self._fw_changed()

    def selected_fw(self) -> Firmware | None:
        rows = [self.fw_list.row(i) for i in self.fw_list.selectedItems()]
        return self.firmware[rows[0]] if rows and rows[0] < len(self.firmware) else None

    def _fw_changed(self) -> None:
        fw = self.selected_fw()
        if fw:
            self.fw_info.setText(
                f"Version {fw.version} · Android {fw.android} · Gobol {fw.region}\n"
                f"Cabbir {_size(fw.size_bytes)} · Qalab {fw.tool} · {fw.file}\n"
                f"SHA-256 {fw.sha256[:16]}…{fw.sha256[-8:]}")
        elif self.firmware:
            self.fw_info.setText("Dooro firmware.")
        self._sync()

    # --- consent ---
    def consent_record(self) -> ConsentRecord | None:
        dev = self.ctx.current()
        if dev is None:
            return None
        return ConsentRecord(
            ticket_id=self.f_ticket.text().strip(), serial=dev.serial,
            technician=self.f_tech.text().strip(),
            customer_name=self.f_customer.text().strip(),
            ownership_proof=self.f_proof.currentData(),
            proof_note=self.f_note.text().strip(),
            data_wipe_accepted=self.f_wipe.isChecked(),
            customer_signature=self.f_sig.text().strip())

    def _consent_changed(self) -> None:
        rec = self.consent_record()
        if rec is None:
            ok, why = False, "Dooro qalab marka hore."
        else:
            ok, why = rec.is_valid_for_destructive()
        bg, fg = theme.STATUS_COLORS[Status.PASS if ok else Status.WARN]
        self.consent_status.setText(("✓ " if ok else "! ") + why)
        self.consent_status.setStyleSheet(
            f"background: {bg}; color: {fg}; border-radius: 8px; padding: 8px 10px;")
        self._sync()

    # --- pre-flight ---
    def _current_key(self) -> tuple | None:
        dev, fw, rec = self.ctx.current(), self.selected_fw(), self.consent_record()
        if dev is None or fw is None or rec is None:
            return None
        return (dev.serial, dev.mode, fw.file, fw.sha256, rec.is_valid_for_destructive()[0])

    @Slot()
    def run_preflight(self) -> None:
        dev, fw, rec = self.ctx.current(), self.selected_fw(), self.consent_record()
        if dev is None or fw is None or rec is None or self.pf_worker is not None:
            return
        self.preflight = None
        self.preflight_key = self._current_key()
        for row in self.check_rows:
            row.set(None, "Wuu hubinayaa…")
        self.pf_busy.show()
        self.pf_worker = PreflightWorker(
            dataclasses.replace(dev), fw, self.ctx.cfg, self.ctx.adb,
            battery_pct=self.ctx.battery_seen.get(dev.serial),
            usb_stable=self.ctx.usb_stable(dev.serial),
            consent_ok=rec.is_valid_for_destructive()[0])
        self.pf_worker.done.connect(self.on_preflight)
        self.pf_worker.finished.connect(self._pf_finished)
        self._sync()
        self.pf_worker.start()

    @Slot(object, object)
    def on_preflight(self, res: PreflightResult, battery_pct: int | None) -> None:
        self.preflight = res
        self.battery_pct = battery_pct
        if battery_pct is not None and self.ctx.selected:
            self.ctx.battery_seen[self.ctx.selected] = battery_pct
        technical = [c for c in res.checks if not c[0].startswith("Consent")]
        for row, (name, passed, detail) in zip(self.check_rows, technical):
            row.set(passed, detail, title=name)
        passed = sum(1 for _, p, _ in technical if p)
        self.pf_count.setText(f"{passed} / {len(technical)} way gudbeen")
        self.pf_count.setStyleSheet(
            f"color: {theme.STATUS_COLORS[Status.PASS if passed == len(technical) else Status.WARN][1]};")
        self.ctx.log.info(f"pre-flight · {passed}/{len(technical)} · "
                          f"{res.first_failure() or 'dhammaan way gudbeen'}")

    @Slot()
    def _pf_finished(self) -> None:
        self.pf_busy.hide()
        self.pf_worker = None
        self._sync()

    # --- gate ---
    def _gate(self) -> tuple[bool, str]:
        """Return (flash allowed, reason shown under the button)."""
        dev, fw, rec = self.ctx.current(), self.selected_fw(), self.consent_record()
        if self.flash_worker is not None:
            return False, "Flash-ku wuu socdaa — ha ka saarin USB."
        if dev is None:
            return False, "Dooro qalab Guddiga."
        if fw is None:
            return False, "Dooro firmware."
        if fw.tool != "fastboot":
            return False, (f"Firmware-kan wuxuu u baahan yahay {fw.tool}; engine-ka "
                           f"Flasher wuxuu hadda taageeraa fastboot oo kaliya.")
        ok, why = rec.is_valid_for_destructive()
        if not ok:
            return False, f"Consent: {why}"
        if self.preflight is None or self.preflight_key != self._current_key():
            return False, "Riix “Hubi hadda” si pre-flight loo sameeyo."
        if not self.preflight.ok:
            return False, f"Pre-flight: {self.preflight.first_failure()}"
        if dev.mode != Mode.FASTBOOT:
            return False, "Qalabku waa inuu ku jiraa fastboot mode."
        if not parse_partitions(self.f_parts.toPlainText()):
            return False, "Geli ugu yaraan hal partition."
        if not self.ack.isChecked():
            return False, "Calaamadee in aad fahantay digniinta USB."
        return True, "Dhammaan hubintu way gudbeen · consent waa dhammaystiran."

    def _sync(self) -> None:
        allowed, why = self._gate()
        self.btn_flash.setEnabled(allowed)
        self.gate_hint.setText(why)
        dev = self.ctx.current()
        idle = self.flash_worker is None and self.reboot_worker is None
        self.btn_check.setEnabled(idle and self.pf_worker is None
                                  and self._current_key() is not None)
        self.btn_bootloader.setVisible(dev is not None and dev.mode == Mode.NORMAL)
        self.btn_bootloader.setEnabled(idle)
        self._paint_steps()

    def _paint_steps(self) -> None:
        fw_ok = self.selected_fw() is not None
        pf_ok = bool(self.preflight and self.preflight.ok
                     and self.preflight_key == self._current_key())
        rec = self.consent_record()
        consent_ok = bool(rec and rec.is_valid_for_destructive()[0])
        flashing = self.flash_worker is not None
        done = [fw_ok, pf_ok, consent_ok, False, False]
        current = done.index(False) if not flashing else 3
        for i, lb in enumerate(self.step_labels):
            if i < 3 and done[i]:
                style = (f"background: {theme.PANEL}; border: 1px solid {theme.BORDER}; "
                         f"color: #6EE7A0;")
                lb.setText(f"  ✓   {STEPS[i]}")
            elif i == current:
                style = (f"background: #1A2026; border: 1.5px solid {theme.ACCENT}; "
                         f"font-weight: 600;")
                lb.setText(f"  {i + 1}   {STEPS[i]}")
            else:
                style = (f"background: {theme.PANEL}; border: 1px solid {theme.BORDER}; "
                         f"color: {theme.MUTED};")
                lb.setText(f"  {i + 1}   {STEPS[i]}")
            lb.setStyleSheet(style + " border-radius: 10px; padding: 0 8px;")

    # --- actions ---
    @Slot()
    def reboot_bootloader(self) -> None:
        dev = self.ctx.current()
        if dev is None or self.reboot_worker is not None:
            return
        serial = dev.serial
        self.ctx.log.emit("ADB", f"reboot bootloader · {serial}")
        self.reboot_worker = CallWorker(lambda: self.ctx.adb.reboot(serial, "bootloader"))
        self.reboot_worker.finished.connect(self._reboot_finished)
        self._sync()
        self.reboot_worker.start()

    @Slot()
    def _reboot_finished(self) -> None:
        self.reboot_worker = None
        self.ctx.scan_requested.emit()
        self._sync()

    @Slot()
    def start_flash(self) -> None:
        allowed, why = self._gate()
        if not allowed:
            QMessageBox.warning(self, "Flash", why)
            return
        dev, fw, rec = self.ctx.current(), self.selected_fw(), self.consent_record()
        partitions = parse_partitions(self.f_parts.toPlainText())
        answer = QMessageBox.warning(
            self, "Xaqiiji flash-ka",
            f"Qalab: {dev.label} ({dev.serial})\nFirmware: {fw.version} · {fw.file}\n"
            f"Partitions: {', '.join(partitions)}\n\n"
            "Xogta qalabka waa la tirtiri karaa. Ha ka saarin USB.\nMa sii wadaa?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.ctx.store.save_consent(rec)
        job = self.ctx.track(Job("flash", dev.serial, rec.ticket_id or None,
                                 data={"firmware": fw.file, "version": fw.version,
                                       "partitions": partitions}))
        self.ctx.log.emit("JOB", f"flash bilaabay · {fw.version}", job.id)
        self.flash_worker = FlashWorker(
            job, dataclasses.replace(dev), fw, partitions, rec, self.ctx.cfg,
            self.ctx.log, self.ctx.usb_lock, battery_pct=self.battery_pct,
            usb_stable=self.ctx.usb_stable(dev.serial))
        self.flash_worker.done.connect(self.on_flash_done)
        self.flash_worker.finished.connect(self._flash_finished)
        self.flash_busy.show()
        self._sync()
        self.flash_worker.start()

    @Slot(object, bool, str)
    def on_flash_done(self, job: Job, ok: bool, msg: str) -> None:
        if job.ticket_id:
            self.ctx.store.set_ticket_status(job.ticket_id, "done" if ok else "failed")
            self.ctx.tickets_changed.emit()
        box = QMessageBox.information if ok else QMessageBox.critical
        box(self, "Flash", f"{msg}\n\nJob {job.id} · {job.state.value}")

    @Slot()
    def _flash_finished(self) -> None:
        self.flash_busy.hide()
        self.flash_worker = None
        self.preflight = None            # a fresh pre-flight is needed next time
        for row in self.check_rows:
            row.set(None, "Weli lama hubin")
        self.pf_count.setText("")
        self.ctx.scan_requested.emit()
        self._sync()

    def busy(self) -> bool:
        return self.flash_worker is not None


class _AddWorker(QThread):
    """Register a firmware file off the UI thread (copy GB file + sha256)."""

    done = Signal(object)
    failed = Signal(str)

    def __init__(self, library: FirmwareLibrary, path: Path, meta: dict) -> None:
        super().__init__()
        self.library, self.path, self.meta = library, path, meta

    def run(self) -> None:
        try:
            self.done.emit(self.library.add(
                self.path, model=self.meta["model"], region=self.meta["region"],
                version=self.meta["version"], android=self.meta["android"],
                tool=self.meta["tool"]))
        except Exception as exc:
            self.failed.emit(str(exc))


class _AddDialog(QDialog):
    """Collects the firmware metadata the library needs."""

    def __init__(self, parent, filename: str, default_model: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("Ku dar firmware")
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        lay.addWidget(label(f"Fayl: {filename}", "Hint", wrap=True))
        form = QFormLayout()
        self.model = QLineEdit(default_model)
        self.model.setPlaceholderText("SM-A145F")
        self.version = QLineEdit(); self.version.setPlaceholderText("A145FXXS6BXI2")
        self.region = QLineEdit(); self.region.setPlaceholderText("XSG")
        self.android = QLineEdit(); self.android.setPlaceholderText("14")
        self.tool = QComboBox(); self.tool.addItems(["fastboot", "heimdall"])
        form.addRow("Model *", self.model)
        form.addRow("Version *", self.version)
        form.addRow("Gobol", self.region)
        form.addRow("Android", self.android)
        form.addRow("Qalab", self.tool)
        lay.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def values(self) -> dict:
        return {"model": self.model.text().strip(),
                "version": self.version.text().strip(),
                "region": self.region.text().strip(),
                "android": self.android.text().strip(),
                "tool": self.tool.currentText()}
