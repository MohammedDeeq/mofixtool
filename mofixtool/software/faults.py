"""Software fault detection + a repair runner.

detect() classifies the common software failures a shop sees from read-only
evidence (mode, logcat, kernel crash logs, tombstones) and maps each to an
ORDERED fix plan — least-destructive first:

    inspect -> clear caches (no data loss) -> dirty flash stock (keep data,
    brand permitting) -> clean stock flash -> factory reset (data wiped).

RepairRunner.run() then executes that plan through the Job state machine:
non-destructive steps run automatically; any step that erases data stops and
requires the ownership + consent gate, and flashing is handed off to
software.firmware with a chosen firmware. Nothing destructive ever runs on its
own, and FRP / account protection is never touched.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from ..config import Config, CONFIG
from ..core.adb import Adb
from ..core.consent import ConsentError, ConsentRecord, require_consent
from ..core.device import Device, Mode
from ..core.jobs import Job, State
from ..core.logbus import LogBus


class Fault(str, Enum):
    NONE = "none"
    BOOTLOOP = "bootloop"              # never reaches home screen
    STUCK_LOGO = "stuck_logo"          # hangs on boot logo
    KERNEL_PANIC = "kernel_panic"      # ramoops / last_kmsg present
    CORRUPT_SYSTEM = "corrupt_system"  # system_server / framework down
    APP_CRASHES = "app_crashes"        # user/system apps repeatedly crashing
    STORAGE_FULL = "storage_full"      # /data almost full -> instability
    LAGGY = "laggy"                    # heavy slowdown


class FixAction(str, Enum):
    INSPECT = "inspect"                # read-only
    TRIM_CACHES = "trim_caches"        # pm trim-caches — frees cache, keeps data
    WIPE_CACHE = "wipe_cache"          # recovery cache partition — keeps data
    DIRTY_FLASH = "dirty_flash"        # reflash stock, keep userdata
    STOCK_FLASH = "stock_flash"        # clean stock flash
    FACTORY_RESET = "factory_reset"    # wipes userdata
    MANUAL = "manual"                  # technician action


# Which actions destroy user data (so they need the consent gate).
_DESTRUCTIVE = {FixAction.STOCK_FLASH, FixAction.FACTORY_RESET}


@dataclass
class FixStep:
    action: FixAction
    title: str
    detail: str = ""

    @property
    def destructive(self) -> bool:
        return self.action in _DESTRUCTIVE

    @property
    def auto(self) -> bool:
        """Can the runner perform this without a wipe/flash decision?"""
        return self.action in (FixAction.TRIM_CACHES, FixAction.WIPE_CACHE)


@dataclass
class FaultReport:
    fault: Fault
    confidence: str                    # "low" | "medium" | "high"
    evidence: str
    steps: list[FixStep] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    @property
    def fix_plan(self) -> list[str]:
        return [f"{s.title}" for s in self.steps]


# --- detection (read-only) ---
_CRASH_RE = re.compile(r"FATAL EXCEPTION|ANR in|signal 11|signal 6|"
                       r"system_server.*FATAL", re.IGNORECASE)
_STORAGE_FULL_PCT = 97


def _df_used_pct(adb: Adb, serial: str) -> int | None:
    out = adb.shell(serial, "df", "-k", "/data").stdout
    for line in out.splitlines()[1:]:
        m = re.match(r"\S+\s+(\d+)\s+(\d+)\s+\d+", line.strip())
        if m and int(m.group(1)) > 0:
            return round(int(m.group(2)) / int(m.group(1)) * 100)
    return None


def _steps(*steps: FixStep) -> list[FixStep]:
    return list(steps)


def detect(device: Device, adb: Adb) -> FaultReport:
    # Stuck in fastboot/recovery -> can't boot normally.
    if device.mode in (Mode.FASTBOOT, Mode.RECOVERY):
        return FaultReport(
            Fault.BOOTLOOP, "medium",
            f"Qalabku wuxuu ku jiraa {device.mode.value} — boot ma dhammaysto.",
            _steps(
                FixStep(FixAction.WIPE_CACHE, "Wipe cache partition (Recovery)",
                        "Xog ma luma; marar badan bootloop-ka ayuu xalliyaa."),
                FixStep(FixAction.STOCK_FLASH, "Shub firmware rasmi ah (stock)",
                        "Haddii cache-ku aanu xallin."),
                FixStep(FixAction.FACTORY_RESET, "Factory reset",
                        "Ugu dambeyn — consent + backup kadib.")))

    if device.mode != Mode.NORMAL:
        return FaultReport(Fault.NONE, "low", "Lama baari karo mode-kan.")

    metrics: dict = {}
    logcat = adb.logcat_dump(device.serial, lines=3000)

    # Kernel panic evidence survives a reboot in pstore/ramoops.
    pstore = adb.shell(device.serial, "ls", "/sys/fs/pstore").stdout
    kernel_panic = "ramoops" in pstore or "dmesg" in pstore
    metrics["kernel_crash_log"] = kernel_panic

    tombs = adb.shell(device.serial, "ls", "/data/tombstones").stdout
    tomb_count = len([x for x in tombs.split() if x.startswith("tombstone")])
    metrics["tombstones"] = tomb_count

    crash_hits = len(_CRASH_RE.findall(logcat))
    metrics["crash_markers"] = crash_hits
    sys_server = bool(re.search(r"system_server.*FATAL|Watchdog.*monitor", logcat))
    metrics["system_server_fatal"] = sys_server

    used = _df_used_pct(adb, device.serial)
    metrics["data_used_pct"] = used

    if kernel_panic:
        return FaultReport(
            Fault.KERNEL_PANIC, "high",
            "Kernel crash log (ramoops) wuu jiraa — reboot-yada qaarkood waa "
            "kernel panic.",
            _steps(
                FixStep(FixAction.INSPECT, "Akhri /sys/fs/pstore",
                        "Si loo arko sababta saxda ah (driver/hardware)."),
                FixStep(FixAction.DIRTY_FLASH, "Dirty flash firmware rasmi ah",
                        "Xog la haynayo — haddii brand-ku ogolaado."),
                FixStep(FixAction.STOCK_FLASH, "Stock flash nadiif ah",
                        "Haddii panic-ku sii socdo."),
                FixStep(FixAction.MANUAL, "Baar hardware",
                        "Haddii flash kadib sii jirto — RAM/eMMC/power.")),
            metrics)

    if sys_server:
        return FaultReport(
            Fault.CORRUPT_SYSTEM, "high",
            "system_server/framework ayaa dhacaya (FATAL) — nidaamka ayaa xumaaday.",
            _steps(
                FixStep(FixAction.WIPE_CACHE, "Wipe cache (Recovery)", "Xog ma luma."),
                FixStep(FixAction.DIRTY_FLASH, "Dirty flash firmware rasmi ah",
                        "Xog la haynayo — haddii brand-ku ogolaado."),
                FixStep(FixAction.FACTORY_RESET, "Factory reset",
                        "Consent + backup kadib.")),
            metrics)

    if used is not None and used >= _STORAGE_FULL_PCT:
        return FaultReport(
            Fault.STORAGE_FULL, "high",
            f"Kaydka /data wuu buuxayaa ({used}%) — gaabis iyo app crash ayuu keenaa.",
            _steps(
                FixStep(FixAction.TRIM_CACHES, "Nadiifi cache-ka dhammaan app-yada",
                        "pm trim-caches — xog ma luma."),
                FixStep(FixAction.MANUAL, "La tali macmiilka",
                        "Tirtir sawir/video/app; ka hor, samee backup.")),
            metrics)

    if crash_hits >= 20 or tomb_count >= 5:
        return FaultReport(
            Fault.APP_CRASHES, "medium",
            f"{crash_hits} crash marker iyo {tomb_count} tombstone ayaa la helay.",
            _steps(
                FixStep(FixAction.INSPECT, "Ogaaw app-ka dhibka keenaya (logcat)"),
                FixStep(FixAction.TRIM_CACHES, "Nadiifi cache-ka", "Xog ma luma."),
                FixStep(FixAction.MANUAL, "Cusboonaysii app/OS"),
                FixStep(FixAction.DIRTY_FLASH, "Dirty flash haddii system-wide")),
            metrics)

    return FaultReport(Fault.NONE, "low",
                       "Ma jiraan calaamado software fault oo waaweyn.",
                       metrics=metrics)


# --- repair execution (consent-gated) ---
@dataclass
class RepairOutcome:
    job: Job
    done_steps: list[str] = field(default_factory=list)
    stopped_at: str = ""           # title of the step that needs a human decision
    needs: str = ""                # what is required to continue
    message: str = ""


class RepairRunner:
    """Runs a FaultReport's plan: auto steps now, destructive steps only behind
    consent. Flashing is a handoff (firmware must be chosen), never automatic."""

    def __init__(self, cfg: Config = CONFIG, log: LogBus | None = None) -> None:
        self.cfg = cfg
        self.log = log

    def _log(self, level: str, msg: str, job_id: str | None) -> None:
        if self.log:
            self.log.emit(level, msg, job_id)

    def run(self, report: FaultReport, device: Device, adb: Adb,
            consent: ConsentRecord | None = None, ticket_id: str | None = None,
            job: Job | None = None) -> RepairOutcome:
        job = job or Job("repair", device.serial, ticket_id,
                         data={"fault": report.fault.value})
        out = RepairOutcome(job)
        if not report.steps or report.fault == Fault.NONE:
            out.message = "Wax software fault ah lama hayo — tallaabo lama fulin."
            return out

        job.transition(State.PREFLIGHT, report.fault.value)
        job.transition(State.EXECUTING, f"{len(report.steps)} tallaabo")

        for step in report.steps:
            if step.action == FixAction.INSPECT:
                out.done_steps.append(f"{step.title} (akhris)")
                continue
            if step.auto:
                ok = self._run_auto(step, device, adb, job.id)
                out.done_steps.append(f"{step.title}: {'OK' if ok else 'fashilmay'}")
                if not ok:
                    job.fail(f"{step.title} fashilmay")
                    out.message = f"{step.title} wuu fashilmay — eeg log-ga."
                    return out
                continue
            if step.destructive:
                try:
                    require_consent(consent)
                except ConsentError as exc:
                    # Stop cleanly: a human must gather consent + backup.
                    job.transition(State.VERIFYING, "waiting for consent")
                    out.stopped_at = step.title
                    out.needs = str(exc)
                    out.message = (f"Waxaa la gaaray tallaabo xog-tirtir ah "
                                   f"('{step.title}'). Buuxi consent + backup ka "
                                   f"hor. {out.needs}")
                    self._log("WARN", out.message, job.id)
                    return out
                # Consent present but flashing/reset is a deliberate handoff.
                out.stopped_at = step.title
                out.needs = ("Factory reset: software.reset.factory_reset"
                             if step.action == FixAction.FACTORY_RESET
                             else "Dooro firmware kadib software.firmware.Flasher")
                out.message = (f"Consent waa diyaar. '{step.title}' gacanta ayaa "
                               f"loo fuliyaa: {out.needs}")
                self._log("JOB", out.message, job.id)
                return out
            # MANUAL / DIRTY_FLASH (brand-specific) -> technician
            out.stopped_at = step.title
            out.needs = step.detail or "tallaabo farsamayaqaan"
            out.message = f"Tallaabo gacanta ah: {step.title}. {step.detail}"
            return out

        job.transition(State.VERIFYING, "auto steps done")
        job.transition(State.DONE)
        out.message = "Tallaabooyinka ammaanka ah waa la fuliyay."
        return out

    def _run_auto(self, step: FixStep, device: Device, adb: Adb,
                  job_id: str | None) -> bool:
        self._log("JOB", f"fuli: {step.title}", job_id)
        if step.action == FixAction.TRIM_CACHES:
            # Frees cached files for every app; does NOT touch user data.
            return adb.shell(device.serial, "pm", "trim-caches", "9999999999",
                             timeout=120).ok
        if step.action == FixAction.WIPE_CACHE:
            if device.mode == Mode.RECOVERY:
                return adb.shell(device.serial, "recovery", "--wipe_cache",
                                 timeout=120).ok
            self._log("WARN", "Wipe cache wuxuu u baahan yahay Recovery mode.", job_id)
            return False
        return False
