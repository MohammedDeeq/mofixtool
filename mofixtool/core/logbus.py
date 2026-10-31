"""A tiny structured log bus.

Every line carries a job id so a fault can be traced end to end. Lines go
both to a per-day file and to any subscribed callback (e.g. the live log
panel in the UI).
"""
from __future__ import annotations

import datetime as _dt
import json
import threading
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Callable, Optional

Level = str  # "USB" | "ADB" | "iOS" | "INFO" | "JOB" | "WARN" | "ERROR"


@dataclass
class LogLine:
    ts: str
    level: Level
    message: str
    job_id: Optional[str] = None

    def pretty(self) -> str:
        jid = f" [{self.job_id}]" if self.job_id else ""
        return f"{self.ts} {self.level:<5}{jid} {self.message}"


class LogBus:
    def __init__(self, logs_dir: Path) -> None:
        self._dir = logs_dir
        self._lock = threading.Lock()
        self._subscribers: list[Callable[[LogLine], None]] = []

    def subscribe(self, fn: Callable[[LogLine], None]) -> None:
        self._subscribers.append(fn)

    def emit(self, level: Level, message: str, job_id: str | None = None) -> LogLine:
        line = LogLine(
            ts=_dt.datetime.now().strftime("%H:%M:%S"),
            level=level, message=message, job_id=job_id,
        )
        with self._lock:
            day = _dt.date.today().isoformat()
            with (self._dir / f"{day}.log").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(asdict(line), ensure_ascii=False) + "\n")
            for fn in list(self._subscribers):
                try:
                    fn(line)
                except Exception:  # a bad subscriber must never break logging
                    pass
        return line

    # convenience helpers
    def info(self, msg: str, job_id: str | None = None) -> LogLine:
        return self.emit("INFO", msg, job_id)

    def warn(self, msg: str, job_id: str | None = None) -> LogLine:
        return self.emit("WARN", msg, job_id)

    def error(self, msg: str, job_id: str | None = None) -> LogLine:
        return self.emit("ERROR", msg, job_id)
