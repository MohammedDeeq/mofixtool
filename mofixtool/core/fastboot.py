"""Wrapper around the official `fastboot` binary (bootloader mode)."""
from __future__ import annotations

from ..config import Config, CONFIG
from .shell import run, CmdResult


class Fastboot:
    def __init__(self, cfg: Config = CONFIG) -> None:
        self.cfg = cfg

    def _run(self, *args: str, serial: str | None = None,
             timeout: int | None = None) -> CmdResult:
        cmd = [self.cfg.fastboot_bin]
        if serial:
            cmd += ["-s", serial]
        cmd += list(args)
        return run(cmd, timeout=timeout or self.cfg.short_timeout)

    def devices(self) -> list[str]:
        res = self._run("devices")
        serials: list[str] = []
        if res.ok:
            for line in res.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 1 and parts[0]:
                    serials.append(parts[0])
        return serials

    def getvar(self, serial: str, name: str) -> str | None:
        # fastboot prints getvar results on stderr as "name: value"
        res = self._run("getvar", name, serial=serial)
        blob = (res.stderr or "") + "\n" + (res.stdout or "")
        for line in blob.splitlines():
            if line.strip().startswith(f"{name}:"):
                return line.split(":", 1)[1].strip()
        return None

    def is_unlocked(self, serial: str) -> bool | None:
        val = self.getvar(serial, "unlocked")
        if val is None:
            return None
        return val.lower() in ("yes", "true", "1")

    def flash(self, serial: str, partition: str, image_path: str,
              timeout: int | None = None) -> CmdResult:
        return self._run("flash", partition, image_path, serial=serial,
                         timeout=timeout or self.cfg.long_timeout)

    def erase_userdata(self, serial: str) -> CmdResult:
        """`fastboot -w` wipes userdata+cache. Gated by the consent layer."""
        return self._run("-w", serial=serial, timeout=self.cfg.long_timeout)

    def reboot(self, serial: str) -> CmdResult:
        return self._run("reboot", serial=serial, timeout=60)
