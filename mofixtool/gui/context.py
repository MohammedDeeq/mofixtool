"""Shared GUI state: engine objects + the Qt signals pages listen to.

Everything here lives on the GUI thread. Worker threads reach the GUI only
through signals (Qt queues cross-thread emissions automatically), and the
SQLite Store is only ever touched from the GUI thread.
"""
from __future__ import annotations

import threading
import time
from typing import Optional

from PySide6.QtCore import QObject, Signal

from ..config import Config, CONFIG
from ..core.adb import Adb
from ..core.device import Device
from ..core.jobs import Job
from ..core.logbus import LogBus
from ..db.store import Store


class AppContext(QObject):
    log_line = Signal(object)            # LogLine, from any thread
    devices_changed = Signal(list)       # list[Device]
    device_selected = Signal(object)     # Device | None
    job_changed = Signal(object)         # Job, from any thread
    tickets_changed = Signal()
    scan_requested = Signal()
    navigate = Signal(str)               # page key

    def __init__(self, cfg: Config = CONFIG) -> None:
        super().__init__()
        self.cfg = cfg
        self.log = LogBus(cfg.logs_dir)
        self.log.subscribe(self.log_line.emit)
        self.store = Store(cfg)
        self.adb = Adb(cfg)
        # Held by the scanner during a scan and by a flash for its whole run,
        # so device polling never talks to the USB link mid-flash.
        self.usb_lock = threading.Lock()

        self.devices: dict[str, Device] = {}
        self.selected: Optional[str] = None
        self._gone_at: dict[str, float] = {}     # serial -> last disconnect
        self._present_since: dict[str, float] = {}
        self.battery_seen: dict[str, int] = {}   # serial -> last known %

        self.job_changed.connect(self.store.save_job)

    # --- devices ---
    def update_devices(self, devices: list[Device]) -> None:
        now = time.time()
        new = {d.serial: d for d in devices}
        for serial in self.devices.keys() - new.keys():
            self._gone_at[serial] = now
            self._present_since.pop(serial, None)
        for serial in new.keys() - self.devices.keys():
            self._present_since[serial] = now
        for d in devices:
            self.store.upsert_device(d.serial, d.brand, d.model, d.imei)
        self.devices = new
        self.devices_changed.emit(devices)
        if self.selected and self.selected not in new:
            self.select(None)
        elif self.selected:
            self.device_selected.emit(new[self.selected])

    def select(self, serial: Optional[str]) -> None:
        self.selected = serial
        self.device_selected.emit(self.devices.get(serial) if serial else None)

    def current(self) -> Optional[Device]:
        return self.devices.get(self.selected) if self.selected else None

    def usb_stable(self, serial: str) -> bool:
        """Connected for at least `usb_stable_seconds` without a drop."""
        since = self._present_since.get(serial)
        return since is not None and time.time() - since >= self.cfg.usb_stable_seconds

    # --- jobs ---
    def track(self, job: Job) -> Job:
        job.on_change = self.job_changed.emit
        self.store.save_job(job)
        return job

    def close(self) -> None:
        self.store.close()
