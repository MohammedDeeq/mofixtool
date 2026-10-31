"""Central configuration and paths."""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path


def _data_home() -> Path:
    # Keep shop data next to the app by default; override with MOFIX_HOME.
    env = os.environ.get("MOFIX_HOME")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".mofixtool"


def _sdk_tool(env: str, name: str) -> str:
    """MOFIX_<TOOL> env, else PATH, else the Android SDK's platform-tools
    (ANDROID_HOME / ANDROID_SDK_ROOT / the Android Studio default)."""
    if os.environ.get(env):
        return os.environ[env]
    if shutil.which(name):
        return name
    roots = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"),
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk"),
             os.path.expanduser("~/Android/Sdk"), os.path.expanduser("~/Library/Android/sdk")]
    exe = name + (".exe" if os.name == "nt" else "")
    for root in filter(None, roots):
        candidate = Path(root) / "platform-tools" / exe
        if candidate.is_file():
            return str(candidate)
    return name


@dataclass
class Config:
    home: Path = field(default_factory=_data_home)

    # External tool binaries: env override, PATH, or the Android SDK.
    adb_bin: str = field(default_factory=lambda: _sdk_tool("MOFIX_ADB", "adb"))
    fastboot_bin: str = field(default_factory=lambda: _sdk_tool("MOFIX_FASTBOOT", "fastboot"))
    heimdall_bin: str = os.environ.get("MOFIX_HEIMDALL", "heimdall")

    # Safety thresholds for pre-flight checks.
    min_battery_percent: int = 50          # refuse risky ops below this
    usb_stable_seconds: int = 10           # no disconnect in this window

    # Timeouts (seconds) for shelled commands.
    short_timeout: int = 30
    long_timeout: int = 1800               # flashing can take a while

    # Backups older than this are deleted (and their ticket key shredded).
    backup_retention_days: int = int(os.environ.get("MOFIX_BACKUP_DAYS", "30"))

    def __post_init__(self) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        for sub in ("db", "backups", "keys", "firmware", "logs", "reports"):
            (self.home / sub).mkdir(exist_ok=True)

    # --- derived paths ---
    @property
    def db_path(self) -> Path:
        return self.home / "db" / "mofixtool.sqlite3"

    @property
    def backups_dir(self) -> Path:
        return self.home / "backups"

    @property
    def keys_dir(self) -> Path:
        # Kept apart from backups_dir so a copied backups folder is unreadable.
        return self.home / "keys"

    @property
    def firmware_dir(self) -> Path:
        return self.home / "firmware"

    @property
    def logs_dir(self) -> Path:
        return self.home / "logs"

    @property
    def reports_dir(self) -> Path:
        return self.home / "reports"

    def tool_available(self, which: str) -> bool:
        binary = {"adb": self.adb_bin, "fastboot": self.fastboot_bin,
                  "heimdall": self.heimdall_bin}[which]
        return shutil.which(binary) is not None or Path(binary).exists()


# A module-level default; callers may build their own Config.
CONFIG = Config()
