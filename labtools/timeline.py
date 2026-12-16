"""Compact, column-oriented timeline of one run for the incident console.

Times are seconds since the first phase started (t0). Every value comes from the evidence files.
"""

from __future__ import annotations

from typing import Any

from .analyze import Evidence, _phase_of

MAX_LOG_LINES = 600


def _t(ev: Evidence, ts_ms: float) -> float:
    return round((ts_ms - ev.t0) / 1000, 3)


def build_timeline(ev: Evidence) -> dict[str, Any]:
    kinds: list[str] = []
    uris: list[str] = []

    def idx(lst: list[str], v: str) -> int:
        if v not in lst:
            lst.append(v)
        return lst.index(v)

    php_by_rid = {a.rid: a for a in ev.fpm_access}
    req: dict[str, list[Any]] = {k: [] for k in ("t", "ms", "status", "kind", "uri", "phase", "php_wait_ms",
                                                 "php_ms", "mem_kb")}
    phase_names = ["baseline", "incident", "verify"]
    for r in sorted((r for r in ev.access if r.phase in phase_names), key=lambda r: r.start_ms):
        a = php_by_rid.get(r.rid)
        req["t"].append(_t(ev, r.start_ms))
        req["ms"].append(round(r.request_time * 1000))
        req["status"].append(r.status)
        req["kind"].append(idx(kinds, r.kind or "other"))
        req["uri"].append(idx(uris, r.uri))
        req["phase"].append(phase_names.index(r.phase))
        # Wait for a free worker = nginx's upstream time minus PHP's own time, both in ms.
        # Only for answered requests: on a 504 nginx stopped waiting before PHP finished.
        wait = None
        if a and r.status < 500 and r.upstream_response_time is not None:
            wait = max(0, round(r.upstream_response_time * 1000 - a.duration_ms))
        req["php_wait_ms"].append(wait)
        req["php_ms"].append(round(a.duration_ms) if a else None)
        req["mem_kb"].append(a.peak_mem_kb if a else None)

    fpm: dict[str, list[Any]] = {k: [] for k in ("t", "active", "idle", "queue", "total")}
    for s in ev.fpm_samples:
        f = s.get("fpm") if isinstance(s.get("fpm"), dict) else None
        fpm["t"].append(_t(ev, s["ts_ms"]))
        for key, name in (("active", "active processes"), ("idle", "idle processes"),
                          ("queue", "listen queue"), ("total", "total processes")):
            fpm[key].append(f.get(name) if f else None)

    db: dict[str, list[Any]] = {k: [] for k in ("t", "lock_waits", "queries", "oldest_trx_s")}
    for s in ev.db_samples:
        db["t"].append(_t(ev, s["ts_ms"]))
        for key in ("lock_waits", "queries", "oldest_trx_s"):
            db[key].append(s.get(key))

    logs: list[dict[str, Any]] = []
    for e in ev.nginx_errors:
        logs.append({"t": _t(ev, e.ts_ms), "src": "nginx-error.log", "level": e.level, "text": e.line})
    for f in ev.fpm_log:
        logs.append({"t": _t(ev, f.ts_ms), "src": "php-fpm.log", "level": f.level.lower(), "text": f.line})
    for tr in ev.slow:
        head = tr.text.splitlines()[:6]
        logs.append({"t": _t(ev, tr.ts_ms), "src": "php-fpm-slow.log", "level": "trace",
                     "text": "\n".join(head), "plugin": tr.plugin})
    logs.sort(key=lambda x: x["t"])
    omitted = 0
    if len(logs) > MAX_LOG_LINES:  # keep an even spread across the run, and say so
        step = len(logs) / MAX_LOG_LINES
        kept = [logs[int(i * step)] for i in range(MAX_LOG_LINES)]
        omitted = len(logs) - len(kept)
        logs = kept
    for line in logs:
        line["phase"] = _phase_of(ev, round(ev.t0 + line["t"] * 1000))

    return {
        "t0_ms": ev.t0,
        "end_s": _t(ev, max(end for _s, end in ev.phases.values())),
        "phases": [{"name": n, "start_s": _t(ev, s), "end_s": _t(ev, e)} for n, (s, e) in ev.phases.items()],
        "events": [{"t": _t(ev, int(e["ts_ms"])), "kind": e.get("kind", ""), "detail": e.get("detail", "")}
                   for e in ev.events if e.get("ts_ms", "").isdigit()],
        "kinds": kinds,
        "uris": uris,
        "requests": req,
        "fpm": fpm,
        "db": db,
        "logs": logs,
        "logs_omitted": omitted,
        "checks": {cid: {"where": c.where, "command": c.command, "t": _t(ev, c.at_ms), "took_ms": c.took_ms,
                         "output": c.output} for cid, c in ev.checks.items()},
    }
