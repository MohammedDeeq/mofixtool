"""Firmware (stock ROM) library + reflash orchestration.

Only official firmware is handled. Each firmware file in the library carries
a SHA-256 and metadata (model, region, version). Before any flash the
orchestrator verifies the firmware matches the device and the checksum is
intact (pre-flight), then drives fastboot or heimdall partition by partition.

Reflashing stock firmware repairs software faults and restores the device to
its factory state. It does not, and is not used to, circumvent account locks.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional

from ..config import Config, CONFIG
from ..core.adb import Adb
from ..core.device import Device, Mode
from ..core.fastboot import Fastboot
from ..core.logbus import LogBus


@dataclass
class Firmware:
    file: str                 # path relative to firmware_dir
    model: str
    region: str
    version: str
    android: str
    sha256: str
    tool: str = "fastboot"    # "fastboot" | "heimdall"
    size_bytes: int = 0

    def matches(self, device: Device) -> bool:
        dm = (device.model or "").upper()
        return bool(dm) and self.model.upper() in dm


class FirmwareLibrary:
    """A JSON-indexed folder of firmware files."""

    def __init__(self, cfg: Config = CONFIG) -> None:
        self.cfg = cfg
        self.index_path = cfg.firmware_dir / "index.json"

    def load(self) -> list[Firmware]:
        if not self.index_path.exists():
            return []
        raw = json.loads(self.index_path.read_text("utf-8"))
        return [Firmware(**item) for item in raw]

    def save(self, items: list[Firmware]) -> None:
        self.index_path.write_text(
            json.dumps([asdict(i) for i in items], indent=2, ensure_ascii=False),
            "utf-8")

    def add(self, path: Path, model: str, region: str, version: str,
            android: str, tool: str = "fastboot", copy: bool = True) -> Firmware:
        """Register a firmware file. If `copy` and the file is not already in
        firmware_dir, copy it there (pre-flight reads it from firmware_dir)."""
        path = Path(path)
        dest = self.cfg.firmware_dir / path.name
        if copy and path.resolve() != dest.resolve():
            import shutil
            self.cfg.firmware_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
        src = dest if dest.exists() else path
        digest = sha256_of(src)
        fw = Firmware(file=path.name, model=model, region=region,
                      version=version, android=android, sha256=digest,
                      tool=tool, size_bytes=src.stat().st_size)
        items = self.load()
        items = [i for i in items if i.file != fw.file] + [fw]
        self.save(items)
        return fw

    def for_device(self, device: Device) -> list[Firmware]:
        return [fw for fw in self.load() if fw.matches(device)]


def sha256_of(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


# --- pre-flight for a flash ---
@dataclass
class PreflightResult:
    ok: bool
    checks: list[tuple[str, bool, str]]   # (name, passed, detail)

    def first_failure(self) -> Optional[str]:
        for name, passed, detail in self.checks:
            if not passed:
                return f"{name}: {detail}"
        return None


def preflight_flash(device: Device, fw: Firmware, cfg: Config = CONFIG,
                    battery_pct: int | None = None,
                    usb_stable: bool = True,
                    consent_ok: bool = False) -> PreflightResult:
    fw_path = cfg.firmware_dir / fw.file
    checks: list[tuple[str, bool, str]] = []

    model_ok = fw.matches(device)
    checks.append(("Firmware u dhigma model-ka", model_ok,
                   f"{fw.model} vs {device.model}"))

    exists = fw_path.exists()
    checks.append(("Faylka firmware wuu jiraa", exists, str(fw_path)))

    checksum_ok = exists and sha256_of(fw_path) == fw.sha256
    checks.append(("Checksum SHA-256 waa sax", checksum_ok,
                   "isku mid" if checksum_ok else "isku mid maaha"))

    batt_ok = battery_pct is None or battery_pct >= cfg.min_battery_percent
    checks.append((f"Batteri >= {cfg.min_battery_percent}%", batt_ok,
                   f"{battery_pct}%" if battery_pct is not None else "la garan waayay"))

    checks.append(("USB waa xasiloon", usb_stable,
                   "ma jiro go'itaan" if usb_stable else "go'itaan dhacay"))

    checks.append(("Consent + backup", consent_ok,
                   "diyaar" if consent_ok else "weli maaha"))

    return PreflightResult(all(p for _, p, _ in checks), checks)


class Flasher:
    def __init__(self, cfg: Config = CONFIG, log: LogBus | None = None) -> None:
        self.cfg = cfg
        self.log = log
        self.fastboot = Fastboot(cfg)
        self.adb = Adb(cfg)

    def flash(self, device: Device, fw: Firmware,
              partitions: dict[str, str], job_id: str | None = None) -> bool:
        """partitions: {partition_name: image_filename_inside_extracted_fw}.

        The device must already be in fastboot mode. Each image is flashed in
        turn; a failure stops the run so the device is never left half-flashed
        silently. Returns True only if every partition flashed OK.
        """
        if device.mode != Mode.FASTBOOT:
            if self.log:
                self.log.error("Qalabku kuma jiro fastboot mode.", job_id)
            return False

        base = self.cfg.firmware_dir
        for part, image in partitions.items():
            img_path = base / image
            if self.log:
                self.log.emit("JOB", f"flash {part} <- {image}", job_id)
            res = self.fastboot.flash(device.serial, part, str(img_path))
            if not res.ok:
                if self.log:
                    self.log.error(f"flash {part} fashilmay: {res.stderr}", job_id)
                return False
        if self.log:
            self.log.emit("JOB", "flash dhammaystiran — reboot", job_id)
        self.fastboot.reboot(device.serial)
        return True
