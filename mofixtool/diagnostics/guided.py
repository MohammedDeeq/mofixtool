"""Guided hardware tests that need the helper app on the phone.

Each test is: launch on the phone (helper.HelperClient) -> the technician and
customer interact -> the app returns raw measurements -> an `evaluate_*`
function here turns them into a DiagResult. The verdict is made on the PC from
the raw numbers (the app's own status is only used for abort/skip), so
thresholds can be tuned without reinstalling the app.

Expected `data` per test (helper protocol 1):
  touch       {"cols": 4, "rows": 6, "hit": [0, 1, ...], "ended": "all|volume|timeout"}
  sensors     {"accelerometer": {"present", "samples", "magnitude_mean"},
               "gyroscope":     {"present", "samples", "max_abs"},
               "proximity":     {"present", "near", "far", "max_range"}}
  camera      {"cameras": [{"id", "facing", "opened", "captured",
                            "focus_ms", "mean_luma", "error"}]}
  audio_loop  {"paths": [{"output", "input", "tone_hz", "detected_hz",
                          "snr_db", "peak_dbfs"}]}
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from ..core.adb import Adb
from ..core.device import Device, Mode
from ..core.logbus import LogBus
from .helper import (HelperClient, HelperError, HelperProtocolError,
                     HelperResult, HelperTimeout, PACKAGE)
from .result import DiagResult, Status

# thresholds
GRAVITY_RANGE = (8.0, 11.6)        # m/s^2, phone lying still
GYRO_MIN_ROTATION = 0.5            # rad/s peak while the phone is rotated
SENSOR_MIN_SAMPLES = 10
CAMERA_DARK_LUMA = 8               # 0-255 mean luma; below = black frame
CAMERA_SLOW_FOCUS_MS = 2000
TONE_TOLERANCE = 0.03              # detected tone within ±3 %
SNR_PASS_DB = 15.0
SNR_WARN_DB = 8.0

_ORDER = {Status.PASS: 0, Status.SKIP: 0, Status.WARN: 1, Status.FAIL: 2}


def _worse(a: Status, b: Status) -> Status:
    return a if _ORDER[a] >= _ORDER[b] else b


def _f(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _aborted(check: str, title: str, res: HelperResult) -> DiagResult | None:
    if res.status in ("aborted", "skip"):
        why = "; ".join(res.errors) or ("farsamayaqaanka ayaa joojiyay"
                                        if res.status == "aborted" else "app-ka ayaa booday")
        return DiagResult(check, title, Status.SKIP, f"Tijaabada lama dhammaystirin: {why}")
    return None


# --- evaluators (pure: HelperResult -> DiagResult) ---
def evaluate_touch(res: HelperResult) -> DiagResult:
    title = "Taabashada — grid-ka"
    if (r := _aborted("touch", title, res)):
        return r
    cols, rows = int(_f(res.data.get("cols"))), int(_f(res.data.get("rows")))
    total = cols * rows
    if total <= 0:
        raise HelperProtocolError("touch: cols/rows khaldan")
    hit = {int(_f(i, -1)) for i in res.data.get("hit", [])} & set(range(total))
    missed = sorted(set(range(total)) - hit)
    ended = str(res.data.get("ended", ""))     # "all" | "volume" | "timeout" (app >= 0.2)
    metrics = {"cols": cols, "rows": rows, "hit": sorted(hit), "missed": missed,
               "ended": ended}
    if not missed:
        return DiagResult("touch", title, Status.PASS,
                          f"{total} / {total} qayb way jawaabeen", metrics=metrics)
    where = _regions(missed, cols, rows)
    if ended == "timeout":
        # nobody pressed volume-down: more likely unfinished than a dead zone
        return DiagResult(
            "touch", title, Status.WARN,
            f"Lama dhammaystirin: {len(hit)} / {total} · waqtiga ayaa dhammaaday",
            likely_cause=f"Qaybaha aan la taaban: {where}.",
            recommendation="Ku celi tijaabada. Haddii qayb aanay jawaabin, riix "
                           "Volume ↓ si loo xaqiijiyo cilladda.",
            metrics=metrics)
    return DiagResult(
        "touch", title, Status.FAIL,
        f"{len(hit)} / {total} qayb ayaa jawaabay · ma shaqeeyo: {where}",
        likely_cause="Qaybo ka mid ah digitizer-ka (touch layer) ma diiwaangelin "
                     "taabasho — dildilaac, flex ama connector.",
        recommendation="Ku celi tijaabada adigoo ka saaray screen protector-ka; "
                       "haddii ay sii jirto, beddel shaashadda/digitizer-ka.",
        metrics=metrics)


def _cell_name(i: int, cols: int, rows: int) -> str:
    """Screen region of a cell, from its centre: sare/dhexe/hoose - bidix/dhexe/midig."""
    r, c = divmod(i, cols)
    y, x = (r + 0.5) / rows, (c + 0.5) / cols
    v = "sare" if y < 1 / 3 else ("hoose" if y > 2 / 3 else "dhexe")
    h = "bidix" if x < 1 / 3 else ("midig" if x > 2 / 3 else "dhexe")
    return f"{v}-{h}"


def _regions(cells: list[int], cols: int, rows: int) -> str:
    """'sare-bidix ×3, hoose-midig' — grouped, in screen order."""
    counts: dict[str, int] = {}
    for i in cells:
        name = _cell_name(i, cols, rows)
        counts[name] = counts.get(name, 0) + 1
    return ", ".join(f"{n} ×{k}" if k > 1 else n for n, k in counts.items())


def evaluate_sensors(res: HelperResult) -> DiagResult:
    title = "Sensor-yada — accel, gyro, proximity"
    if (r := _aborted("sensors", title, res)):
        return r
    d = res.data
    status = Status.PASS
    causes: list[str] = []
    recs: list[str] = []
    parts: list[str] = []

    acc = d.get("accelerometer") or {}
    if not acc.get("present"):
        status = Status.FAIL
        causes.append("Accelerometer lama helin.")
        parts.append("accel: maqan")
    elif _f(acc.get("samples")) < SENSOR_MIN_SAMPLES:
        status = Status.FAIL
        causes.append("Accelerometer-ku xog ma soo dirin.")
        parts.append("accel: xog la'aan")
    else:
        g = _f(acc.get("magnitude_mean"))
        lo, hi = GRAVITY_RANGE
        if lo <= g <= hi:
            parts.append(f"accel {g:.1f} m/s²")
        else:
            status = _worse(status, Status.WARN)
            causes.append(f"Accelerometer-ku wuxuu akhriyay {g:.1f} m/s² (≈9.8 la filayay).")
            recs.append("Calibrate-garee sensor-ka; haddii ay sii jirto, sensor/board.")
            parts.append(f"accel {g:.1f} ?")

    gyro = d.get("gyroscope") or {}
    if not gyro.get("present"):
        parts.append("gyro: kuma jiro qalabkan")   # many budget phones ship none
    elif _f(gyro.get("max_abs")) < GYRO_MIN_ROTATION:
        status = Status.FAIL
        causes.append("Gyroscope-ku ma dareemin wareejinta teleefanka.")
        recs.append("Hubi in teleefanka la wareejiyay inta tijaabadu socotay; "
                    "haddii haa, gyro/IMU ayaa xun.")
        parts.append("gyro: ma dhaqaaqo")
    else:
        parts.append(f"gyro {_f(gyro.get('max_abs')):.1f} rad/s")

    prox = d.get("proximity") or {}
    if not prox.get("present"):
        status = _worse(status, Status.WARN)
        causes.append("Proximity sensor lama helin (shaashaddu ma demi doonto wicitaanka).")
        parts.append("proximity: maqan")
    elif not (prox.get("near") and prox.get("far")):
        status = Status.FAIL
        state = "had iyo jeer 'near'" if prox.get("near") else "weligiis ma arag 'near'"
        causes.append(f"Proximity sensor-ku {state}.")
        recs.append("Ka saar screen protector/case-ka daboolaya sensor-ka sare, "
                    "kadib ku celi; haddii kale sensor/flex.")
        parts.append("proximity: xun")
    else:
        parts.append("proximity OK")

    return DiagResult("sensors", title, status, " · ".join(parts),
                      likely_cause=" ".join(causes), recommendation=" ".join(recs),
                      metrics={"accelerometer": acc, "gyroscope": gyro, "proximity": prox})


def evaluate_camera(res: HelperResult) -> DiagResult:
    title = "Kamarada"
    if (r := _aborted("camera", title, res)):
        return r
    cams = [c for c in res.data.get("cameras", []) if isinstance(c, dict)]
    if not cams:
        return DiagResult("camera", title, Status.FAIL, "Kamarad lama helin",
                          likely_cause="Camera HAL-ku wax kamarad ah ma soo bandhigin.",
                          recommendation="Dib u kici; haddii ay sii jirto, camera module/flex.")
    status = Status.PASS
    causes: list[str] = []
    recs: list[str] = []
    parts: list[str] = []
    for c in cams:
        name = f"{c.get('facing', '?')} #{c.get('id', '?')}"
        if not c.get("opened"):
            status = Status.FAIL
            causes.append(f"Kamarada {name} lama furi karo ({c.get('error') or 'error'}).")
            recs.append(f"Kamarada {name}: hubi connector/module.")
            parts.append(f"{name}: ma furmo")
        elif not c.get("captured"):
            status = Status.FAIL
            causes.append(f"Kamarada {name} way furantay laakiin sawir ma qaadin.")
            parts.append(f"{name}: sawir ma qaado")
        else:
            notes = []
            if _f(c.get("mean_luma"), 255) < CAMERA_DARK_LUMA:
                status = _worse(status, Status.WARN)
                causes.append(f"Sawirka {name} waa madow — lens daboolan ama sensor xun.")
                recs.append(f"Nadiifi lens-ka {name} oo ku celi meel iftiin leh.")
                notes.append("madow")
            focus = _f(c.get("focus_ms"))
            if focus > CAMERA_SLOW_FOCUS_MS:
                status = _worse(status, Status.WARN)
                causes.append(f"Autofocus-ka {name} wuu gaabiyaa ({focus:.0f} ms).")
                recs.append("Autofocus gaabis: OIS/AF actuator ama lens wasakh.")
                notes.append("AF gaabis")
            parts.append(f"{name}: " + (", ".join(notes) if notes else "OK"))
    return DiagResult("camera", title, status, " · ".join(parts),
                      likely_cause=" ".join(causes), recommendation=" ".join(recs),
                      metrics={"cameras": cams})


def evaluate_audio_loop(res: HelperResult) -> DiagResult:
    title = "Sameecad → makarafoon (loop)"
    if (r := _aborted("audio_loop", title, res)):
        return r
    paths = [p for p in res.data.get("paths", []) if isinstance(p, dict)]
    if not paths:
        raise HelperProtocolError("audio_loop: 'paths' waa madhan")
    status = Status.PASS
    causes: list[str] = []
    recs: list[str] = []
    parts: list[str] = []
    for p in paths:
        name = f"{p.get('output', '?')}→{p.get('input', '?')}"
        tone, det, snr = _f(p.get("tone_hz")), _f(p.get("detected_hz")), _f(p.get("snr_db"))
        tone_ok = tone > 0 and abs(det - tone) / tone <= TONE_TOLERANCE
        if tone_ok and snr >= SNR_PASS_DB:
            parts.append(f"{name}: OK ({snr:.0f} dB)")
        elif tone_ok and snr >= SNR_WARN_DB:
            status = _worse(status, Status.WARN)
            causes.append(f"{name}: codku wuu daciif yahay (SNR {snr:.0f} dB).")
            recs.append(f"{name}: nadiifi grill-ka/godka mic-ka; hubi water damage.")
            parts.append(f"{name}: daciif")
        else:
            status = Status.FAIL
            heard = f"{det:.0f} Hz" if det > 0 else "waxba"
            causes.append(f"{name}: tone {tone:.0f} Hz ayaa la daaray, mic-ku wuxuu maqlay {heard}.")
            recs.append(f"{name}: hubi speaker-ka iyo mic-ka (flex, connector, gasket).")
            parts.append(f"{name}: ma maqlin")
    return DiagResult("audio_loop", title, status, " · ".join(parts),
                      likely_cause=" ".join(causes), recommendation=" ".join(recs),
                      metrics={"paths": paths})


@dataclass(frozen=True)
class GuidedTest:
    id: str
    title: str
    params: dict
    timeout: float                         # PC-side wait, longer than the app's
    evaluate: Callable[[HelperResult], DiagResult]


TESTS: dict[str, GuidedTest] = {t.id: t for t in (
    GuidedTest("touch", "Taabashada — grid-ka", {"cols": 4, "rows": 6, "timeout": 90},
               130, evaluate_touch),
    GuidedTest("sensors", "Sensor-yada — accel, gyro, proximity", {"seconds": 20},
               60, evaluate_sensors),
    GuidedTest("camera", "Kamarada", {"facing": "all"}, 90, evaluate_camera),
    GuidedTest("audio_loop", "Sameecad → makarafoon (loop)", {"tone_hz": 1000},
               60, evaluate_audio_loop),
)}
DEFAULT_ORDER = ("touch", "sensors", "camera", "audio_loop")


def helper_ready(device: Device, adb: Adb) -> bool:
    return device.mode == Mode.NORMAL and HelperClient(adb).status(device.serial).compatible


def run_guided(device: Device, adb: Adb, log: LogBus | None = None,
               job_id: str | None = None,
               tests: tuple[str, ...] = DEFAULT_ORDER,
               client: HelperClient | None = None,
               progress: Callable[[int, str, DiagResult | None], None] | None = None
               ) -> list[DiagResult]:
    client = client or HelperClient(adb, log=log)
    if device.mode != Mode.NORMAL:
        return [DiagResult("guided", "Tijaabooyinka guided", Status.SKIP,
                           "Qalabku waa inuu booted yahay oo ADB la oggolaaday.")]
    st = client.status(device.serial)
    if not st.compatible:
        why = ("lama rakibin" if not st.installed
               else f"version {st.version_name} aad buu u duug yahay")
        return [DiagResult("guided", "Tijaabooyinka guided", Status.SKIP,
                           f"Helper app-ka ({PACKAGE}) {why}.",
                           recommendation="Rakib: python -m mofixtool helper install "
                                          "<serial> mofix-helper.apk")]
    results: list[DiagResult] = []
    for i, test_id in enumerate(tests, 1):
        t = TESTS[test_id]
        if progress:
            progress(i, test_id, None)
        try:
            res = client.run_test(device, t.id, t.params, timeout=t.timeout, job_id=job_id)
            diag = t.evaluate(res)
            diag.metrics.setdefault("helper_duration_s", round(res.duration, 1))
        except HelperTimeout as exc:
            diag = DiagResult(t.id, t.title, Status.SKIP, str(exc),
                              recommendation="Hubi in shaashadda teleefanka ay furan "
                                             "tahay oo tijaabada la dhammaystiray.")
        except HelperError as exc:
            diag = DiagResult(t.id, t.title, Status.SKIP, f"Helper khalad: {exc}")
        results.append(diag)
        if progress:
            progress(i, test_id, diag)
        if log:
            log.emit("INFO", f"{diag.title}: {diag.badge} — {diag.summary}", job_id)
    return results
