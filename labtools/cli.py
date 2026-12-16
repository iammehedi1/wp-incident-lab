"""labtools: analyze wp-incident-lab evidence.

  python3 -m labtools analyze evidence/<scenario> [--expect F] [--write F] [--json]
  python3 -m labtools timeline evidence/<scenario> [--write F]
  python3 -m labtools report evidence [--format md|json]

Exit codes: 0 ok, 1 an expectation failed, 2 bad input (missing or unreadable evidence).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .analyze import PHASES, EvidenceError, check_expectations, load, summarize
from .timeline import build_timeline

EXIT_OK, EXIT_FAILED, EXIT_INPUT = 0, 1, 2


def _fmt(v: Any, unit: str = "") -> str:
    if v is None:
        return "-"
    if isinstance(v, float):
        v = f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.2f}".rstrip("0").rstrip(".")
    return f"{v}{unit}"


def _human(summary: dict[str, Any], results: list[dict[str, Any]] | None) -> str:
    lines = [f"scenario {summary['scenario']}", ""]
    head = f"{'phase':<10}{'requests':>9}{'5xx':>6}{'p50':>9}{'p95':>9}{'fpm queue':>11}{'lock waits':>12}{'PHP mem p50':>13}"
    lines.append(head)
    for ph in PHASES:
        s = summary["phases"][ph]
        lines.append(
            f"{ph:<10}{s['requests']:>9}{s['errors_5xx']:>6}{_fmt(s['p50_ms'], 'ms'):>9}{_fmt(s['p95_ms'], 'ms'):>9}"
            f"{_fmt(s['fpm']['max_listen_queue']):>11}{_fmt(s['db']['max_lock_waits']):>12}"
            f"{_fmt(s['php']['peak_mem_kb_p50'], 'KB'):>13}"
        )
    if summary["signatures"]:
        lines += ["", "log signatures:"]
        for sig in summary["signatures"].values():
            lines.append(f"  {sig['count']:>5} x {sig['label']}  {dict(sig['by_phase'])}")
    sl = summary["slowlog"]
    if sl["traces"]:
        lines += ["", f"slowlog: {sl['traces']} traces; innermost frames {sl['top_frames']}; plugins {sl['plugins']}"]
    if summary.get("malformed_lines"):
        lines += ["", f"skipped malformed lines: {summary['malformed_lines']}"]
    if results is not None:
        lines += ["", "expectations:"]
        for r in results:
            mark = "PASS" if r["ok"] else "FAIL"
            lines.append(f"  {mark} {r['metric']} {r['op']} {r['expected']} (actual {_fmt(r['actual'])}): {r['why']}")
    return "\n".join(lines)


def cmd_analyze(a: argparse.Namespace) -> int:
    summary = summarize(load(a.dir))
    results = None
    if a.expect:
        results = check_expectations(summary, json.loads(Path(a.expect).read_text()))
        summary["expectations"] = results
    if a.write:
        Path(a.write).write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, indent=1) if a.json else _human(summary, results))
    return EXIT_FAILED if results and not all(r["ok"] for r in results) else EXIT_OK


def cmd_timeline(a: argparse.Namespace) -> int:
    data = json.dumps(build_timeline(load(a.dir)), separators=(",", ":"))
    if a.write:
        Path(a.write).write_text(data)
    else:
        print(data)
    return EXIT_OK


def cmd_report(a: argparse.Namespace) -> int:
    """One row per scenario from each summary.json: the before/after numbers for the README."""
    root = Path(a.dir)
    meta = json.loads((root / "meta.json").read_text()) if (root / "meta.json").is_file() else {}
    rows = []
    for f in sorted(root.glob("*/summary.json")):
        s = json.loads(f.read_text())
        inc, ver = s["phases"]["incident"], s["phases"]["verify"]
        expectations = s.get("expectations", [])
        rows.append({
            "scenario": s["scenario"],
            "incident": f"{inc['errors_5xx']}/{inc['requests']} 5xx, p95 {_fmt(inc['p95_ms'], ' ms')}",
            "verify": f"{ver['errors_5xx']}/{ver['requests']} 5xx, p95 {_fmt(ver['p95_ms'], ' ms')}",
            "passed": bool(expectations) and all(r["ok"] for r in expectations),
        })
    if not rows:
        print(f"no */summary.json under {root}", file=sys.stderr)
        return EXIT_INPUT
    if a.format == "json":
        print(json.dumps({"meta": meta, "rows": rows}, indent=1))
        return EXIT_OK
    print("| Scenario | Incident (same load) | After the fix | Checks |")
    print("|---|---|---|---|")
    for r in rows:
        print(f"| `{r['scenario']}` | {r['incident']} | {r['verify']} | {'pass' if r['passed'] else 'FAIL'} |")
    if meta:
        print(f"\nCommit `{meta.get('sha', '')[:7]}`, CI run {meta.get('run_url') or 'local'}, {meta.get('generated_at', '')}.")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="labtools", description="Analyze wp-incident-lab evidence folders.",
                                 epilog="Exit codes: 0 ok, 1 an expectation failed, 2 bad input.")
    ap.add_argument("--version", action="version", version=f"labtools {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    an = sub.add_parser("analyze", help="summarize one scenario's evidence and check expectations")
    an.add_argument("dir", help="evidence folder of one scenario, e.g. evidence/fpm-saturation")
    an.add_argument("--expect", help="expect.json with the assertions this run must meet")
    an.add_argument("--write", help="write summary.json here")
    an.add_argument("--json", action="store_true", help="print JSON instead of the text report")
    an.set_defaults(fn=cmd_analyze)
    tl = sub.add_parser("timeline", help="compact timeline JSON for the incident console")
    tl.add_argument("dir")
    tl.add_argument("--write")
    tl.set_defaults(fn=cmd_timeline)
    rp = sub.add_parser("report", help="before/after table across scenarios from summary.json files")
    rp.add_argument("dir", help="evidence root with one folder per scenario")
    rp.add_argument("--format", choices=["md", "json"], default="md")
    rp.set_defaults(fn=cmd_report)
    a = ap.parse_args(argv)
    try:
        return int(a.fn(a))
    except (EvidenceError, FileNotFoundError, KeyError, TypeError, ValueError) as e:
        print(f"labtools: {e}", file=sys.stderr)
        return EXIT_INPUT
