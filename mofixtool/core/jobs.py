"""Job state machine. Every risky operation is a Job that moves through a
fixed set of states, with a hard gate between PREFLIGHT and EXECUTING.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional


class State(str, Enum):
    PENDING = "PENDING"
    PREFLIGHT = "PREFLIGHT"
    BACKUP = "BACKUP"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    DONE = "DONE"
    FAILED = "FAILED"
    ROLLED_BACK = "ROLLED_BACK"
    INTERRUPTED = "INTERRUPTED"


# allowed transitions
_NEXT: dict[State, set[State]] = {
    State.PENDING: {State.PREFLIGHT, State.FAILED},
    State.PREFLIGHT: {State.BACKUP, State.EXECUTING, State.FAILED},
    State.BACKUP: {State.EXECUTING, State.FAILED},
    State.EXECUTING: {State.VERIFYING, State.FAILED, State.INTERRUPTED},
    State.VERIFYING: {State.DONE, State.FAILED, State.ROLLED_BACK},
    State.FAILED: {State.ROLLED_BACK},
    State.INTERRUPTED: {State.FAILED, State.ROLLED_BACK, State.VERIFYING},
    State.DONE: set(),
    State.ROLLED_BACK: set(),
}


@dataclass
class Job:
    kind: str                       # "diagnose" | "flash" | "reset" | "backup" ...
    serial: str
    ticket_id: Optional[str] = None
    id: str = field(default_factory=lambda: "J-" + uuid.uuid4().hex[:8])
    state: State = State.PENDING
    created: float = field(default_factory=time.time)
    data: dict[str, Any] = field(default_factory=dict)
    history: list[tuple[float, State, str]] = field(default_factory=list)
    on_change: Optional[Callable[["Job"], None]] = None

    def transition(self, to: State, note: str = "") -> None:
        if to not in _NEXT.get(self.state, set()):
            raise ValueError(f"illegal transition {self.state} -> {to}")
        self.state = to
        self.history.append((time.time(), to, note))
        if self.on_change:
            self.on_change(self)

    def fail(self, note: str) -> None:
        if State.FAILED in _NEXT.get(self.state, set()):
            self.transition(State.FAILED, note)
