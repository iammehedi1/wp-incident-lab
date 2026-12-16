"""Golden test: the synthetic fixture must keep producing the same summary and timeline."""

import json
import os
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


def test_cli_exit_codes(tmp_path, capsys):
    assert main(["analyze", str(FIX)]) == 0
    assert main(["analyze", str(FIX), "--expect", str(FIX / "expect.json")]) == 1
    assert main(["analyze", str(tmp_path)]) == 2
    out = tmp_path / "s.json"
    main(["analyze", str(FIX), "--write", str(out), "--json"])
    assert json.loads(out.read_text())["scenario"] == "mini"
    assert main(["report", str(tmp_path)]) == 2
