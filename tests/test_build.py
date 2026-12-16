"""Tests for the static site builder: placeholders, escaping and numeric formatting."""

import importlib.util
import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

from labtools.analyze import check_expectations, load, summarize

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FIX = HERE / "fixtures" / "mini"

_SPEC = importlib.util.spec_from_file_location("lab_site_build", ROOT / "site" / "build.py")
assert _SPEC is not None and _SPEC.loader is not None
build: Any = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build)


def make_evidence(tmp_path: Path, scenario: str = "autoload-bloat",
                  run_url: str = "https://github.com/example/example/actions/runs/1") -> Path:
    evidence = tmp_path / "evidence"
    d = evidence / scenario
    shutil.copytree(FIX, d)
    (d / "fix.tsv").write_text(
        (d / "fix.tsv").read_text()
        + "memory_budget_mb\t512\nautoload_bytes_baseline\t1000\n"
        + "autoload_bytes_incident\t16777216\nautoload_bytes_after_fix\t9000\n")
    for cid, _label in build.CHECKS:
        (d / "checks" / f"{cid}.txt").write_text(
            f"# check: {cid}\n# where: host\n# command: echo\n# at_ms: 1765000016000\n"
            "# took_ms: 1\n# ---\noutput\n")
    summary = summarize(load(d))
    summary["expectations"] = check_expectations(
        summary, [{"metric": "phases.baseline.requests", "op": ">=", "value": 1, "why": "test"}])
    (d / "summary.json").write_text(json.dumps(summary))
    (evidence / "meta.json").write_text(json.dumps({
        "sha": "abc1234", "run_id": "1", "run_url": run_url,
        "generated_at": "2025-12-06T05:46:00Z", "scenarios": [scenario], "failed": [],
    }))
    return evidence


def test_meta_description_renders_placeholders(tmp_path):
    evidence = make_evidence(tmp_path)
    out = build.build(evidence, tmp_path / "site")
    html = (out.parent / "scenario" / "autoload-bloat" / "index.html").read_text()
    description = re.search(r'<meta name="description" content="([^"]*)"', html)
    assert description is not None
    assert "{{" not in html
    assert "16.0 MB" in description.group(1)
    index_html = out.read_text()
    assert "Five incidents" not in index_html and "Five production failures" not in index_html


def test_build_does_not_link_unsafe_run_url(tmp_path):
    evidence = make_evidence(tmp_path, run_url="javascript:alert(1)")
    out = build.build(evidence, tmp_path / "site")
    html = (out.parent / "scenario" / "autoload-bloat" / "index.html").read_text()
    assert 'href="javascript:' not in html


def test_script_json_escapes_script_breaks():
    encoded = build.script_json({"answer": "</script><script>alert(1)</script>"})
    assert "</script>" not in encoded and "<" not in encoded
    assert json.loads(encoded) == {"answer": "</script><script>alert(1)</script>"}


def test_fmt_rejects_non_numeric_with_build_error():
    with pytest.raises(build.BuildError):
        build.fmt("not-a-number", "int")
