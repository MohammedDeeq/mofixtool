"""Safe subprocess helper shared by the adb / fastboot / heimdall wrappers."""
from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass

# On Windows a GUI (windowed) app spawns each adb/fastboot call in its own
# console, which flashes a black window on every scan. CREATE_NO_WINDOW keeps
# those child processes headless. No effect on other platforms / the CLI.
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


@dataclass
class CmdResult:
    args: list[str]
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    @property
    def text(self) -> str:
        return (self.stdout or "") + (("\n" + self.stderr) if self.stderr else "")


def run(args: list[str], timeout: int = 30, check: bool = False) -> CmdResult:
    """Run a command, never raising on non-zero unless check=True.

    args is always a list (never a shell string) so there is no shell
    injection surface even when values come from device output.
    """
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=_NO_WINDOW,
        )
        res = CmdResult(args, proc.returncode, proc.stdout.strip(),
                        proc.stderr.strip())
    except subprocess.TimeoutExpired as exc:
        res = CmdResult(args, -1, (exc.stdout or b"").decode(errors="replace")
                        if isinstance(exc.stdout, bytes) else (exc.stdout or ""),
                        "timeout", timed_out=True)
    except FileNotFoundError:
        res = CmdResult(args, 127, "", f"binary not found: {args[0]}")

    if check and not res.ok:
        raise RuntimeError(f"command failed ({res.returncode}): "
                           f"{' '.join(args)}\n{res.stderr}")
    return res
