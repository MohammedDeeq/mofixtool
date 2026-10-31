"""Forgotten-screen-lock recovery plan tests. No phone needed."""
from __future__ import annotations

import unittest

from mofixtool.core.adb import Adb
from mofixtool.core.device import Device, Mode
from mofixtool.core.shell import CmdResult
from mofixtool.software import screenlock
from mofixtool.software.screenlock import Vendor

# dumpsys account output fragments
ACC_BOTH = "Accounts: 2\n  Account {name=x, type=com.google}\n  Account {type=com.osp.app.signin}"
ACC_GOOGLE = "Accounts: 1\n  Account {name=x, type=com.google}"
ACC_NONE = "Accounts: 0"


class FakeAdb(Adb):
    def __init__(self, accounts: str = ACC_BOTH, pw_type: str = "131072") -> None:
        self.accounts = accounts
        self.pw_type = pw_type

    def _run(self, *a, serial=None, timeout=None):
        return CmdResult(list(a), 1, "", "")

    def shell(self, serial, *args, timeout=None):
        if args[:2] == ("dumpsys", "account"):
            return CmdResult(list(args), 0, self.accounts, "")
        if args[:4] == ("settings", "get", "secure", "lockscreen.password_type"):
            return CmdResult(list(args), 0, self.pw_type, "")
        return CmdResult(list(args), 1, "", "")


SAMSUNG = Device("R1", Mode.NORMAL, "samsung", "SM-A145F", android="15")
PIXEL = Device("R2", Mode.NORMAL, "Google", "Pixel 7", android="14")
LOCKED = Device("R3", Mode.RECOVERY, "samsung", "SM-A145F")


class VendorTests(unittest.TestCase):
    def test_detect(self) -> None:
        self.assertEqual(screenlock.detect_vendor(SAMSUNG), Vendor.SAMSUNG)
        self.assertEqual(screenlock.detect_vendor(PIXEL), Vendor.GOOGLE)
        self.assertEqual(screenlock.detect_vendor(Device("x", model="SM-G991B")),
                         Vendor.SAMSUNG)


class ReadLockTests(unittest.TestCase):
    def test_reads_accounts_and_lock(self) -> None:
        lock = screenlock.read_lock(SAMSUNG, FakeAdb())
        self.assertTrue(lock.samsung_account and lock.google_account)
        self.assertTrue(lock.has_screen_lock)         # password_type > 0

    def test_no_lock_set(self) -> None:
        lock = screenlock.read_lock(SAMSUNG, FakeAdb(pw_type="0"))
        self.assertFalse(lock.has_screen_lock)

    def test_unreadable_lock_is_none(self) -> None:
        lock = screenlock.read_lock(SAMSUNG, FakeAdb(pw_type="null"))
        self.assertIsNone(lock.has_screen_lock)

    def test_non_normal_mode_falls_back_to_brand(self) -> None:
        lock = screenlock.read_lock(LOCKED, FakeAdb())
        self.assertIsNone(lock.has_screen_lock)
        self.assertEqual(lock.vendor, Vendor.SAMSUNG)
        self.assertTrue(lock.samsung_account)         # inferred from brand


class PlanTests(unittest.TestCase):
    def test_samsung_plan_orders_data_preserving_first(self) -> None:
        plan, frp = screenlock.build_plan(SAMSUNG, FakeAdb())
        self.assertEqual(plan.data_preserving_options, 2)
        self.assertTrue(plan.steps[0].preserves_data)
        self.assertIn("SmartThings", plan.steps[0].title)
        # the wipe step is always last and marked data-erasing
        self.assertFalse(plan.steps[-1].preserves_data)
        self.assertIn("reset", plan.steps[-1].title.lower())
        # orders are 1..n with no gaps
        self.assertEqual([s.order for s in plan.steps], list(range(1, len(plan.steps) + 1)))

    def test_pixel_plan_has_google_not_samsung(self) -> None:
        plan, _ = screenlock.build_plan(PIXEL, FakeAdb(accounts=ACC_GOOGLE))
        titles = " ".join(s.title for s in plan.steps)
        self.assertNotIn("SmartThings", titles)
        self.assertIn("Google", titles)

    def test_frp_note_present_when_account_locked(self) -> None:
        plan, frp = screenlock.build_plan(SAMSUNG, FakeAdb())
        self.assertEqual(frp.state.value, "locked")
        self.assertIn("FRP", plan.steps[-1].instructions)

    def test_reset_is_only_data_wiping_step(self) -> None:
        plan, _ = screenlock.build_plan(SAMSUNG, FakeAdb())
        wiping = [s for s in plan.steps if not s.preserves_data]
        self.assertEqual(len(wiping), 1)

    def test_plan_text_renders(self) -> None:
        plan, frp = screenlock.build_plan(SAMSUNG, FakeAdb())
        text = screenlock.plan_text(plan, frp)
        self.assertIn("QORSHE SOO CELIN", text)
        self.assertIn("kama gudbo", text)             # the hard boundary is stated
        self.assertIn("XOG-ILAALIN", text)
        self.assertIn("XOG-TIRTIR", text)


if __name__ == "__main__":
    unittest.main()
