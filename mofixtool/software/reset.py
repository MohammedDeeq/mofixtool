"""Factory reset with a hard consent gate, plus FRP-lock detection.

What this module DOES:
  * Detect whether the device has Factory Reset Protection (a Google/Samsung
    account registered) BEFORE a reset, so the technician and customer know
    the device will ask for that account after the wipe.
  * Perform a factory reset (which removes a forgotten screen PIN/pattern by
    wiping the device) ONLY after a complete ownership-consent record exists.

What this module does NOT do — on purpose:
  * It never bypasses, removes, or works around FRP / the Google or Samsung
    account check. If an account is registered, the honest and only supported
    path is official account recovery by the owner. The module returns that
    guidance; it does not defeat the lock.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..config import Config, CONFIG
from ..core.adb import Adb
from ..core.device import Device, Mode
from ..core.consent import ConsentRecord, require_consent, ConsentError
from ..core.logbus import LogBus


class FrpState(str, Enum):
    NONE = "none"           # no account registered -> clean after reset
    LOCKED = "locked"       # account registered -> will prompt after reset
    UNKNOWN = "unknown"


@dataclass
class FrpCheck:
    state: FrpState
    detail: str
    guidance: str


RECOVERY_GUIDANCE = (
    "Teleefankani wuxuu leeyahay account rasmi ah oo xiran (FRP). Habka "
    "sharciga ah ee kaliya waa in milkiiluhu account-kiisa dib u soo celiyo:\n"
    "1. Ka gal google.com/recovery (ama Samsung account recovery) adigoo "
    "isticmaalaya email/nambar uu hore ugu xiray.\n"
    "2. Marka account-ka la furo, teleefanku wuu aqbalayaa gelitaanka kadib "
    "reset-ka.\n"
    "3. Haddii recovery-gu fashilmo, milkiiluhu waa inuu la xiriiraa Google/"
    "Samsung support isagoo wata caddaynta iibka.\n"
    "Mofixtool kama gudbo account-ka — kaliya wuu ku hagaa recovery-ga."
)


def check_frp(device: Device, adb: Adb) -> FrpCheck:
    """Best-effort read of whether an account is registered. Read-only."""
    if device.mode != Mode.NORMAL:
        return FrpCheck(FrpState.UNKNOWN,
                        "Mode booted/authorized ayaa loo baahan yahay.",
                        "Kici teleefanka si caadi ah kadib dib u baar.")
    # Google accounts registered on the device (needs the device booted).
    accounts = adb.shell(device.serial, "dumpsys", "account").stdout
    has_google = "com.google" in accounts
    has_samsung = "com.osp.app.signin" in accounts or "com.samsung.account" in accounts

    if has_google or has_samsung:
        who = "Google" if has_google else "Samsung"
        return FrpCheck(
            FrpState.LOCKED,
            f"Account {who} ayaa ku xiran qalabka — reset kadib wuu codsan doonaa.",
            RECOVERY_GUIDANCE,
        )
    return FrpCheck(FrpState.NONE,
                    "Account rasmi ah lama helin — reset kadib wuu nadiif noqon.",
                    "Waad sii wadi kartaa reset-ka consent kadib.")


@dataclass
class ResetOutcome:
    performed: bool
    message: str
    frp: FrpCheck


def factory_reset(device: Device, adb: Adb, consent: ConsentRecord | None,
                  cfg: Config = CONFIG, log: LogBus | None = None,
                  job_id: str | None = None) -> ResetOutcome:
    """Wipe userdata after the consent gate passes.

    The FRP check is informational and NEVER blocks a legitimate, consented
    reset — but its guidance is surfaced so the customer knows they must be
    able to sign into the registered account afterwards.
    """
    frp = check_frp(device, adb)

    # Hard gate: ownership + data-wipe consent must be complete.
    try:
        require_consent(consent)
    except ConsentError as exc:
        if log:
            log.warn(f"Reset la diiday — consent dhiman: {exc}", job_id)
        return ResetOutcome(False, f"Reset lama samayn: {exc}", frp)

    if log and frp.state == FrpState.LOCKED:
        log.warn("FRP account xiran — macmiilka la sii hago recovery-ga "
                 "reset kadib (kama gudbo).", job_id)

    # Perform the wipe. In NORMAL mode use the framework master-clear broadcast;
    # otherwise use recovery / fastboot -w (handled by the caller's flow).
    if device.mode == Mode.NORMAL:
        res = adb.shell(device.serial, "am", "broadcast", "-a",
                        "android.intent.action.MASTER_CLEAR", timeout=60)
        performed = res.ok
    elif device.mode == Mode.RECOVERY:
        res = adb.shell(device.serial, "recovery", "--wipe_data", timeout=120)
        performed = res.ok
    else:
        return ResetOutcome(False,
                            "Reset wuxuu u baahan yahay NORMAL ama RECOVERY mode.",
                            frp)

    if log:
        log.emit("JOB", f"factory reset {'guuleystay' if performed else 'fashilmay'}",
                 job_id)

    msg = "Reset la sameeyay." if performed else "Reset fashilmay."
    if frp.state == FrpState.LOCKED:
        msg += (" OGSOONOW: account xiran — macmiilku waa inuu geliyo "
                "account-kiisii hore markuu dib u furmo.")
    return ResetOutcome(performed, msg, frp)
