"""Hardware & software diagnostics modules.

Each diagnostic is a callable that takes a Device + Adb and returns a
DiagResult. The runner collects them into a report. Diagnostics never
change the device; they only read.
"""
from .result import DiagResult, Status
