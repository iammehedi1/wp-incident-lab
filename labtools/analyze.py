"""Turn one scenario's evidence folder into summary.json and check it against expect.json.

Everything here is computed from the raw files the lab wrote; nothing is typed by hand.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import parsers as p

PHASES = ("baseline", "incident", "verify")

# Log signatures an engineer greps for. id -> (source, regex, label)
SIGNATURES: dict[str, tuple[str, str, str]] = {
    "nginx_upstream_timeout": ("nginx", r"upstream timed out", "nginx: upstream timed out"),
    "nginx_upstream_refused": ("nginx", r"connect\(\) failed .*Connection refused", "nginx: connect() to PHP-FPM refused"),
    "php_memory_exhausted": ("nginx", r"Allowed memory size of \d+ bytes exhausted", "PHP Fatal: allowed memory size exhausted"),
    "php_fatal": ("nginx", r"PHP Fatal error", "PHP Fatal error (via FastCGI stderr)"),
    "wpdb_error": ("nginx", r"WordPress database error", "WordPress database error"),
    "fpm_max_children": ("fpm", r"reached pm\.max_children", "PHP-FPM: server reached pm.max_children"),
    "fpm_slow_request": ("fpm", r"executing too slow", "PHP-FPM: request executing too slow (slowlog)"),
    "fpm_terminated": ("fpm", r"execution timed out", "PHP-FPM: request terminated"),
}


class EvidenceError(Exception):
    """The evidence folder is missing something the analysis needs."""


def percentile(values: Sequence[float], q: float) -> float | None:
    """Nearest-rank percentile (q in 0..100): always one of the observed values."""
    if not values:
        return None
    s = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(s)))
    return s[min(rank, len(s)) - 1]


def _ms(v: float | None) -> float | None:
    return None if v is None else round(v * 1000, 1)


def _read_lines(path: Path) -> list[str]:
    return path.read_text(errors="replace").splitlines() if path.is_file() else []


@dataclass
class Evidence:
    root: Path
    phases: dict[str, tuple[int, int]]
    events: list[dict[str, str]]
    access: list[p.Access]
    nginx_errors: list[p.NginxError]
    fpm_log: list[p.FpmLog]
    slow: list[p.SlowTrace]
    fpm_access: list[p.FpmAccess]
    fpm_samples: list[dict[str, Any]]
    db_samples: list[dict[str, Any]]
    k6: dict[str, dict[str, Any]]
    fix: dict[str, str]
    versions: dict[str, str]
    checks: dict[str, p.Check]
    malformed: dict[str, int]

    @property
    def t0(self) -> int:
        return min((s for s, _ in self.phases.values()), default=0)


def load(root: Path | str) -> Evidence:
    root = Path(root)
    if not (root / "phases.tsv").is_file():
        raise EvidenceError(f"{root}: missing phases.tsv (not a lab evidence folder?)")
    phases: dict[str, tuple[int, int]] = {}
    starts: dict[str, int] = {}
    for row in p.parse_rows_tsv((root / "phases.tsv").read_text()):
        phase = row.get("phase")
        if not phase:
            continue
        try:
            ts = int(row["ts_ms"])
            float(ts)
        except (KeyError, ValueError, OverflowError):
            continue
        if row.get("event") == "start":
            starts[phase] = ts
        elif row.get("event") == "end" and phase in starts:
            phases[phase] = (starts[phase], ts)
    missing = [ph for ph in PHASES if ph not in phases]
    if missing:
        raise EvidenceError(f"{root}: phases without start/end: {', '.join(missing)}")

    malformed: dict[str, int] = {}

    def parsed(name: str, fn: Any) -> Any:
        items, bad = fn(_read_lines(root / name))
        malformed[name] = bad
        return items

    k6: dict[str, dict[str, Any]] = {}
    for ph in PHASES:
        f = root / "k6" / f"k6-{ph}.json"
        if f.is_file():
            try:
                data = json.loads(f.read_text())
            except ValueError:
                malformed[f"k6/k6-{ph}.json"] = 1
            else:
                if isinstance(data, dict):
                    k6[ph] = data
                else:
                    malformed[f"k6/k6-{ph}.json"] = 1
    checks = {}
    for f in sorted((root / "checks").glob("*.txt")):
        c = p.parse_check(f.read_text(errors="replace"))
        if c:
            checks[c.id] = c
    return Evidence(
        root=root,
        phases=phases,
        events=p.parse_rows_tsv((root / "events.tsv").read_text()) if (root / "events.tsv").is_file() else [],
        access=parsed("logs/nginx-access.jsonl", p.parse_nginx_access),
        nginx_errors=parsed("logs/nginx-error.log", p.parse_nginx_error),
        fpm_log=parsed("logs/php-fpm.log", p.parse_fpm_log),
        slow=parsed("logs/php-fpm-slow.log", p.parse_slowlog),
        fpm_access=parsed("logs/php-fpm-access.log", p.parse_fpm_access),
        fpm_samples=parsed("samples-fpm.jsonl", p.parse_jsonl),
        db_samples=parsed("samples-db.jsonl", p.parse_jsonl),
        k6=k6,
        fix=p.parse_kv_tsv((root / "fix.tsv").read_text()) if (root / "fix.tsv").is_file() else {},
        versions=p.parse_kv_tsv((root / "versions.tsv").read_text()) if (root / "versions.tsv").is_file() else {},
        checks=checks,
        malformed=malformed,
    )


# ---------------------------------------------------------------- per-phase metrics

def _request_stats(rows: Sequence[p.Access], duration_s: float) -> dict[str, Any]:
    times = [r.request_time for r in rows]
    status = Counter(str(r.status) for r in rows)
    errors = sum(1 for r in rows if r.status >= 500)
    return {
        "requests": len(rows),
        "rate_rps": round(len(rows) / duration_s, 2) if duration_s else None,
        "status": dict(sorted(status.items())),
        "errors_5xx": errors,
        "redirects_3xx": sum(1 for r in rows if 300 <= r.status < 400),
        "error_rate": round(errors / len(rows), 4) if rows else 0.0,
        "p50_ms": _ms(percentile(times, 50)),
        "p95_ms": _ms(percentile(times, 95)),
        "p99_ms": _ms(percentile(times, 99)),
        "max_ms": _ms(max(times, default=None) if times else None),
        # Little's law: mean requests in flight at nginx = arrival rate x mean time in system.
        "in_flight_mean": round(sum(times) / duration_s, 2) if duration_s else None,
    }


def _in(ts: float, window: tuple[int, int]) -> bool:
    return window[0] <= ts <= window[1]


def _finite_number(v: Any) -> int | float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        number = float(v)
    except OverflowError:
        return None
    return v if math.isfinite(number) else None


def _fpm_value(sample: dict[str, Any], key: str) -> int | None:
    fpm = sample.get("fpm")
    if isinstance(fpm, dict):
        value = _finite_number(fpm.get(key))
        return int(value) if value is not None else None
    return None


def _maxof(values: Iterable[int | float | None]) -> int | float | None:
    vals = [n for v in values if (n := _finite_number(v)) is not None]
    return max(vals) if vals else None


def phase_summary(ev: Evidence, phase: str) -> dict[str, Any]:
    window = ev.phases[phase]
    duration_s = (window[1] - window[0]) / 1000
    rows = [r for r in ev.access if r.phase == phase]
    out: dict[str, Any] = {"start_ms": window[0], "end_ms": window[1], "duration_s": round(duration_s, 1)}
    out.update(_request_stats(rows, duration_s))
    out["upstream_header_p95_ms"] = _ms(percentile([r.upstream_header_time for r in rows
                                                     if r.upstream_header_time is not None], 95))
    kinds: dict[str, list[p.Access]] = defaultdict(list)
    for r in rows:
        kinds[r.kind or "other"].append(r)
    out["by_kind"] = {k: _request_stats(v, duration_s) for k, v in sorted(kinds.items())}

    fs = [s for s in ev.fpm_samples if _in(s["ts_ms"], window)]
    reached = [v for v in (_fpm_value(s, "max children reached") for s in fs) if v is not None]
    out["fpm"] = {
        "samples": len(fs),
        "unreachable_samples": sum(1 for s in fs if s.get("fpm") is None),
        "max_active": _maxof(_fpm_value(s, "active processes") for s in fs),
        "max_total": _maxof(_fpm_value(s, "total processes") for s in fs),
        "max_listen_queue": _maxof(_fpm_value(s, "listen queue") for s in fs),
        # The counter is cumulative since PHP-FPM started; the phase's share is max - min.
        "max_children_reached": (max(reached) - min(reached)) if reached else None,
    }
    ds = [s for s in ev.db_samples if _in(s["ts_ms"], window)]
    out["db"] = {
        "samples": len(ds),
        "max_lock_waits": _maxof(s.get("lock_waits") for s in ds),
        "max_queries": _maxof(s.get("queries") for s in ds),
        "max_oldest_trx_s": _maxof(s.get("oldest_trx_s") for s in ds),
    }

    # PHP side, joined to nginx by request id: worker time and peak memory per request.
    by_rid = {r.rid: r for r in rows}
    php = [(a, by_rid[a.rid]) for a in ev.fpm_access if a.rid in by_rid]

    def php_stats(items: Sequence[tuple[p.FpmAccess, p.Access]]) -> dict[str, Any]:
        mem = [a.peak_mem_kb for a, _ in items]
        dur = [a.duration_ms for a, _ in items]
        return {
            "requests": len(items),
            "peak_mem_kb_p50": percentile(mem, 50),
            "peak_mem_kb_max": max(mem) if mem else None,
            "duration_ms_p50": percentile(dur, 50),
            "duration_ms_p95": percentile(dur, 95),
            "duration_ms_mean": round(sum(dur) / len(dur), 1) if dur else None,
        }

    out["php"] = php_stats(php)
    pk: dict[str, list[tuple[p.FpmAccess, p.Access]]] = defaultdict(list)
    for a, r in php:
        pk[r.kind or "other"].append((a, r))
    out["php"]["by_kind"] = {k: php_stats(v) for k, v in sorted(pk.items())}
    # Workers the offered load needs: arrival rate x mean PHP service time (queue wait excluded).
    mean_ms = out["php"]["duration_ms_mean"]
    out["php"]["workers_needed"] = (round(len(rows) / duration_s * mean_ms / 1000, 2)
                                    if mean_ms is not None and duration_s else None)

    raw_metrics = ev.k6.get(phase, {}).get("metrics", {})
    k: dict[str, Any] = raw_metrics if isinstance(raw_metrics, dict) else {}

    def k6_values(metric: str) -> dict[str, Any]:
        entry = k.get(metric)
        values = entry.get("values") if isinstance(entry, dict) else None
        return values if isinstance(values, dict) else {}

    if k:
        dur_v = k6_values("http_req_duration")
        p50_ms = _finite_number(dur_v.get("med"))
        p95_ms = _finite_number(dur_v.get("p(95)"))
        dropped = _finite_number(k6_values("dropped_iterations").get("count"))
        out["k6"] = {
            "requests": _finite_number(k6_values("http_reqs").get("count")),
            "failed_rate": _finite_number(k6_values("http_req_failed").get("rate")),
            "p50_ms": round(float(p50_ms), 1) if p50_ms is not None else None,
            "p95_ms": round(float(p95_ms), 1) if p95_ms is not None else None,
            "dropped_iterations": dropped if dropped is not None else 0,
            "max_vus": _finite_number(k6_values("vus_max").get("max")),
        }
    return out


# ---------------------------------------------------------------- signatures and slowlog

def _phase_of(ev: Evidence, ts_ms: int) -> str:
    """Log lines have 1 s resolution; a line belongs to the last phase that started before it."""
    best, best_start = "setup", -1
    for name, (start, _end) in ev.phases.items():
        if start - 1000 <= ts_ms and start > best_start:
            best, best_start = name, start
    return best


def signatures(ev: Evidence) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    sources: dict[str, list[tuple[int, str]]] = {
        "nginx": [(e.ts_ms, e.line) for e in ev.nginx_errors],
        "fpm": [(e.ts_ms, e.line) for e in ev.fpm_log],
    }
    for sid, (src, rx, label) in SIGNATURES.items():
        pat = re.compile(rx)
        hits = sorted(((ts, line) for ts, line in sources[src] if pat.search(line)), key=lambda item: item[0])
        if not hits:
            continue
        by_phase = Counter(_phase_of(ev, ts) for ts, _ in hits)
        out[sid] = {
            "label": label,
            "source": src,
            "count": len(hits),
            "first_ms": hits[0][0],
            "last_ms": hits[-1][0],
            "first_line": hits[0][1],
            "by_phase": dict(by_phase),
        }
    return out


def slowlog_summary(ev: Evidence) -> dict[str, Any]:
    frames: Counter[str] = Counter()
    plugins: Counter[str] = Counter()
    top: Counter[str] = Counter()
    for t in ev.slow:
        for fn in {f.function for f in t.frames}:
            frames[fn] += 1
        if t.frames:
            top[t.frames[0].function] += 1
        if t.plugin:
            plugins[t.plugin] += 1
    example = next((t for t in ev.slow if t.plugin), ev.slow[0] if ev.slow else None)
    return {
        "traces": len(ev.slow),
        "by_phase": dict(Counter(_phase_of(ev, t.ts_ms) for t in ev.slow)),
        "top_frames": dict(top.most_common(8)),
        "frames": dict(frames.most_common(40)),
        "plugins": dict(plugins.most_common()),
        "example": example.text if example else "",
    }


def _num(v: str) -> int | float | str:
    try:
        return int(v)
    except ValueError:
        try:
            return float(v)
        except ValueError:
            return v


def event_rows(ev: Evidence) -> list[tuple[int, str, str]]:
    rows: list[tuple[int, str, str]] = []
    for e in ev.events:
        raw = e.get("ts_ms", "")
        if not (raw.isascii() and raw.isdigit()):
            continue
        ts = int(raw)
        try:
            float(ts)
        except OverflowError:
            continue
        rows.append((ts, e.get("kind", ""), e.get("detail", "")))
    return rows


def summarize(ev: Evidence) -> dict[str, Any]:
    return {
        "scenario": ev.root.name,
        "t0_ms": ev.t0,
        "phases": {ph: phase_summary(ev, ph) for ph in PHASES},
        "signatures": signatures(ev),
        "slowlog": slowlog_summary(ev),
        "fix": {k: _num(v) for k, v in ev.fix.items()},
        "events": [{"ts_ms": ts, "kind": kind, "detail": detail} for ts, kind, detail in event_rows(ev)],
        "versions": ev.versions,
        "checks": sorted(ev.checks),
        "malformed_lines": {k: v for k, v in ev.malformed.items() if v},
    }


# ---------------------------------------------------------------- expectations

def resolve(summary: dict[str, Any], path: str) -> Any:
    cur: Any = summary
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


_OPS = {
    "==": lambda a, b: a == b, "<": lambda a, b: a < b, "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b, ">=": lambda a, b: a >= b,
}


def check_expectations(summary: dict[str, Any], expectations: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each expectation compares a metric with a value, or with factor x another metric."""
    results = []
    for e in expectations:
        actual = resolve(summary, e["metric"])
        if actual is None:
            actual = e.get("default")
        if "ref" in e:
            ref = resolve(summary, e["ref"])
            target = None if ref is None else ref * e.get("factor", 1)
            shown = f'{e.get("factor", 1)} x {e["ref"]} = {target}'
        else:
            target = e["value"]
            shown = str(target)
        op = _OPS.get(e["op"])
        if op is None:
            raise ValueError(f"unknown op {e['op']!r} in expectation {e}")
        ok = isinstance(actual, (int, float)) and isinstance(target, (int, float)) and bool(op(actual, target))
        results.append({"metric": e["metric"], "op": e["op"], "expected": shown, "actual": actual,
                        "ok": ok, "why": e.get("why", "")})
    return results
