"""Thin, well-typed wrapper around the official `adb` binary.

Only the operations Mofixtool needs are exposed. Every method returns parsed
Python values, never raw text, so the rest of the app never parses adb output.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..config import Config, CONFIG
from .shell import run, CmdResult


@dataclass
class AdbDeviceRef:
    serial: str
    state: str   # "device" | "unauthorized" | "recovery" | "sideload" | "offline"


class Adb:
    def __init__(self, cfg: Config = CONFIG) -> None:
        self.cfg = cfg

    def _run(self, *args: str, serial: str | None = None,
             timeout: int | None = None) -> CmdResult:
        cmd = [self.cfg.adb_bin]
        if serial:
            cmd += ["-s", serial]
        cmd += list(args)
        return run(cmd, timeout=timeout or self.cfg.short_timeout)

    # --- server / discovery ---
    def start_server(self) -> bool:
        return self._run("start-server").ok

    def devices(self) -> list[AdbDeviceRef]:
        res = self._run("devices")
        out: list[AdbDeviceRef] = []
        if not res.ok:
            return out
        for line in res.stdout.splitlines()[1:]:
            line = line.strip()
            if not line or "\t" not in line:
                continue
            serial, state = line.split("\t", 1)
            out.append(AdbDeviceRef(serial.strip(), state.strip()))
        return out

    # --- properties ---
    def getprop(self, serial: str) -> dict[str, str]:
        """Return the full android property map as a dict."""
        res = self._run("shell", "getprop", serial=serial)
        props: dict[str, str] = {}
        if not res.ok:
            return props
        for line in res.stdout.splitlines():
            # format: [key]: [value]
            if "]: [" in line and line.startswith("["):
                key, val = line[1:].split("]: [", 1)
                props[key] = val.rstrip("]")
        return props

    def prop(self, serial: str, key: str) -> Optional[str]:
        res = self._run("shell", "getprop", key, serial=serial)
        return res.stdout.strip() or None if res.ok else None

    # --- generic shell (parsed by callers) ---
    def shell(self, serial: str, *args: str, timeout: int | None = None) -> CmdResult:
        return self._run("shell", *args, serial=serial, timeout=timeout)

    def dumpsys(self, serial: str, service: str, timeout: int | None = None) -> str:
        res = self._run("shell", "dumpsys", service, serial=serial, timeout=timeout)
        return res.stdout if res.ok else ""

    # --- state helpers ---
    def is_authorized(self, serial: str) -> bool:
        return any(d.serial == serial and d.state == "device"
                   for d in self.devices())

    def reboot(self, serial: str, mode: str | None = None) -> bool:
        """mode: None (normal) | 'recovery' | 'bootloader' | 'download' | 'sideload'"""
        args = ["reboot"] + ([mode] if mode else [])
        return self._run(*args, serial=serial, timeout=60).ok

    # --- file transfer (used by backup) ---
    def pull(self, serial: str, remote: str, local: str,
             timeout: int | None = None) -> CmdResult:
        return self._run("pull", remote, local, serial=serial,
                         timeout=timeout or self.cfg.long_timeout)

    def push(self, serial: str, local: str, remote: str,
             timeout: int | None = None) -> CmdResult:
        return self._run("push", local, remote, serial=serial,
                         timeout=timeout or self.cfg.long_timeout)

    def install(self, serial: str, apk: str, replace: bool = True,
                grant: bool = False) -> CmdResult:
        """`adb install` (-r keep data / replace, -g grant runtime permissions)."""
        args = ["install"] + (["-r"] if replace else []) + (["-g"] if grant else [])
        return self._run(*args, apk, serial=serial, timeout=self.cfg.long_timeout)

    def logcat_dump(self, serial: str, lines: int = 2000) -> str:
        res = self._run("logcat", "-d", "-t", str(lines), serial=serial,
                        timeout=self.cfg.short_timeout)
        return res.stdout if res.ok else ""
