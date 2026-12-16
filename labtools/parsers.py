"""Parsers for the evidence files one lab run produces.

Every parser takes lines (or text) and never raises on bad input: lines it cannot read are
counted and skipped, because real incident logs are truncated, interleaved and rotated.
"""

from __future__ import annotations

import calendar
import json
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

# ---------------------------------------------------------------- nginx access (JSON lines)


@dataclass(frozen=True)
class Access:
    end_ms: int
    start_ms: int
    rid: str
    method: str
    uri: str
    status: int
    bytes: int
    request_time: float
    upstream_header_time: float | None
    upstream_response_time: float | None
    upstream_status: str
    phase: str
    kind: str


def _upstream_seconds(value: object) -> float | None:
    """nginx writes '-', '', '0.512' or '0.001, 0.512' (one value per upstream tried)."""
    if not isinstance(value, str):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            try:
                seconds = float(value)
            except OverflowError:
                return None
            return seconds if math.isfinite(seconds) else None
        return None
    total, seen = 0.0, False
    for part in re.split(r"[,:]\s*", value):
        try:
            seconds = float(part)
        except ValueError:
            continue
        if math.isfinite(seconds):
            total += seconds
            seen = True
    return total if seen else None


def parse_nginx_access(lines: Iterable[str]) -> tuple[list[Access], int]:
    out: list[Access] = []
    bad = 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
            msec = float(d["msec"])
            rt = float(d["request_time"])
            if not (math.isfinite(msec) and math.isfinite(rt)) or msec < 0 or rt < 0:
                raise ValueError("non-finite or negative timing")
            end_ms_float = msec * 1000
            rt_ms_float = rt * 1000
            if not (math.isfinite(end_ms_float) and math.isfinite(rt_ms_float)):
                raise OverflowError("timing out of range")
            end_ms = round(end_ms_float)
            out.append(Access(
                end_ms=end_ms,
                start_ms=end_ms - round(rt_ms_float),
                rid=str(d.get("rid", "")),
                method=str(d.get("method", "")),
                uri=str(d.get("uri", "")),
                status=int(d["status"]),
                bytes=int(d.get("bytes", 0) or 0),
                request_time=rt,
                upstream_header_time=_upstream_seconds(d.get("upstream_header_time")),
                upstream_response_time=_upstream_seconds(d.get("upstream_response_time")),
                upstream_status=str(d.get("upstream_status", "")),
                phase=str(d.get("phase", "")),
                kind=str(d.get("kind", "")),
            ))
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            bad += 1
    return out, bad


# ---------------------------------------------------------------- nginx error log

_NGINX_ERR = re.compile(
    r"^(\d{4})/(\d{2})/(\d{2}) (\d{2}):(\d{2}):(\d{2}) \[(\w+)\] (\d+)#\d+: (?:\*(\d+) )?(.*)$"
)
_NGINX_REQ = re.compile(r', request: "([A-Z]+) (\S+) [^"]*"')


@dataclass(frozen=True)
class NginxError:
    ts_ms: int
    level: str
    connection: int | None
    message: str
    method: str
    uri: str
    line: str


def _utc_ms(y: int, mo: int, d: int, h: int, mi: int, s: int) -> int:
    datetime(y, mo, d, h, mi, s)
    return calendar.timegm((y, mo, d, h, mi, s, 0, 0, 0)) * 1000


def parse_nginx_error(lines: Iterable[str]) -> tuple[list[NginxError], int]:
    """Continuation lines (no timestamp) are appended to the previous entry."""
    out: list[NginxError] = []
    bad = 0
    for raw in lines:
        line = raw.rstrip("\r\n")
        if not line.strip():
            continue
        m = _NGINX_ERR.match(line)
        if not m:
            if out:
                prev = out[-1]
                out[-1] = NginxError(prev.ts_ms, prev.level, prev.connection,
                                     prev.message + "\n" + line, prev.method, prev.uri, prev.line + "\n" + line)
            else:
                bad += 1
            continue
        y, mo, d, h, mi, s = (int(m.group(i)) for i in range(1, 7))
        try:
            ts = _utc_ms(y, mo, d, h, mi, s)
        except (ValueError, OverflowError):
            bad += 1
            continue
        req = _NGINX_REQ.search(line)
        out.append(NginxError(
            ts_ms=ts, level=m.group(7), connection=int(m.group(9)) if m.group(9) else None,
            message=m.group(10), method=req.group(1) if req else "", uri=req.group(2) if req else "", line=line,
        ))
    return out, bad


# ---------------------------------------------------------------- PHP-FPM error log and slowlog

_MONTHS = {m: i for i, m in enumerate(
    ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), start=1)}
_FPM_TS = re.compile(r"^\[(\d{2})-(\w{3})-(\d{4}) (\d{2}):(\d{2}):(\d{2})(?:\.\d+)?\]\s+(.*)$")
_FPM_LEVEL = re.compile(r"^(DEBUG|NOTICE|WARNING|ERROR|ALERT):\s+(.*)$")


def _fpm_ts(m: re.Match[str]) -> int | None:
    month = _MONTHS.get(m.group(2))
    if month is None:
        return None
    try:
        return _utc_ms(int(m.group(3)), month, int(m.group(1)), int(m.group(4)), int(m.group(5)), int(m.group(6)))
    except (ValueError, OverflowError):
        return None


@dataclass(frozen=True)
class FpmLog:
    ts_ms: int
    level: str
    message: str
    line: str


def parse_fpm_log(lines: Iterable[str]) -> tuple[list[FpmLog], int]:
    out: list[FpmLog] = []
    bad = 0
    for raw in lines:
        line = raw.rstrip("\r\n")
        if not line.strip():
            continue
        m = _FPM_TS.match(line)
        ts = _fpm_ts(m) if m else None
        if m is None or ts is None:
            bad += 1
            continue
        lm = _FPM_LEVEL.match(m.group(7))
        out.append(FpmLog(ts, lm.group(1) if lm else "", lm.group(2) if lm else m.group(7), line))
    return out, bad


_FRAME = re.compile(r"^\[0x[0-9a-fA-F]+\]\s+(.+?)\(\)\s+(\S+?):(\d+)$")
_PLUGIN = re.compile(r"/wp-content/(?:plugins/([^/]+)/|mu-plugins/([^/]+?)(?:\.php)?(?:/|$))")


@dataclass(frozen=True)
class Frame:
    function: str
    file: str
    line: int


@dataclass
class SlowTrace:
    ts_ms: int
    pid: int
    script: str
    frames: list[Frame] = field(default_factory=list)
    text: str = ""

    @property
    def plugin(self) -> str | None:
        """The innermost frame in a plugin or must-use plugin: the code that was waiting."""
        for f in self.frames:
            m = _PLUGIN.search(f.file)
            if m:
                return m.group(1) or m.group(2)
        return None


_SLOW_HEAD = re.compile(r"^\[(\d{2})-(\w{3})-(\d{4}) (\d{2}):(\d{2}):(\d{2})\]\s+\[pool [^\]]+\] pid (\d+)")


def parse_slowlog(lines: Iterable[str]) -> tuple[list[SlowTrace], int]:
    out: list[SlowTrace] = []
    bad = 0
    cur: SlowTrace | None = None
    buf: list[str] = []

    def close() -> None:
        if cur is not None:
            cur.text = "\n".join(buf).strip()
            out.append(cur)

    for raw in lines:
        line = raw.rstrip("\r\n")
        h = _SLOW_HEAD.match(line)
        if h:
            close()
            ts = _fpm_ts(h)
            if ts is None:
                cur, buf = None, []
                bad += 1
                continue
            cur, buf = SlowTrace(ts, int(h.group(7)), ""), [line]
            continue
        if not line.strip():
            continue
        if cur is None:
            bad += 1
            continue
        buf.append(line)
        if line.startswith("script_filename = "):
            cur.script = line.split("=", 1)[1].strip()
            continue
        fm = _FRAME.match(line.strip())
        if fm:
            cur.frames.append(Frame(fm.group(1), fm.group(2), int(fm.group(3))))
        else:
            bad += 1
    close()
    return out, bad


# ---------------------------------------------------------------- PHP-FPM access log

@dataclass(frozen=True)
class FpmAccess:
    start_ms: int
    rid: str
    pid: int
    status: int
    duration_ms: float
    peak_mem_kb: int
    cpu_pct: float
    method: str
    uri: str


_FPM_ACCESS_TS = "%Y-%m-%dT%H:%M:%S%z"


def parse_fpm_access(lines: Iterable[str]) -> tuple[list[FpmAccess], int]:
    """Format (lab/php-fpm/zzz-lab-pool.conf): time rid pid status ms kb cpu% method uri."""
    out: list[FpmAccess] = []
    bad = 0
    for raw in lines:
        line = raw.rstrip("\r\n")
        parts = line.split(" ", 8)
        if len(parts) < 8 or not parts[0]:
            if line.strip():
                bad += 1
            continue
        try:
            start = datetime.strptime(parts[0], _FPM_ACCESS_TS)
            duration_ms = float(parts[4])
            peak_mem_kb = int(parts[5])
            cpu_pct = float(parts[6].rstrip("%"))
            if not (math.isfinite(duration_ms) and math.isfinite(cpu_pct)):
                raise ValueError("non-finite timing")
            if duration_ms < 0 or peak_mem_kb < 0 or cpu_pct < 0:
                raise ValueError("negative metric")
            try:
                peak_mem_float = float(peak_mem_kb)
            except OverflowError as e:
                raise ValueError("memory out of range") from e
            if not math.isfinite(peak_mem_float):
                raise ValueError("memory out of range")
            start_ms = round(start.timestamp() * 1000)
            if not math.isfinite(float(start_ms)):
                raise ValueError("timestamp out of range")
            out.append(FpmAccess(
                start_ms=start_ms,
                rid=parts[1], pid=int(parts[2]), status=int(parts[3]),
                duration_ms=duration_ms, peak_mem_kb=peak_mem_kb,
                cpu_pct=cpu_pct, method=parts[7],
                uri=parts[8] if len(parts) > 8 else "",
            ))
        except (ValueError, IndexError, OverflowError, OSError):
            bad += 1
    return out, bad


# ---------------------------------------------------------------- samplers, TSV side files, checks

def _finite_ts(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        number = float(value)
    except OverflowError:
        return False
    return math.isfinite(number)


def parse_jsonl(lines: Iterable[str]) -> tuple[list[dict[str, object]], int]:
    out: list[dict[str, object]] = []
    bad = 0
    for line in lines:
        if not line.strip():
            continue
        try:
            d = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if isinstance(d, dict) and _finite_ts(d.get("ts_ms")):
            out.append(d)
        else:
            bad += 1
    return out, bad


def parse_kv_tsv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        if "\t" in line:
            k, v = line.split("\t", 1)
            out[k.strip()] = v.strip()
    return out


def parse_rows_tsv(text: str) -> list[dict[str, str]]:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    head = lines[0].split("\t")
    return [dict(zip(head, ln.split("\t"), strict=False)) for ln in lines[1:]]


@dataclass(frozen=True)
class Check:
    id: str
    where: str
    command: str
    at_ms: int
    took_ms: int
    output: str


def parse_check(text: str) -> Check | None:
    head, sep, body = text.partition("# ---\n")
    if not sep:
        return None
    meta: dict[str, str] = {}
    for line in head.splitlines():
        if line.startswith("# ") and ": " in line:
            k, v = line[2:].split(": ", 1)
            meta[k] = v
    try:
        at_ms = int(meta.get("at_ms", "0"))
        took_ms = int(meta.get("took_ms", "0"))
        float(at_ms)
        float(took_ms)
        return Check(meta["check"], meta.get("where", ""), meta.get("command", ""),
                     at_ms, took_ms, body.rstrip("\n"))
    except (KeyError, ValueError, OverflowError):
        return None
