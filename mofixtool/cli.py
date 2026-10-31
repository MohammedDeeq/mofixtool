"""Command-line interface for Mofixtool.

Runs without any GUI, so you can use it on any machine with Python 3.10+
and Android platform-tools installed. Commands:

  mofixtool doctor                 check environment (adb/fastboot present)
  mofixtool devices                list connected devices + mode
  mofixtool info <serial>          show device info
  mofixtool diagnose <serial>      run the full diagnostic suite + report
  mofixtool frp <serial>           check account-lock (FRP) state + guidance
  mofixtool screenlock <serial>    forgotten screen-lock recovery plan + ticket
  mofixtool repair <serial>        detect software fault + safe fix steps
  mofixtool firmware list          list the firmware library
  mofixtool helper status|install|test <serial> ...   on-device helper app

The GUI (the Mofixtool desktop UI) is a separate front-end that calls these
same modules; the CLI proves the engine end to end.
"""
from __future__ import annotations

import argparse
import sys

from .config import CONFIG
from .core.adb import Adb
from .core.device import Detector, Device, Mode
from .core.logbus import LogBus
from .diagnostics import guided, runner
from .diagnostics.helper import HelperClient, HelperError
from .software import reset as reset_mod
from .software.firmware import FirmwareLibrary
from .software import screenlock as screenlock_mod
from .software import faults as faults_mod
from .report import builder


def _detector() -> Detector:
    log = LogBus(CONFIG.logs_dir)
    log.subscribe(lambda ln: print(ln.pretty(), file=sys.stderr))
    return Detector(CONFIG, log)


def _find(serial: str) -> Device | None:
    for d in _detector().scan():
        if d.serial == serial:
            return d
    return None


def cmd_doctor(_: argparse.Namespace) -> int:
    print("Mofixtool environment check")
    for tool in ("adb", "fastboot", "heimdall"):
        ok = CONFIG.tool_available(tool)
        print(f"  {'OK ' if ok else 'MISSING'}  {tool}")
    print(f"  data home: {CONFIG.home}")
    return 0


def cmd_devices(_: argparse.Namespace) -> int:
    for d in _detector().scan():
        print(f"{d.serial:<24} {d.mode.value:<13} {d.label}")
    return 0


def cmd_info(ns: argparse.Namespace) -> int:
    d = _find(ns.serial)
    if not d:
        print("Qalab lama helin.", file=sys.stderr)
        return 1
    print(f"Serial     : {d.serial}")
    print(f"Mode       : {d.mode.value}")
    print(f"Brand/Model: {d.brand} {d.model}")
    print(f"Android    : {d.android}  build {d.build_id}")
    print(f"Bootloader : {d.bootloader_unlocked}")
    return 0


def cmd_diagnose(ns: argparse.Namespace) -> int:
    d = _find(ns.serial)
    if not d:
        print("Qalab lama helin.", file=sys.stderr)
        return 1
    adb = Adb(CONFIG)

    def progress(step: int, total: int, label: str, res) -> None:
        # stderr, so the report on stdout stays clean when redirected
        if res is None:
            print(f"[{step}/{total}] {label} …", end="", file=sys.stderr, flush=True)
        else:
            print(f" {res.badge}", file=sys.stderr, flush=True)

    results = runner.run_all(d, adb, guided=ns.guided, progress=progress)
    print(file=sys.stderr)
    print(builder.build_text(d, results, technician=ns.tech or ""))
    out = CONFIG.reports_dir / f"{d.serial}.html"
    builder.write_report(out, d, results, technician=ns.tech or "")
    print(f"\nWarbixin HTML: {out}")
    counts = runner.summarize(results)
    return 0 if counts["fail"] == 0 else 2


def cmd_frp(ns: argparse.Namespace) -> int:
    d = _find(ns.serial)
    if not d:
        print("Qalab lama helin.", file=sys.stderr)
        return 1
    check = reset_mod.check_frp(d, Adb(CONFIG))
    print(f"FRP state: {check.state.value}")
    print(check.detail)
    print()
    print(check.guidance)
    return 0


def cmd_firmware(ns: argparse.Namespace) -> int:
    from pathlib import Path
    lib = FirmwareLibrary(CONFIG)
    if ns.fw_cmd == "list":
        items = lib.load()
        if not items:
            print("Firmware library waa faaruq. Ku dar: firmware add <fayl> ...")
        for fw in items:
            print(f"{fw.model:<14} {fw.region:<6} {fw.version:<18} "
                  f"{fw.tool:<9} {fw.file}")
        print(f"\nLibrary: {CONFIG.firmware_dir}")
        return 0
    if ns.fw_cmd == "add":
        path = Path(ns.file)
        if not path.is_file():
            print(f"Fayl lama helin: {path}", file=sys.stderr)
            return 1
        print(f"Lagu darayaa library-ga (sha256 + koobiyeyn)… {path.name}")
        fw = lib.add(path, model=ns.model, region=ns.region, version=ns.version,
                     android=ns.android, tool=ns.tool)
        print(f"OK  {fw.model} · {fw.version} · {fw.region} · {fw.tool}")
        print(f"    sha256 {fw.sha256[:16]}…{fw.sha256[-8:]} · "
              f"{fw.size_bytes / 1e9:.2f} GB")
        print(f"    meel: {CONFIG.firmware_dir / fw.file}")
        return 0
    return 0


def cmd_helper(ns: argparse.Namespace) -> int:
    d = _find(ns.serial)
    if not d:
        print("Qalab lama helin.", file=sys.stderr)
        return 1
    client = HelperClient(Adb(CONFIG))
    if ns.helper_cmd == "status":
        st = client.status(d.serial)
        print(f"installed={st.installed} version={st.version_name} "
              f"code={st.version_code} compatible={st.compatible}")
        return 0 if st.compatible else 1
    if ns.helper_cmd == "install":
        if not ns.apk:
            print("Isticmaal: helper install <serial> <apk>", file=sys.stderr)
            return 2
        ok, msg = client.install(d.serial, ns.apk)
        print(("OK  " if ok else "FAIL  ") + msg)
        return 0 if ok else 1
    # test
    tests = tuple(ns.tests) or guided.DEFAULT_ORDER
    try:
        results = guided.run_guided(d, Adb(CONFIG), tests=tests)
    except HelperError as exc:
        print(f"Helper khalad: {exc}", file=sys.stderr)
        return 1
    for r in results:
        print(f"[{r.badge:<9}] {r.title}: {r.summary}")
        if r.likely_cause:
            print(f"            Sabab: {r.likely_cause}")
        if r.recommendation:
            print(f"            Talo : {r.recommendation}")
    return 0 if all(r.status.value != "fail" for r in results) else 2


def cmd_repair(ns: argparse.Namespace) -> int:
    d = _find(ns.serial)
    if not d:
        print("Qalab lama helin.", file=sys.stderr)
        return 1
    report = faults_mod.detect(d, Adb(CONFIG))
    print(f"Cillad   : {report.fault.value} ({report.confidence})")
    print(f"Caddayn  : {report.evidence}")
    if report.metrics:
        print(f"Metrics  : {report.metrics}")
    if not report.steps:
        print("Qorshe   : (lama baahan)")
        return 0
    print("Qorshe hagaajin (kan ugu yar khatarta marka hore):")
    for i, s in enumerate(report.steps, 1):
        tag = "XOG-TIRTIR" if s.destructive else ("TOOS" if s.auto else "GACANTA")
        print(f"  {i}. [{tag:<10}] {s.title}")
        if s.detail:
            print(f"                  {s.detail}")
    if not ns.run:
        print("\nHalkan waa qorshe kaliya. Si aad u fuliso tallaabooyinka "
              "ammaanka ah (xog-ilaalin), ku dar --run.", file=sys.stderr)
        return 0 if report.fault.value == "none" else 2

    # --run: execute only the non-destructive steps. Data-erasing steps stop
    # and require the consent gate (not gathered here), so --run never wipes.
    log = LogBus(CONFIG.logs_dir)
    log.subscribe(lambda ln: print(ln.pretty(), file=sys.stderr))
    out = faults_mod.RepairRunner(CONFIG, log).run(report, d, Adb(CONFIG))
    print("\nFulinta:")
    for s in out.done_steps:
        print(f"  ✓ {s}")
    if out.stopped_at:
        print(f"\nWaa la joojiyay: {out.stopped_at}")
        print(f"U baahan   : {out.needs}")
    print(f"\n{out.message}")
    print(f"Job        : {out.job.id} · {out.job.state.value}")
    return 0 if out.job.state.value in ("DONE", "VERIFYING") else 2


def cmd_screenlock(ns: argparse.Namespace) -> int:
    d = _find(ns.serial)
    if not d:
        print("Qalab lama helin.", file=sys.stderr)
        return 1
    plan, frp = screenlock_mod.build_plan(d, Adb(CONFIG))
    print(screenlock_mod.plan_text(plan, frp))
    if plan.data_preserving_options == 0:
        print("\nDIGNIIN: hab xog-ilaalin ah lama helin — reset kaliya ayaa "
              "haray (consent + backup kadib).", file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mofixtool",
                                description="Phone shop repair & diagnostics")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor").set_defaults(func=cmd_doctor)
    sub.add_parser("devices").set_defaults(func=cmd_devices)

    pi = sub.add_parser("info"); pi.add_argument("serial")
    pi.set_defaults(func=cmd_info)

    pd = sub.add_parser("diagnose")
    pd.add_argument("serial")
    pd.add_argument("--tech", help="technician name for the report")
    pd.add_argument("--guided", action="store_true",
                    help="include the helper-app guided tests (touch, sensors, "
                         "camera, speaker->mic)")
    pd.set_defaults(func=cmd_diagnose)

    pf = sub.add_parser("frp"); pf.add_argument("serial")
    pf.set_defaults(func=cmd_frp)

    ps = sub.add_parser("screenlock",
                        help="forgotten screen-lock recovery plan (owner-first)")
    ps.add_argument("serial")
    ps.set_defaults(func=cmd_screenlock)

    pr = sub.add_parser("repair", help="detect software fault + fix plan")
    pr.add_argument("serial")
    pr.add_argument("--run", action="store_true",
                    help="execute the non-destructive fix steps (never wipes)")
    pr.set_defaults(func=cmd_repair)

    pw = sub.add_parser("firmware")
    pwsub = pw.add_subparsers(dest="fw_cmd", required=True)
    pwsub.add_parser("list")
    pwa = pwsub.add_parser("add", help="register a firmware file in the library")
    pwa.add_argument("file", help="path to the firmware image/zip")
    pwa.add_argument("--model", required=True, help="e.g. SM-A145F")
    pwa.add_argument("--version", required=True, help="e.g. A145FXXS6BXI2")
    pwa.add_argument("--region", default="", help="e.g. XSG")
    pwa.add_argument("--android", default="", help="e.g. 14")
    pwa.add_argument("--tool", default="fastboot", choices=["fastboot", "heimdall"])
    pw.set_defaults(func=cmd_firmware)

    ph = sub.add_parser("helper", help="on-device helper app for guided tests")
    ph.add_argument("helper_cmd", choices=["status", "install", "test"])
    ph.add_argument("serial")
    ph.add_argument("apk", nargs="?", help="install: path to mofix-helper.apk")
    ph.add_argument("--test", dest="tests", action="append", default=[],
                    choices=list(guided.TESTS), help="test: run only these (repeatable)")
    ph.set_defaults(func=cmd_helper)
    return p


def main(argv: list[str] | None = None) -> int:
    ns = build_parser().parse_args(argv)
    return ns.func(ns)


if __name__ == "__main__":
    raise SystemExit(main())
