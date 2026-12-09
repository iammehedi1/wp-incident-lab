#!/usr/bin/env python3
"""Self-check for build.py using a tiny synthetic evidence folder (not lab results)."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402

H = "label\tpath\tstatus\tttfb_s\ttotal_s\n"


def make_evidence(root, recovery_status="200"):
    root.mkdir(parents=True)
    (root / "meta.json").write_text(json.dumps({"sha": "abc1234def", "run_id": "1", "run_url": "https://example.test/run/1"}))
    for name in ("run-1", "run-2"):
        d = root / name
        d.mkdir(parents=True)
        (d / "baseline.tsv").write_text(H + "home\t/\t200\t0.1\t0.1\n")
        (d / "failure.tsv").write_text(H + "slow-1\t/?lab-slow=3\t200\t3.1\t3.1\nvisitor\t/\t504\t5.0\t5.0\n")
        (d / "recovery.tsv").write_text(H + f"slow-1\t/?lab-slow=3\t{recovery_status}\t3.1\t3.1\n")
        (d / "fix.tsv").write_text("worker_peak_rss_kb\t40960\nmemory_budget_mb\t256\ncap\t8\nmax_children_before\t1\nmax_children_after\t6\n")
        (d / "decisive-failure.log").write_text(
            '2026/01/01 [error] upstream timed out <script>x</script> "GET /?lab-slow=3"\n'
            '"GET /" status=504 upstream_status=504\n'
            "WARNING: [pool www] server reached pm.max_children setting (1), consider raising it\n")
        (d / "seed.txt").write_text("fresh_install=yes\n")


with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    make_evidence(t / "ev")
    page = build.build(t / "ev", t / "out", expect_sha="abc1234def").read_text()
    assert '504<span class="reason"> Gateway Timeout' in page and '200<span class="reason"> OK' in page
    assert "<script>x</script>" not in page and "&lt;script&gt;" in page, "log lines must be escaped"
    assert "<mark>upstream timed out</mark>" in page
    assert "<mark>status=504</mark> upstream_status=504" in page, "only the status token is highlighted"
    assert "1 to 6" in page and "fresh install" in page
    assert "$" not in page.split("<body>")[1].replace("$(", ""), "unfilled template placeholder"
    assert (t / "out/evidence/run-1/failure.tsv").is_file() and "evidence/run-2/fix.tsv" in page and (t / "out/style.css").is_file()

    # Wrong commit and failed recovery must both refuse to build.
    cmd = [sys.executable, str(HERE / "build.py"), "--evidence", str(t / "ev"), "--out", str(t / "o2")]
    assert subprocess.run(cmd + ["--expect-sha", "other"], capture_output=True).returncode != 0
    make_evidence(t / "bad", recovery_status="504")
    assert subprocess.run([sys.executable, str(HERE / "build.py"), "--evidence", str(t / "bad"), "--out", str(t / "o3")],
                          capture_output=True).returncode != 0
print("test_build: ok")
