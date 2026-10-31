"""Runs a suite of diagnostics against a device and returns all results."""
from __future__ import annotations

from typing import Callable

from ..core.adb import Adb
from ..core.device import Device, Mode
from ..core.logbus import LogBus
from .result import DiagResult, Status
from . import (battery, network, audio, display, storage, fingerprint,
               guided as guided_mod)
from .helper import HelperClient

# Each entry: (id, callable). Guided tests are opt-in via the `guided` flag.
_SUITE: list[tuple[str, Callable[[Device, Adb], DiagResult]]] = [
    ("battery", battery.run),
    ("storage", storage.run),
    ("network", network.run),
    ("display", display.run),
    ("audio", audio.run),
    ("fingerprint", fingerprint.run),
]

# Shown in progress output before a check has produced its own title.
LABELS = {
    "battery": "Batteriga", "storage": "Kaydka", "network": "Network",
    "display": "Shaashadda", "audio": "Audio", "fingerprint": "Fingerprint",
    "touch": "Taabashada", "sensors": "Sensor-yada", "camera": "Kamarada",
    "audio_loop": "Sameecad → makarafoon",
}

# progress(step, total, label, result): called with result=None when a check
# starts and again with its DiagResult when it ends.
Progress = Callable[[int, int, str, "DiagResult | None"], None]


def run_all(device: Device, adb: Adb, log: LogBus | None = None,
            job_id: str | None = None, guided_audio: bool = False,
            guided: bool = False,
            guided_tests: tuple[str, ...] = guided_mod.DEFAULT_ORDER,
            progress: Progress | None = None
            ) -> list[DiagResult]:
    """guided=True adds the helper-app tests (touch grid, sensors, camera,
    speaker->mic loop). Without the helper app installed those come back as
    SKIP and the legacy guided audio record test runs instead."""
    results: list[DiagResult] = []
    if device.mode != Mode.NORMAL:
        # Most reads need a booted, authorized device.
        return [DiagResult("_mode", "Diagnostics", Status.SKIP,
                           f"Qalabku kuma jiro mode booted/authorized "
                           f"({device.mode.value}).")]
    helper_ok = guided and HelperClient(adb).status(device.serial).compatible
    if guided and not helper_ok:
        guided_audio = True          # best we can do without the helper app
    total = len(_SUITE) + (len(guided_tests) if helper_ok else 0)
    for step, (check_id, fn) in enumerate(_SUITE, 1):
        if progress:
            progress(step, total, LABELS.get(check_id, check_id), None)
        try:
            if check_id == "audio":
                res = audio.run(device, adb, guided=guided_audio)
            else:
                res = fn(device, adb)
        except Exception as exc:  # a diagnostic must never crash the suite
            res = DiagResult(check_id, check_id, Status.SKIP,
                             f"Khalad baaris: {exc}")
        results.append(res)
        if progress:
            progress(step, total, LABELS.get(check_id, check_id), res)
        if log:
            log.emit("INFO", f"{res.title}: {res.badge} — {res.summary}", job_id)
    if guided:
        def guided_progress(i: int, test_id: str, res: DiagResult | None) -> None:
            if progress and helper_ok:
                progress(len(_SUITE) + i, total, LABELS.get(test_id, test_id), res)
        results += guided_mod.run_guided(device, adb, log, job_id, guided_tests,
                                         progress=guided_progress)
    return results


def summarize(results: list[DiagResult]) -> dict[str, int]:
    counts = {"pass": 0, "warn": 0, "fail": 0, "skip": 0}
    for r in results:
        counts[r.status.value] += 1
    return counts
