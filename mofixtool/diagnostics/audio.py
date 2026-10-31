"""Audio / microphone diagnostic — "why the mic or sound got bad".

Fully automatic electrical checks are limited on stock Android, so this
diagnostic combines what CAN be read automatically (audio HAL state, routing,
mute flags, known-bad indicators in dumpsys) with a short guided record /
playback test the technician runs with the customer present.
"""
from __future__ import annotations

from ..core.adb import Adb
from ..core.device import Device
from .result import DiagResult, Status

_TEST_REMOTE = "/sdcard/mofix_mictest.wav"


def run(device: Device, adb: Adb, guided: bool = False) -> DiagResult:
    audio = adb.dumpsys(device.serial, "audio")
    if not audio:
        return DiagResult("audio", "Sameecadda & makarafoonka", Status.SKIP,
                          "Ma helin xogta audio HAL.")

    causes: list[str] = []
    recs: list[str] = []
    metrics: dict = {}
    status = Status.PASS

    mic_muted = "Mic muted: true" in audio or "mMicMute=true" in audio
    metrics["mic_muted"] = mic_muted
    if mic_muted:
        causes.append("Makarafoonku software ahaan wuu xiran yahay (muted).")
        recs.append("Dami mute; hubi app/permission ku xidhay mic.")
        status = Status.WARN

    # Routing sanity: a speaker stuck on headset route is a common 'no sound'.
    if "Headset" in audio and "connected=true" in audio and \
            device.mode.value == "normal":
        metrics["headset_route"] = True

    if guided:
        # Record 3s from the mic, then play it back on the speaker.
        rec = adb.shell(device.serial, "sh", "-c",
                        f"rm -f {_TEST_REMOTE}; "
                        f"timeout 3 tinycap {_TEST_REMOTE} || "
                        f"am start -a android.provider.MediaStore.RECORD_SOUND",
                        timeout=15)
        metrics["record_attempted"] = rec.ok
        recs.append("Dhageyso duubista; haddii cod yar/bubuqa leh: "
                    "mic/gasket ama water-damage. Haddii aan waxba la duubin: "
                    "mic flex ama connector.")
        status = _worse(status, Status.WARN)
        causes.append("Guided test loo baahan yahay si loo xaqiijiyo mic hardware.")

    summary = ("Audio HAL waa caadi" if status == Status.PASS
               else "Dhibaato audio la tuhunsan — eeg sababaha")
    return DiagResult("audio", "Sameecadda & makarafoonka", status, summary,
                      likely_cause=" ".join(causes),
                      recommendation=" ".join(recs), metrics=metrics)


_ORDER = {Status.PASS: 0, Status.SKIP: 0, Status.WARN: 1, Status.FAIL: 2}


def _worse(a: Status, b: Status) -> Status:
    return a if _ORDER[a] >= _ORDER[b] else b
