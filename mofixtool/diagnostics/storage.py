"""Storage & memory diagnostic — capacity, free space, and I/O health hints."""
from __future__ import annotations

import re

from ..core.adb import Adb
from ..core.device import Device
from .result import DiagResult, Status


def parse_df(text: str) -> tuple[int | None, int | None]:
    """(total_kb, used_kb) from `df -k /data`. The mount column differs by OEM
    (/data, /data/user/0 on Samsung ...), so take the first numeric data row."""
    for line in text.splitlines()[1:]:
        m = re.match(r"\S+\s+(\d+)\s+(\d+)\s+\d+", line.strip())
        if m:
            return int(m.group(1)), int(m.group(2))
    return None, None


def run(device: Device, adb: Adb) -> DiagResult:
    df = adb.shell(device.serial, "df", "-k", "/data").stdout
    total_kb, used_kb = parse_df(df)

    metrics: dict = {}
    status = Status.PASS
    causes: list[str] = []
    recs: list[str] = []

    if total_kb and used_kb is not None:
        total_gb = round(total_kb / 1_048_576, 1)
        used_gb = round(used_kb / 1_048_576, 1)
        pct = round(used_kb / total_kb * 100)
        metrics.update(total_gb=total_gb, used_gb=used_gb, used_pct=pct)
        if pct >= 95:
            status = Status.WARN
            causes.append(f"Kaydku wuu buuxayaa ({pct}%) — waxay keeni kartaa "
                          "qaboojin iyo app crash.")
            recs.append("Nadiifi cache/xog macmiilka ogolaadey.")
        summary = f"{used_gb} / {total_gb} GB ({pct}%)"
    else:
        status = Status.SKIP
        summary = "Ma helin xogta kaydka."

    return DiagResult("storage", "Kaydka", status, summary,
                      likely_cause=" ".join(causes),
                      recommendation=" ".join(recs), metrics=metrics)
