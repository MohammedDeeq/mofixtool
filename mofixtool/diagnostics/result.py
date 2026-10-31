"""The structured result every diagnostic returns."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Status(str, Enum):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"
    SKIP = "skip"     # couldn't run (wrong mode, missing permission)


@dataclass
class DiagResult:
    check: str                      # machine id, e.g. "battery"
    title: str                      # human title (Somali)
    status: Status
    summary: str                    # one-line verdict
    likely_cause: str = ""          # "why it is bad", filled on WARN/FAIL
    recommendation: str = ""        # what the technician should do
    metrics: dict[str, Any] = field(default_factory=dict)  # raw numbers

    @property
    def badge(self) -> str:
        return {Status.PASS: "OK", Status.WARN: "DIGNIIN",
                Status.FAIL: "CILLAD", Status.SKIP: "LA BOODAY"}[self.status]
