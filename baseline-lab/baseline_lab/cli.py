"""CLI for baseline-lab (read-only measurement lab).

Usage (from baseline-lab/):
    python -m baseline_lab profile          # device fingerprint
    python -m baseline_lab s1 [N]           # launch timing, N repeats (default 5)
    python -m baseline_lab s2 [seconds]     # memory sampling (default 120)
    python -m baseline_lab s3 [seconds]     # charger-gap capture (default 30)
    python -m baseline_lab s4               # boot time
    python -m baseline_lab compare          # merge latest AC + DC S3 runs
    python -m baseline_lab diagnose         # rule-based findings
    python -m baseline_lab report           # write Markdown report
    python -m baseline_lab all              # profile+s1+s2+s3+s4+diagnose+report
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .context import capture
from .diagnostics import diagnose
from .report import build_report
from .scenarios import s1_launch, s2_memory, s3_charger, s3_compare, s4_boot
from .storage import Store

DEFAULT_DATA = Path(__file__).resolve().parent.parent / "data"


def _store(args) -> Store:
    return Store(Path(args.data_dir))


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def cmd_profile(args) -> int:
    ctx = capture(power_settings=True)
    from .winutil import windows_profile
    extra = windows_profile()
    result = {"baseline_lab": __version__, "read_only": True,
              "context": ctx}
    if extra:
        result["windows"] = extra
    _store(args).save_run("profile", ctx, {"ok": True})
    _print(result)
    return 0


def cmd_s1(args) -> int:
    store = _store(args)
    ctx = capture(power_settings=False)
    result = s1_launch(repeat=args.repeat)
    store.save_run("S1", ctx, result, ctx.get("power_source"))
    _print(result)
    return 0 if result.get("ok") else 1


def cmd_s2(args) -> int:
    store = _store(args)
    ctx = capture(power_settings=False)
    print(f"[s2] sampling memory for {args.duration}s "
          f"(power: {ctx.get('power_source')}) — do your normal work...",
          file=sys.stderr)
    result = s2_memory(duration_s=args.duration, interval_s=args.interval)
    samples = result.pop("samples", [])
    store.save_run("S2", ctx, result, ctx.get("power_source"))
    run_id = store.conn.execute(
        "SELECT MAX(id) FROM runs WHERE scenario='S2'").fetchone()[0]
    store.save_samples(run_id, samples)
    _print(result)
    return 0 if result.get("ok") else 1


def cmd_s3(args) -> int:
    store = _store(args)
    print(f"[s3] capturing charger-gap data for {args.duration}s on "
          f"CURRENT power source — keep it on this source until done...",
          file=sys.stderr)
    result = s3_charger(duration_s=args.duration)
    store.save_run("S3", result=result, context=capture(power_settings=False),
                   power_source=result.get("power_source"))
    _print(result)
    return 0 if result.get("ok") else 1


def cmd_s4(args) -> int:
    store = _store(args)
    result = s4_boot()
    store.save_run("S4", capture(power_settings=False), result)
    _print(result)
    return 0 if result.get("ok") else 1


def cmd_compare(args) -> int:
    store = _store(args)
    ac = store.latest("S3", power_source="ac")
    dc = store.latest("S3", power_source="dc")
    if not ac or not dc:
        missing = []
        if not ac:
            missing.append("ac (شغّل s3 والجهاز على الشاحن)")
        if not dc:
            missing.append("dc (شغّل s3 بعد فصل الشاحن)")
        _print({"ok": False, "missing": missing})
        return 1
    result = s3_compare(ac["result"], dc["result"])
    store.save_run("S3-compare", capture(power_settings=False), result)
    _print(result)
    return 0


def cmd_diagnose(args) -> int:
    store = _store(args)
    s1 = store.latest("S1")
    s2 = store.latest("S2")
    s3 = store.latest("S3")
    from .winutil import startup_entries
    entries = startup_entries()
    findings = diagnose(
        context=capture(power_settings=False),
        s2_result=s2["result"] if s2 else None,
        s3_result=s3["result"] if s3 else None,
        s1_result=s1["result"] if s1 else None,
        startup_count=len(entries) if entries else None,
    )
    store.save_run("diagnose", capture(power_settings=False),
                   {"findings": findings})
    _print({"findings": findings})
    return 0


def cmd_report(args) -> int:
    store = _store(args)
    diag = store.latest("diagnose")
    findings = (diag["result"].get("findings") if diag else None) or []
    if not findings:
        s1 = store.latest("S1")
        s2 = store.latest("S2")
        s3 = store.latest("S3")
        from .winutil import startup_entries
        entries = startup_entries()
        findings = diagnose(
            context=capture(power_settings=False),
            s2_result=s2["result"] if s2 else None,
            s3_result=s3["result"] if s3 else None,
            s1_result=s1["result"] if s1 else None,
            startup_count=len(entries) if entries else None,
        )
    cmp_run = store.latest("S3-compare")
    md = build_report(store, findings,
                      s3_compare=cmp_run["result"] if cmp_run else None)
    out = Path(args.data_dir) / "report.md"
    out.write_text(md, encoding="utf-8")
    print(f"report written: {out}")
    return 0


def cmd_all(args) -> int:
    rc = 0
    for fn in (cmd_profile, cmd_s1, cmd_s2, cmd_s3, cmd_s4,
               cmd_diagnose, cmd_report):
        rc = max(rc, fn(args))
    return rc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="baseline-lab",
        description="Read-only Windows performance measurement lab (MVP v0.1)")
    ap.add_argument("--data-dir", default=str(DEFAULT_DATA),
                    help="directory for SQLite DB and reports")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("profile", help="device fingerprint + context")

    p = sub.add_parser("s1", help="launch timing benchmark")
    p.add_argument("repeat", type=int, nargs="?", default=5)

    p = sub.add_parser("s2", help="passive memory sampling")
    p.add_argument("duration", type=int, nargs="?", default=120)
    p.add_argument("--interval", type=float, default=2.0)

    p = sub.add_parser("s3", help="charger-gap capture (run on AC then DC)")
    p.add_argument("duration", type=int, nargs="?", default=30)

    sub.add_parser("s4", help="boot time from Event Log")
    sub.add_parser("compare", help="merge latest AC + DC S3 runs")
    sub.add_parser("diagnose", help="rule-based findings")
    sub.add_parser("report", help="write Markdown report")
    sub.add_parser("all", help="run everything (S2 with --short duration)")

    args = ap.parse_args(argv)
    handlers = {
        "profile": cmd_profile, "s1": cmd_s1, "s2": cmd_s2, "s3": cmd_s3,
        "s4": cmd_s4, "compare": cmd_compare, "diagnose": cmd_diagnose,
        "report": cmd_report, "all": cmd_all,
    }
    return handlers[args.cmd](args)
