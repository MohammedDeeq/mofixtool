"""Background workers. Each one only calls existing engine functions and
reports back through signals, so the UI thread never blocks on adb/fastboot.
"""
from __future__ import annotations

import dataclasses
import threading
import traceback

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot

from ..config import Config
from ..core.adb import Adb
from ..core.consent import ConsentError, ConsentRecord, require_consent
from ..core.device import Detector, Device, Mode
from ..core.jobs import Job, State
from ..core.logbus import LogBus
from ..diagnostics import battery, runner
from ..software.firmware import Firmware, Flasher, preflight_flash


class ScanWorker(QObject):
    """Polls Detector.scan() on its own thread. Lives in a QThread."""

    scanned = Signal(list)

    def __init__(self, cfg: Config, log: LogBus, usb_lock: threading.Lock,
                 interval_ms: int = 3000) -> None:
        super().__init__()
        self.detector = Detector(cfg, log)
        self.usb_lock = usb_lock
        self.interval_ms = interval_ms
        self._timer: QTimer | None = None

    @Slot()
    def start(self) -> None:
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.scan_now)
        self.scan_now()

    @Slot()
    def scan_now(self) -> None:
        if self._timer:
            self._timer.stop()
        # Skip this round while a flash owns the USB link.
        if self.usb_lock.acquire(blocking=False):
            try:
                devices = self.detector.scan()
                # copies: the detector keeps mutating its own Device objects
                self.scanned.emit([dataclasses.replace(d) for d in devices])
            finally:
                self.usb_lock.release()
        if self._timer:
            self._timer.start(self.interval_ms)


class DiagWorker(QThread):
    done = Signal(object, list)      # job, list[DiagResult]
    error = Signal(object, str)      # job, message
    progress = Signal(int, int, str, bool)   # step, total, label, finished

    def __init__(self, job: Job, device: Device, adb: Adb, log: LogBus,
                 guided: bool) -> None:
        super().__init__()
        self.job, self.device, self.adb, self.log = job, device, adb, log
        self.guided = guided

    def run(self) -> None:
        job = self.job
        try:
            job.transition(State.PREFLIGHT, f"mode {self.device.mode.value}")
            job.transition(State.EXECUTING, "run_all")
            results = runner.run_all(
                self.device, self.adb, self.log, job.id, guided=self.guided,
                progress=lambda step, total, label, res:
                    self.progress.emit(step, total, label, res is not None))
            job.data["summary"] = runner.summarize(results)
            job.transition(State.VERIFYING)
            job.transition(State.DONE)
            self.done.emit(job, results)
        except Exception as exc:  # never let a worker die silently
            job.fail(str(exc))
            self.log.error(f"baaritaan fashilmay: {exc}", job.id)
            self.error.emit(job, f"{exc}\n{traceback.format_exc(limit=3)}")


def read_battery(device: Device, adb: Adb) -> int | None:
    """Battery % via the existing battery diagnostic (booted devices only)."""
    if device.mode != Mode.NORMAL:
        return None
    level = battery.run(device, adb).metrics.get("level")
    return level if isinstance(level, int) else None


class PreflightWorker(QThread):
    """preflight_flash hashes the whole firmware file, so it runs off-thread."""

    done = Signal(object, object)    # PreflightResult, battery % | None

    def __init__(self, device: Device, fw: Firmware, cfg: Config, adb: Adb,
                 battery_pct: int | None, usb_stable: bool,
                 consent_ok: bool) -> None:
        super().__init__()
        self.device, self.fw, self.cfg, self.adb = device, fw, cfg, adb
        self.battery_pct, self.usb_stable = battery_pct, usb_stable
        self.consent_ok = consent_ok

    def run(self) -> None:
        pct = read_battery(self.device, self.adb)
        if pct is None:
            pct = self.battery_pct
        res = preflight_flash(self.device, self.fw, self.cfg, battery_pct=pct,
                              usb_stable=self.usb_stable,
                              consent_ok=self.consent_ok)
        self.done.emit(res, pct)


class FlashWorker(QThread):
    done = Signal(object, bool, str)   # job, ok, message

    def __init__(self, job: Job, device: Device, fw: Firmware,
                 partitions: dict[str, str], consent: ConsentRecord,
                 cfg: Config, log: LogBus, usb_lock: threading.Lock,
                 battery_pct: int | None, usb_stable: bool) -> None:
        super().__init__()
        self.job, self.device, self.fw = job, device, fw
        self.partitions, self.consent = partitions, consent
        self.cfg, self.log, self.usb_lock = cfg, log, usb_lock
        self.battery_pct, self.usb_stable = battery_pct, usb_stable

    def run(self) -> None:
        job = self.job
        with self.usb_lock:          # pauses device polling for the whole flash
            try:
                # Re-check everything right before touching the device.
                job.transition(State.PREFLIGHT, self.fw.file)
                consent = require_consent(self.consent)
                pf = preflight_flash(self.device, self.fw, self.cfg,
                                     battery_pct=self.battery_pct,
                                     usb_stable=self.usb_stable,
                                     consent_ok=consent.is_valid_for_destructive()[0])
                if not pf.ok:
                    msg = pf.first_failure() or "pre-flight fashilmay"
                    job.fail(msg)
                    self.done.emit(job, False, msg)
                    return
                job.transition(State.EXECUTING, f"{len(self.partitions)} partition")
                ok = Flasher(self.cfg, self.log).flash(
                    self.device, self.fw, self.partitions, job.id)
                if not ok:
                    job.fail("flash fashilmay")
                    self.done.emit(job, False, "Flash-ku wuu fashilmay — eeg log-ga.")
                    return
                job.transition(State.VERIFYING, "dhammaan partition-yada OK")
                job.transition(State.DONE, "reboot la diray")
                self.done.emit(job, True, "Flash-ku wuu dhammaaday. Qalabku wuu "
                                          "dib u kacayaa.")
            except ConsentError as exc:
                job.fail(str(exc))
                self.done.emit(job, False, str(exc))
            except Exception as exc:
                job.fail(str(exc))
                self.log.error(f"flash khalad: {exc}", job.id)
                self.done.emit(job, False, str(exc))


def start_scanner(cfg: Config, log: LogBus, usb_lock: threading.Lock,
                  interval_ms: int = 3000) -> tuple[QThread, ScanWorker]:
    thread = QThread()
    thread.setObjectName("mofix-scanner")
    worker = ScanWorker(cfg, log, usb_lock, interval_ms)
    worker.moveToThread(thread)
    thread.started.connect(worker.start)
    thread.start()
    return thread, worker


class FnWorker(QThread):
    """Runs one engine function off the UI thread; emits its result or error.
    Used by the Repair and Screenlock screens (short, read-only adb work)."""

    done = Signal(object)        # the function's return value
    failed = Signal(str)

    def __init__(self, fn) -> None:
        super().__init__()
        self.fn = fn

    def run(self) -> None:
        try:
            self.done.emit(self.fn())
        except Exception as exc:
            self.failed.emit(f"{exc}\n{traceback.format_exc(limit=3)}")


class BackupWorker(QThread):
    """Runs BackupManager.create off the UI thread (adb pull + encrypt)."""

    done = Signal(object)        # BackupResult
    failed = Signal(str)

    def __init__(self, manager, device: Device, ticket_id: str,
                 job: Job | None = None) -> None:
        super().__init__()
        self.manager, self.device = manager, device
        self.ticket_id, self.job = ticket_id, job

    def run(self) -> None:
        try:
            self.done.emit(self.manager.create(self.device, self.ticket_id, self.job))
        except Exception as exc:
            self.failed.emit(f"{exc}\n{traceback.format_exc(limit=3)}")
