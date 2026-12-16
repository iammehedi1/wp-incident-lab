"""Parser tests: known lines, malformed lines, and property tests on arbitrary input."""

import json

from hypothesis import given, settings
from hypothesis import strategies as st

from labtools import parsers as p
from labtools.analyze import percentile

TEXT = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=400)
LINES = st.lists(TEXT, max_size=30)


def test_nginx_access_fields_and_upstream_lists():
    line = json.dumps({"msec": 1765000017.0, "rid": "b3", "method": "GET", "uri": "/", "status": 502,
                       "bytes": 160, "request_time": 0.001, "upstream_response_time": "0.000, 0.001",
                       "upstream_header_time": "-", "upstream_status": "502, 502", "phase": "incident", "kind": "home"})
    rows, bad = p.parse_nginx_access([line, "", "{broken"])
    assert bad == 1 and len(rows) == 1
    r = rows[0]
    assert r.status == 502 and r.end_ms == 1765000017000 and r.start_ms == 1765000016999
    assert r.upstream_response_time == 0.001 and r.upstream_header_time is None


def test_nginx_error_request_and_continuation():
    lines = [
        '2025/12/06 05:46:55 [error] 30#30: *41 upstream timed out (110: Operation timed out) while reading '
        'response header from upstream, client: 192.0.2.10, server: _, request: "GET /?s=rye HTTP/1.1"',
        "continued",
    ]
    rows, bad = p.parse_nginx_error(lines)
    assert bad == 0 and len(rows) == 1
    assert rows[0].connection == 41 and rows[0].uri == "/?s=rye" and rows[0].message.endswith("continued")
    assert rows[0].ts_ms == 1765000015000


def test_fpm_log_levels_and_bad_month():
    rows, bad = p.parse_fpm_log([
        "[06-Dec-2025 05:46:52] WARNING: [pool www] server reached pm.max_children setting (3), consider raising it",
        "[06-Foo-2025 05:46:52] NOTICE: x",
    ])
    assert bad == 1 and rows[0].level == "WARNING" and "max_children" in rows[0].message


def test_slowlog_frames_and_plugin_attribution():
    text = """
[06-Dec-2025 05:46:53]  [pool www] pid 25
script_filename = /var/www/html/index.php
[0x00007f5e2a213d00] curl_exec() /var/www/html/wp-includes/Requests/src/Transport/Curl.php:205
[0x00007f5e2a213c40] WpOrg\\Requests\\Transport\\Curl->request() /var/www/html/wp-includes/Requests/src/Requests.php:469
[0x00007f5e2a213b80] lab_partner_rates_fetch() /var/www/html/wp-content/plugins/lab-partner-rates/lab-partner-rates.php:15

[06-Dec-2025 05:46:54]  [pool www] pid 26
script_filename = /var/www/html/index.php
[0x00007f5e2a213d00] usleep() /var/www/html/wp-content/mu-plugins/lab-slow-endpoint.php:14
"""
    traces, bad = p.parse_slowlog(text.splitlines())
    assert bad == 0 and [t.pid for t in traces] == [25, 26]
    assert traces[0].frames[1].function == "WpOrg\\Requests\\Transport\\Curl->request"
    assert traces[0].plugin == "lab-partner-rates" and traces[1].plugin == "lab-slow-endpoint"
    assert traces[0].script == "/var/www/html/index.php"


def test_fpm_access_timezone_and_uri_with_spaces():
    rows, bad = p.parse_fpm_access(["2025-12-06T07:46:41+0200 a1 20 200 48.500 4096 20.62% GET /?q=a b", "x"])
    assert bad == 1
    assert rows[0].start_ms == 1765000001000 and rows[0].uri == "/?q=a b" and rows[0].cpu_pct == 20.62


def test_check_header():
    c = p.parse_check("# check: x\n# where: php\n# command: tail -n 1 f\n# at_ms: 5\n# took_ms: 2\n# ---\nout\n")
    assert c is not None and (c.id, c.where, c.at_ms, c.output) == ("x", "php", 5, "out")
    assert p.parse_check("no header") is None
    huge = p.parse_check("# check: x\n# at_ms: " + "9" * 400 + "\n# ---\nout\n")
    assert huge is None


def test_parsers_reject_nonfinite_and_huge_numeric_values():
    rows, bad = p.parse_nginx_access([
        json.dumps({"msec": 1e308, "request_time": 0.0, "status": 200}),
        '{"msec": Infinity, "request_time": 0, "status": 200}',
        json.dumps({"msec": 1765000017.0, "request_time": 1e308, "status": 200}),
        json.dumps({"msec": -1.0, "request_time": 0.0, "status": 200}),
        json.dumps({"msec": 1765000017.0, "request_time": 0.001, "status": 200,
                    "upstream_header_time": "Infinity"}),
    ])
    assert bad == 4 and len(rows) == 1
    assert rows[0].upstream_header_time is None

    fpm, bad = p.parse_fpm_access([
        "2025-12-06T05:46:41+0000 a1 20 200 1e400 4096 20.62% GET /",
        "2025-12-06T05:46:41+0000 a1 20 200 48.5 " + "9" * 400 + " 20.62% GET /",
        "2025-12-06T05:46:41+0000 a1 20 200 48.5 4096 Infinity% GET /",
        "2025-12-06T05:46:41+0000 a1 20 200 48.5 -1 20.62% GET /",
    ])
    assert bad == 4 and not fpm

    jsonl, bad = p.parse_jsonl([
        '{"ts_ms": 1e400}',
        '{"ts_ms": Infinity}',
        '{"ts_ms": NaN}',
        '{"ts_ms": ' + "9" * 400 + "}",
        '{"ts_ms": 1765000005000}',
    ])
    assert bad == 4 and jsonl == [{"ts_ms": 1765000005000}]


def test_parsers_accept_crlf_lines():
    errors, bad = p.parse_nginx_error(
        ['2025/12/06 05:46:55 [error] 30#30: *41 upstream timed out, request: "GET / HTTP/1.1"\r\n'])
    assert bad == 0 and errors[0].message == 'upstream timed out, request: "GET / HTTP/1.1"'
    assert "\r" not in errors[0].line

    logs, bad = p.parse_fpm_log(["[06-Dec-2025 05:46:52] WARNING: reached pm.max_children\r\n"])
    assert bad == 0 and logs[0].message == "reached pm.max_children"

    traces, bad = p.parse_slowlog([
        "[06-Dec-2025 05:46:53]  [pool www] pid 25\r\n",
        "script_filename = /var/www/html/index.php\r\n",
        "[0x00007f5e2a213d00] curl_exec() /var/www/html/wp-includes/Curl.php:205\r\n",
    ])
    assert bad == 0 and traces[0].script == "/var/www/html/index.php"
    assert traces[0].frames[0].file.endswith("Curl.php") and "\r" not in traces[0].text

    access, bad = p.parse_fpm_access(
        ["2025-12-06T05:46:41+0000 a1 20 200 48.500 4096 20.62% GET /\r\n"])
    assert bad == 0 and access[0].uri == "/"


def test_invalid_calendar_dates_are_malformed():
    rows, bad = p.parse_nginx_error([
        "2025/02/30 00:00:00 [error] 1#1: x",
        "2025/12/06 24:00:00 [error] 1#1: x",
    ])
    assert bad == 2 and not rows

    logs, bad = p.parse_fpm_log([
        "[30-Feb-2025 00:00:00] WARNING: x",
        "[06-Dec-2025 99:99:99] WARNING: x",
    ])
    assert bad == 2 and not logs

    traces, bad = p.parse_slowlog(["[30-Feb-2025 00:00:00]  [pool www] pid 25"])
    assert bad == 1 and not traces


@settings(max_examples=300)
@given(LINES)
def test_parsers_never_raise_and_account_for_every_line(lines):
    for fn in (p.parse_nginx_access, p.parse_nginx_error, p.parse_fpm_log, p.parse_slowlog,
               p.parse_fpm_access, p.parse_jsonl):
        items, bad = fn(lines)
        assert bad >= 0
        assert len(items) + bad <= len(lines)


@given(st.lists(st.floats(min_value=0, max_value=1e6, allow_nan=False), min_size=1, max_size=200),
       st.floats(min_value=0, max_value=100))
def test_percentile_is_an_observed_value_and_monotonic(values, q):
    v = percentile(values, q)
    assert v in values
    assert percentile(values, 0) == min(values) and percentile(values, 100) == max(values)
    assert percentile(values, min(100, q + 5)) >= v


@given(st.lists(st.fixed_dictionaries({
    "msec": st.floats(min_value=1e9, max_value=2e9, allow_nan=False),
    "status": st.integers(min_value=100, max_value=599),
    "request_time": st.floats(min_value=0, max_value=120, allow_nan=False),
    "upstream_response_time": st.one_of(st.just("-"), st.floats(min_value=0, max_value=60).map(lambda f: f"{f:.3f}")),
}), max_size=20))
def test_nginx_access_roundtrip(records):
    rows, bad = p.parse_nginx_access([json.dumps(r) for r in records])
    assert bad == 0 and len(rows) == len(records)
    for row, rec in zip(rows, records, strict=True):
        assert row.status == rec["status"] and row.start_ms <= row.end_ms
