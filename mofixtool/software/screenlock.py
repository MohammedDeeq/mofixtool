"""Forgotten screen-lock recovery — the legitimate, ownership-first workflow.

The customer owns the device but forgot the screen PIN / pattern / password.
This module builds an ORDERED recovery plan for the technician: data-preserving
official paths first, and a data-wiping factory reset only as the last resort,
behind the ownership + consent gate.

What this module DOES:
  * Read, best-effort, what matters for the plan: which recovery accounts are
    registered (so the owner can use the vendor's remote unlock), whether a
    screen lock is actually set, and the Android version.
  * Produce a step-by-step plan referencing ONLY official vendor tools
    (Samsung SmartThings Find remote unlock, Google account sign-in / Find Hub),
    then a consented factory reset if nothing else works.
  * Emit a ticket-ready summary for the shop's records.

What this module does NOT do — on purpose:
  * It never removes, guesses, brute-forces or bypasses a screen lock, and it
    never touches Factory Reset Protection (the Google/Samsung account check).
    The only way past a forgotten lock is the owner's own vendor account, or a
    factory reset that erases the data. This module guides; it does not defeat.

Detection is read-only. Nothing here changes the device; the reset itself is
performed by software.reset.factory_reset, which keeps its own consent gate.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from ..core.adb import Adb
from ..core.device import Device, Mode
from .reset import FrpCheck, FrpState, check_frp


class Vendor(str, Enum):
    SAMSUNG = "samsung"
    GOOGLE = "google"          # generic / Pixel / other brands
    OTHER = "other"


@dataclass
class LockInfo:
    has_screen_lock: bool | None   # None = could not read
    samsung_account: bool
    google_account: bool
    vendor: Vendor
    android: str
    detail: str


@dataclass
class RecoveryStep:
    order: int
    title: str
    preserves_data: bool           # True = data kept, False = data erased
    requires: str                  # what the owner must have/do
    instructions: str

    @property
    def badge(self) -> str:
        return "XOG-ILAALIN" if self.preserves_data else "XOG-TIRTIR"


@dataclass
class RecoveryPlan:
    device_label: str
    serial: str
    lock: LockInfo
    steps: list[RecoveryStep] = field(default_factory=list)

    @property
    def data_preserving_options(self) -> int:
        return sum(1 for s in self.steps if s.preserves_data)


def detect_vendor(device: Device) -> Vendor:
    brand = (device.brand or device.model or "").lower()
    if "samsung" in brand or (device.model or "").upper().startswith("SM-"):
        return Vendor.SAMSUNG
    return Vendor.GOOGLE


def read_lock(device: Device, adb: Adb) -> LockInfo:
    """Best-effort, read-only snapshot for the recovery plan."""
    vendor = detect_vendor(device)
    if device.mode != Mode.NORMAL:
        # Can't read accounts from a locked/non-booted device; that is itself
        # the common case, so the plan still works from brand + FRP guidance.
        return LockInfo(None, vendor == Vendor.SAMSUNG, vendor == Vendor.GOOGLE,
                        vendor, device.android,
                        f"Qalabku kuma jiro NORMAL mode ({device.mode.value}) — "
                        "xogta account-ka si buuxda looma akhrin karo; qorshaha "
                        "wuxuu ku salaysan yahay brand-ka.")

    accounts = adb.shell(device.serial, "dumpsys", "account").stdout
    google = "com.google" in accounts
    samsung = ("com.osp.app.signin" in accounts or "com.samsung.account" in accounts)

    # Is a secure screen lock actually set? (password_type > 0). Best-effort:
    # many builds restrict this, so None is a valid "unknown".
    has_lock: bool | None = None
    pw = adb.shell(device.serial, "settings", "get", "secure",
                   "lockscreen.password_type")
    val = pw.stdout.strip()
    if pw.ok and val.lstrip("-").isdigit():
        has_lock = int(val) > 0

    bits = []
    if samsung:
        bits.append("Samsung account")
    if google:
        bits.append("Google account")
    detail = ("Accounts la helay: " + ", ".join(bits)) if bits else \
             "Account rasmi ah lagama helin xogta la akhriyay."
    return LockInfo(has_lock, samsung, google, vendor, device.android, detail)


def build_plan(device: Device, adb: Adb) -> tuple[RecoveryPlan, FrpCheck]:
    lock = read_lock(device, adb)
    frp = check_frp(device, adb)
    steps: list[RecoveryStep] = []
    n = 0

    # 1. Vendor remote unlock (data preserved) — the best first move.
    if lock.vendor == Vendor.SAMSUNG or lock.samsung_account:
        n += 1
        steps.append(RecoveryStep(
            n, "Samsung SmartThings Find — qufulka fog ka fur", True,
            "Samsung account-ka macmiilka + internet teleefanka",
            "Kombiyuutar ka fur https://smartthingsfind.samsung.com → macmiilku "
            "ha galo Samsung account-kiisii hore → dooro teleefanka → 'Unlock'. "
            "Qufulka shaashadda ayaa ka baxaya, XOGTUNA WAY SII JIRTAA. Tani "
            "waxay shaqeysaa haddii Samsung account iyo 'Remote unlock' horey loo "
            "daray teleefanka."))

    # 2. Google account route (device-dependent; Find Hub reset wipes, but a
    #    Google-account screen unlock may be offered on some setups).
    if lock.vendor != Vendor.SAMSUNG or lock.google_account:
        n += 1
        steps.append(RecoveryStep(
            n, "Google account — soo celi password-ka", True,
            "Google account-ka macmiilka (email + recovery)",
            "Haddii teleefanku bixiyo 'Forgot pattern/PIN', macmiilku ha galo "
            "Google account-kiisa si uu u beddelo qufulka. Password-ka la iloobay "
            "laga soo celiyo https://accounts.google.com/signin/recovery. "
            "XOG-ILAALIN."))

    # 3. Data-wipe reset — only when the above can't work, behind consent+backup.
    n += 1
    frp_note = ""
    if frp.state == FrpState.LOCKED:
        frp_note = (" OGSOONOW: reset kadib teleefanku wuxuu codsan doonaa "
                    "account-kii hore (FRP) — macmiilku waa inuu geli karo. "
                    "Mofixtool kama gudbo account-ka.")
    steps.append(RecoveryStep(
        n, "Factory reset — ugu dambeyn, consent + backup kadib", False,
        "Caddaynta milkiyadda + saxeexa macmiilka + backup",
        "Haddii habab kor ku xusan aanay suurtagal ahayn: marka hore samee "
        "backup (software.backup), buuxi consent gate-ka (software.reset), kadib "
        "factory reset. XOGTA WAY TIRTIRANTAA." + frp_note))

    return RecoveryPlan(device.label, device.serial, lock, steps), frp


def plan_text(plan: RecoveryPlan, frp: FrpCheck) -> str:
    lines = [
        "QUFULKA SHAASHADDA EE LA ILOOBAY — QORSHE SOO CELIN",
        "=" * 52,
        f"Qalab : {plan.device_label} ({plan.serial})",
        f"Android: {plan.lock.android or '-'}   Brand: {plan.lock.vendor.value}",
        f"Xaalad: {plan.lock.detail}",
        f"FRP   : {frp.state.value} — {frp.detail}",
        "-" * 52,
        f"Habab xog-ilaalin ah: {plan.data_preserving_options} "
        "(isku day kuwan HORE inta aanad gaarin reset).",
        "",
    ]
    for s in plan.steps:
        lines.append(f"[{s.badge}] {s.order}. {s.title}")
        lines.append(f"           U baahan: {s.requires}")
        lines.append(f"           {s.instructions}")
        lines.append("")
    lines.append("-" * 52)
    lines.append("Xasuusin: Mofixtool kama gudbo qufulka ama account-ka. Habka "
                 "kaliya ee sharciga ah waa account-ka milkiilaha ama reset "
                 "consent leh.")
    return "\n".join(lines)
