"""Mofixtool — desktop repair & diagnostics system for a phone shop.

A 100%-Python application that detects, diagnoses and repairs phones over
USB by orchestrating the official device tools (adb, fastboot, heimdall).

Design principles:
  * Safety first: no destructive action runs without pre-flight checks,
    an ownership/consent gate, and a backup step (or a signed waiver).
  * Official software only: stock firmware, factory reset, diagnostics.
    The system NEVER bypasses Google/Samsung account protection (FRP);
    it detects the lock state and guides the owner through official
    recovery instead.
  * Everything is logged with a job id so any fault can be traced.
"""

__version__ = "0.1.0"
__all__ = ["__version__"]
