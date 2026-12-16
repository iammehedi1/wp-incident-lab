"""Golden test: the synthetic fixture must keep producing the same summary and timeline."""

import json
import os
import shutil
from pathlib import Path

import pytest

from labtools.analyze import EvidenceError, check_expectations, load, summarize
from labtools.cli import main
from labtools.timeline import build_timeline

FIX = Path(__file__).parent / "fixtures" / "mini"
GOLDEN = Path(__file__).parent / "fixtures" / "mini.summary.json"


def test_summary_matches_golden():
    summary = summarize(load(FIX))
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(summary, indent=1) + "\n")
    assert summary == json.loads(GOLDEN.read_text())


def test_key_numbers():
    s = summarize(load(FIX))
    inc = s["phases"]["incident"]
    assert inc["status"] == {"200": 1, "502": 1, "504": 1} and inc["errors_5xx"] == 2
    assert inc["fpm"]["max_listen_queue"] == 21 and inc["fpm"]["max_children_reached"] == 1
    assert inc["db"]["max_lock_waits"] == 3
    assert s["phases"]["verify"]["fpm"]["unreachable_samples"] == 0
    assert s["slowlog"]["plugins"] == {"lab-partner-rates": 1, "lab-slow-endpoint": 1}
    assert s["signatures"]["php_memory_exhausted"]["by_phase"] == {"incident": 1}
    # the /fpm-status request has no phase header and stays out of every phase
    assert sum(s["phases"][ph]["requests"] for ph in ("baseline", "incident", "verify")) == 6


def test_expectations_ref_factor_and_default():
    s = summarize(load(FIX))
    res = check_expectations(s, json.loads((FIX / "expect.json").read_text()))
    assert [r["ok"] for r in res] == [True, True, False]
    with pytest.raises(ValueError):
        check_expectations(s, [{"metric": "x", "op": "~", "value": 1}])


def test_missing_metric_fails_without_default():
    s = summarize(load(FIX))
    assert check_expectations(s, [{"metric": "nope.nothing", "op": "==", "value": 0}])[0]["ok"] is False


def test_timeline_queue_wait_only_for_answered_requests():
    t = build_timeline(load(FIX))
    req = t["requests"]
    for status, wait in zip(req["status"], req["php_wait_ms"], strict=True):
        if status >= 500:
            assert wait is None
    assert t["checks"]["fpm-log"]["where"] == "php"
    assert [p["name"] for p in t["phases"]] == ["baseline", "incident", "verify"]


def test_missing_phases_is_an_input_error(tmp_path):
    (tmp_path / "phases.tsv").write_text("phase\tevent\tts_ms\nbaseline\tstart\t1\n")
    with pytest.raises(EvidenceError):
        load(tmp_path)


def test_missing_phase_column_and_huge_phase_timestamps_are_input_errors(tmp_path):
    (tmp_path / "phases.tsv").write_text("event\tts_ms\nstart\t1\n")
    with pytest.raises(EvidenceError):
        load(tmp_path)
    assert main(["analyze", str(tmp_path)]) == 2

    huge = "9" * 400
    rows = ["phase\tevent\tts_ms"]
    for phase in ("baseline", "incident", "verify"):
        rows += [f"{phase}\tstart\t{huge}", f"{phase}\tend\t{huge}"]
    (tmp_path / "phases.tsv").write_text("\n".join(rows) + "\n")
    with pytest.raises(EvidenceError):
        load(tmp_path)


def test_malformed_samples_events_and_k6_do_not_crash(tmp_path):
    root = tmp_path / "mini"
    shutil.copytree(FIX, root)
    (root / "events.tsv").write_text(
        "ts_ms\tkind\tdetail\n\u00b2\tx\ty\n1765000011000\ttrigger\tfull\n")
    (root / "samples-fpm.jsonl").write_text(
        '{"ts_ms":1765000015000,"fpm":{"listen queue":NaN,"active processes":Infinity,'
        '"idle processes":2,"total processes":"x","max children reached":"1e400"}}\n'
        '{"ts_ms":1765000016000,"fpm":{"listen queue":21,"active processes":3,'
        '"idle processes":0,"total processes":3,"max children reached":2}}\n')
    (root / "samples-db.jsonl").write_text(
        '{"ts_ms":1765000015000,"queries":"x","lock_waits":NaN,"oldest_trx_s":Infinity}\n'
        '{"ts_ms":1765000016000,"queries":4,"lock_waits":3,"oldest_trx_s":4}\n')
    (root / "k6" / "k6-baseline.json").write_text("[]")
    (root / "k6" / "k6-incident.json").write_text(json.dumps({
        "metrics": {
            "http_req_duration": {"values": {"med": "x", "p(95)": float("nan")}},
            "http_reqs": {"values": {"count": float("inf")}},
            "http_req_failed": 5,
        },
    }))
    ev = load(root)
    summary = summarize(ev)
    assert [e["ts_ms"] for e in summary["events"]] == [1765000011000]
    assert summary["phases"]["incident"]["fpm"]["max_listen_queue"] == 21
    assert summary["phases"]["incident"]["db"]["max_lock_waits"] == 3
    assert summary["malformed_lines"]["k6/k6-baseline.json"] == 1
    assert "k6" not in summary["phases"]["baseline"]
    incident_k6 = summary["phases"]["incident"]["k6"]
    assert incident_k6["requests"] is None and incident_k6["p50_ms"] is None
    assert incident_k6["failed_rate"] is None and incident_k6["max_vus"] is None
    timeline = build_timeline(ev)
    json.dumps(timeline, allow_nan=False)
    assert len(timeline["events"]) == 1


def test_out_of_order_log_lines_use_true_first_and_last_timestamp(tmp_path):
    root = tmp_path / "mini"
    shutil.copytree(FIX, root)
    early = '2025/12/06 05:46:55 [error] 1#1: *1 upstream timed out, request: "GET /early HTTP/1.1"'
    late = '2025/12/06 05:46:57 [error] 1#1: *2 upstream timed out, request: "GET /late HTTP/1.1"'
    (root / "logs" / "nginx-error.log").write_text(late + "\n" + early + "\n")
    sig = summarize(load(root))["signatures"]["nginx_upstream_timeout"]
    assert sig["count"] == 2
    assert sig["first_ms"] == 1765000015000 and sig["last_ms"] == 1765000017000
    assert sig["first_line"] == early


def test_report_without_expectations_is_not_marked_pass(tmp_path, capsys):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "summary.json").write_text(json.dumps({
        "scenario": "x",
        "phases": {
            "incident": {"errors_5xx": 0, "requests": 1, "p95_ms": 1},
            "verify": {"errors_5xx": 0, "requests": 1, "p95_ms": 1},
        },
    }))
    assert main(["report", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "| pass |" not in out and "FAIL" in out


def test_cli_input_errors_return_exit_2(tmp_path):
    bad_expect = tmp_path / "expect.json"
    bad_expect.write_text('[{"metric": "x"}]')
    assert main(["analyze", str(FIX), "--expect", str(bad_expect)]) == 2

    bad_root = tmp_path / "evidence"
    (bad_root / "bad").mkdir(parents=True)
    (bad_root / "bad" / "summary.json").write_text('{"scenario": "bad"}')
    assert main(["report", str(bad_root)]) == 2


def test_cli_exit_codes(tmp_path, capsys):
    assert main(["analyze", str(FIX)]) == 0
    assert main(["analyze", str(FIX), "--expect", str(FIX / "expect.json")]) == 1
    assert main(["analyze", str(tmp_path)]) == 2
    out = tmp_path / "s.json"
    main(["analyze", str(FIX), "--write", str(out), "--json"])
    assert json.loads(out.read_text())["scenario"] == "mini"
    assert main(["report", str(tmp_path)]) == 2
