"""Build a customer-facing report from diagnostic results.

Text output works everywhere; HTML is a clean printable page. (A PDF step
with reportlab/weasyprint can wrap the HTML if installed — left optional.)
"""
from __future__ import annotations

import datetime as _dt
import html
from pathlib import Path

from ..core.device import Device
from ..diagnostics.result import DiagResult, Status

_BADGE_COLOR = {Status.PASS: "#1a7f37", Status.WARN: "#9a6700",
                Status.FAIL: "#b91c1c", Status.SKIP: "#6b7280"}


def build_text(device: Device, results: list[DiagResult],
               ticket_id: str = "", technician: str = "") -> str:
    lines = [
        "MOFIXTOOL — WARBIXIN BAARITAAN",
        "=" * 40,
        f"Qalab    : {device.label}  ({device.model})",
        f"Serial   : {device.serial}",
        f"Tikidh   : {ticket_id or '-'}   Farsamayaqaan: {technician or '-'}",
        f"Taariikh : {_dt.datetime.now():%Y-%m-%d %H:%M}",
        "-" * 40,
    ]
    for r in results:
        lines.append(f"[{r.badge:<7}] {r.title}: {r.summary}")
        if r.likely_cause:
            lines.append(f"          Sabab: {r.likely_cause}")
        if r.recommendation:
            lines.append(f"          Talo : {r.recommendation}")
    lines.append("-" * 40)
    return "\n".join(lines)


def build_html(device: Device, results: list[DiagResult],
               ticket_id: str = "", technician: str = "") -> str:
    rows = []
    for r in results:
        color = _BADGE_COLOR[r.status]
        cause = (f'<div class="cause">Sabab: {html.escape(r.likely_cause)}</div>'
                 if r.likely_cause else "")
        rec = (f'<div class="rec">Talo: {html.escape(r.recommendation)}</div>'
               if r.recommendation else "")
        rows.append(f"""
        <tr>
          <td><span class="badge" style="background:{color}">{r.badge}</span></td>
          <td><strong>{html.escape(r.title)}</strong><br>
              <span class="sum">{html.escape(r.summary)}</span>
              {cause}{rec}</td>
        </tr>""")

    return f"""<!doctype html><html lang="so"><head><meta charset="utf-8">
<title>Warbixin — {html.escape(device.label)}</title>
<style>
  body{{font-family:system-ui,Arial,sans-serif;color:#141413;margin:32px;max-width:760px}}
  h1{{font-size:20px;margin:0 0 4px}}
  .meta{{color:#555;font-size:13px;margin-bottom:16px}}
  table{{width:100%;border-collapse:collapse}}
  td{{padding:10px;border-top:1px solid #e5e7eb;vertical-align:top}}
  .badge{{color:#fff;font-size:11px;font-weight:700;padding:3px 8px;border-radius:99px}}
  .sum{{color:#333}} .cause{{color:#9a6700;font-size:13px;margin-top:4px}}
  .rec{{color:#1f2937;font-size:13px;margin-top:2px}}
  footer{{margin-top:20px;color:#6b7280;font-size:12px}}
</style></head><body>
<h1>Mofixtool — Warbixin Baaritaan</h1>
<div class="meta">
  {html.escape(device.label)} · {html.escape(device.model)} · {html.escape(device.serial)}<br>
  Tikidh {html.escape(ticket_id or '-')} · Farsamayaqaan {html.escape(technician or '-')}
  · {_dt.datetime.now():%Y-%m-%d %H:%M}
</div>
<table><tbody>{''.join(rows)}</tbody></table>
<footer>Warbixintani waxay ka dhalatay baaritaan automatic ah. Mofixtool kama
gudbo amniga account-ka (FRP); wuxuu u hagaa recovery-ga rasmiga ah.</footer>
</body></html>"""


def write_report(path: Path, device: Device, results: list[DiagResult],
                 ticket_id: str = "", technician: str = "") -> Path:
    path.write_text(build_html(device, results, ticket_id, technician), "utf-8")
    return path
