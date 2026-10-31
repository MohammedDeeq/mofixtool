"""The Device model and the detector that keeps the connected set current."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from ..config import Config, CONFIG
from .adb import Adb
from .fastboot import Fastboot
from .logbus import LogBus


class Mode(str, Enum):
    NORMAL = "normal"        # booted, adb authorized
    UNAUTHORIZED = "unauthorized"  # adb present, USB debugging not allowed yet
    RECOVERY = "recovery"
    FASTBOOT = "fastboot"    # bootloader / download
    OFFLINE = "offline"
    UNKNOWN = "unknown"


@dataclass
class Device:
    serial: str
    mode: Mode = Mode.UNKNOWN
    brand: str = ""
    model: str = ""
    name: str = ""
    android: str = ""
    build_id: str = ""        # firmware / build fingerprint
    imei: str = ""
    bootloader_unlocked: Optional[bool] = None
    first_seen: float = field(default_factory=time.time)

    @property
    def label(self) -> str:
        return f"{self.brand} {self.model}".strip() or self.serial


class Detector:
    """Enumerates devices across adb + fastboot and enriches each with info.

    This is pure polling (portable across OSes). An optional pyudev/wmi
    hotplug source can call `scan()` on USB events for lower latency.
    """

    def __init__(self, cfg: Config = CONFIG, log: LogBus | None = None) -> None:
        self.cfg = cfg
        self.adb = Adb(cfg)
        self.fastboot = Fastboot(cfg)
        self.log = log
        self._known: dict[str, Device] = {}

    def _log(self, level: str, msg: str) -> None:
        if self.log:
            self.log.emit(level, msg)

    def scan(self) -> list[Device]:
        self.adb.start_server()
        seen: dict[str, Device] = {}

        # adb side
        for ref in self.adb.devices():
            dev = self._known.get(ref.serial) or Device(serial=ref.serial)
            if ref.state == "device":
                dev.mode = Mode.NORMAL
                self._enrich_android(dev)
            elif ref.state == "unauthorized":
                dev.mode = Mode.UNAUTHORIZED
                self._log("ADB", f"sug oggolaansho · {ref.serial}")
            elif ref.state == "recovery":
                dev.mode = Mode.RECOVERY
            elif ref.state == "offline":
                dev.mode = Mode.OFFLINE
            seen[ref.serial] = dev

        # fastboot side
        for serial in self.fastboot.devices():
            dev = self._known.get(serial) or Device(serial=serial)
            dev.mode = Mode.FASTBOOT
            dev.bootloader_unlocked = self.fastboot.is_unlocked(serial)
            product = self.fastboot.getvar(serial, "product")
            if product:
                dev.model = dev.model or product
            seen[serial] = dev

        # emit connect / disconnect events
        for serial, dev in seen.items():
            if serial not in self._known:
                self._log("USB", f"qalab cusub · {dev.label} ({dev.mode.value})")
        for serial in self._known:
            if serial not in seen:
                self._log("USB", f"qalab ka baxay · {serial}")

        self._known = seen
        return list(seen.values())

    def _enrich_android(self, dev: Device) -> None:
        props = self.adb.getprop(dev.serial)
        if not props:
            return
        dev.brand = props.get("ro.product.brand", dev.brand)
        dev.model = props.get("ro.product.model", dev.model)
        dev.name = props.get("ro.product.name", dev.name)
        dev.android = props.get("ro.build.version.release", dev.android)
        dev.build_id = props.get("ro.build.display.id", dev.build_id)
        # IMEI needs a privileged call; best-effort.
        imei = self.adb.shell(dev.serial, "service", "call", "iphonesubinfo", "1")
        # (parsing the service-call blob is device-specific; left to a helper)
        self._log("INFO", f"getprop · {len(props)} qiime · {dev.label}")
