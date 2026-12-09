#!/usr/bin/env python3
"""Build the static walkthrough from lab evidence (stdlib only).

Usage: build.py --evidence evidence --out _site [--expect-sha SHA]
Refuses to build when evidence is missing or comes from a different commit.
"""
import argparse
import csv
import html
import json
import re
import shutil
import sys
from pathlib import Path
from string import Template

HERE = Path(__file__).resolve().parent
TIMEOUT_S = 5.0  # nginx fastcgi_read_timeout in lab/nginx/default.conf
REPO_URL = "https://github.com/iammehedi1/wp-incident-lab"
STATUS_TEXT = {"200": " OK", "504": " Gateway Timeout", "000": " no response"}


def fail(msg):
    sys.exit(f"build.py: {msg}")


def read_tsv(path):
    if not path.is_file():
        fail(f"missing evidence file {path}")
    with path.open(newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def read_kv(path):
    if not path.is_file():
        fail(f"missing evidence file {path}")
    return dict(line.split("\t", 1) for line in path.read_text().splitlines() if "\t" in line)


def esc(s):
    return html.escape(str(s), quote=True)


def count(rows, status):
    return sum(1 for r in rows if r["status"] == status)


def status_cell(code):
    kind = {"200": "ok", "504": "fail"}.get(code, "warn")
    # The reason phrase is hidden on narrow screens so the timing column stays in view.
    return (f'<span class="status status-{kind}">{esc(code)}'
            f'<span class="reason">{esc(STATUS_TEXT.get(code, ""))}</span></span>')


def request_table(rows, caption):
    scale = max([TIMEOUT_S + 1] + [float(r["total_s"]) for r in rows])
    body = []
    for r in rows:
        total = float(r["total_s"])
        kind = {"200": "ok", "504": "fail"}.get(r["status"], "warn")
        body.append(
            "<tr>"
            f'<th scope="row">{esc(r["label"])}</th>'
            f'<td><code>{esc(r["path"])}</code></td>'
            f"<td>{status_cell(r['status'])}</td>"
            f'<td class="num">{total:.2f} s</td>'
            f'<td class="bar-cell" aria-hidden="true"><span class="bar bar-{kind}" '
            f'style="--w:{total / scale * 100:.1f}%"></span>'
            f'<span class="wall" style="--x:{TIMEOUT_S / scale:.3f}"></span></td>'
            "</tr>"
        )
    return (
        '<div class="table-wrap" role="region" tabindex="0" aria-label="' + esc(caption) + '">'
        f"<table><caption>{esc(caption)}</caption>"
        '<thead><tr><th scope="col">Request</th><th scope="col">Path</th><th scope="col">Result</th>'
        '<th scope="col" class="num">Time</th>'
        f'<th scope="col"><span class="visually-hidden">Timing bar, </span>vs {TIMEOUT_S:.0f} s timeout</th>'
        "</tr></thead><tbody>" + "".join(body) + "</tbody></table></div>"
    )


HIGHLIGHT = ("upstream timed out", "server reached pm.max_children", "status=504")


def log_block(lines, label):
    out = []
    for line in lines:
        text = esc(line)
        for phrase in HIGHLIGHT:  # whole-token match, so upstream_status=504 stays plain
            text = re.sub(r"(?<![\w])" + re.escape(esc(phrase)), lambda m: f"<mark>{m.group(0)}</mark>", text)
        out.append(text)
    body = "\n".join(out) if out else "(no matching lines in this run)"
    return f'<pre class="log" tabindex="0" aria-label="{esc(label)}"><code>{body}</code></pre>'


def load_run(d):
    run = {
        "name": d.name,
        "baseline": read_tsv(d / "baseline.tsv"),
        "failure": read_tsv(d / "failure.tsv"),
        "recovery": read_tsv(d / "recovery.tsv"),
        "fix": read_kv(d / "fix.tsv"),
        "decisive": (d / "decisive-failure.log").read_text().splitlines()
        if (d / "decisive-failure.log").is_file() else fail(f"missing {d}/decisive-failure.log"),
        "seed": (d / "seed.txt").read_text() if (d / "seed.txt").is_file() else "",
    }
    if count(run["failure"], "504") < 1:
        fail(f"{d.name}: failure evidence has no 504; refusing to publish")
    if count(run["recovery"], "200") != len(run["recovery"]):
        fail(f"{d.name}: recovery evidence is not all 200; refusing to publish")
    return run


def build(evidence, out, expect_sha=None):
    evidence, out = Path(evidence), Path(out)
    meta_path = evidence / "meta.json"
    if not meta_path.is_file():
        fail(f"missing {meta_path}")
    meta = json.loads(meta_path.read_text())
    if expect_sha and meta.get("sha") != expect_sha:
        fail(f"evidence is from {meta.get('sha')}, expected {expect_sha}")
    run_dirs = sorted(p for p in evidence.glob("run-*") if p.is_dir())
    if not run_dirs:
        fail(f"no run-* folders in {evidence}")
    runs = [load_run(d) for d in run_dirs]
    r1 = runs[0]

    summary_rows = "".join(
        "<tr>"
        f'<th scope="row">{esc(r["name"])}</th>'
        f'<td class="num">{count(r["baseline"], "200")}/{len(r["baseline"])}</td>'
        f'<td class="num">{count(r["failure"], "504")}/{len(r["failure"])}</td>'
        f'<td class="num">{count(r["recovery"], "200")}/{len(r["recovery"])}</td>'
        f'<td class="num">{esc(r["fix"].get("max_children_before"))} to {esc(r["fix"].get("max_children_after"))}</td>'
        "</tr>"
        for r in runs
    )

    nginx_lines = [l for l in r1["decisive"] if "upstream timed out" in l or "status=504" in l][:6]
    fpm_lines = [l for l in r1["decisive"] if "max_children" in l][:2]

    fix = r1["fix"]
    rss_kb = int(fix["worker_peak_rss_kb"])
    sha = meta.get("sha", "local")
    def file_item(f):
        rel = f.relative_to(evidence).as_posix()
        return (f'<li><a href="evidence/{esc(rel)}"><code>{esc(f.name)}</code></a> '
                f'<span class="muted">{f.stat().st_size:,} bytes</span></li>')

    groups = [("Run metadata", sorted(p for p in evidence.iterdir() if p.is_file()))]
    groups += [(d.name, sorted(p for p in d.rglob("*") if p.is_file())) for d in run_dirs]
    files = [
        f'<div class="file-group"><h3>{esc(name)}</h3><ul class="files">{"".join(map(file_item, fs))}</ul></div>'
        for name, fs in groups if fs
    ]

    run_link = (
        f'<a href="{esc(meta["run_url"])}">CI run {esc(meta.get("run_id"))}</a>'
        if meta.get("run_url") else "a local run (no CI run URL)"
    )
    commit_link = (
        f'<a href="{REPO_URL}/commit/{esc(sha)}"><code>{esc(sha[:7])}</code></a>'
        if sha != "local" else "<code>local</code>"
    )
    second = runs[1] if len(runs) > 1 else None
    values = {
        "commit_link": commit_link,
        "run_link": run_link,
        "generated_at": esc(meta.get("generated_at", "")),
        "generated_human": esc(meta.get("generated_at", "").replace("T", " ").replace("Z", " UTC")),
        "runner": esc(meta.get("runner", "")),
        "run_count": str(len(runs)),
        "summary_rows": summary_rows,
        "baseline_table": request_table(r1["baseline"], f"Baseline, {r1['name']}: one request at a time"),
        "failure_table": request_table(r1["failure"], f"Failure, {r1['name']}: burst against max_children=1"),
        "recovery_table": request_table(
            r1["recovery"], f"Recovery, {r1['name']}: same burst against max_children={fix['max_children_after']}"
        ),
        "fail_504": str(count(r1["failure"], "504")),
        "fail_total": str(len(r1["failure"])),
        "nginx_log": log_block(nginx_lines, "nginx log lines from the failure"),
        "fpm_log": log_block(fpm_lines, "php-fpm log lines from the failure"),
        "rss_kb": f"{rss_kb:,}",
        "rss_mb": f"{rss_kb / 1024:.1f}",
        "budget_mb": esc(fix["memory_budget_mb"]),
        "cap": esc(fix["cap"]),
        "before": esc(fix["max_children_before"]),
        "after": esc(fix["max_children_after"]),
        "second_run": (
            f"{esc(second['name'])} started from an empty database "
            f"({'fresh install' if 'fresh_install=yes' in second['seed'] else 'not a fresh install'}), "
            f"reproduced {count(second['failure'], '504')} of {len(second['failure'])} 504s, "
            f"and recovered {count(second['recovery'], '200')} of {len(second['recovery'])}."
        ) if second else "Only one run was recorded.",
        "evidence_files": "".join(files),
    }

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    page = Template((HERE / "index.template.html").read_text()).substitute(values)
    (out / "index.html").write_text(page)
    shutil.copy(HERE / "style.css", out / "style.css")
    shutil.copytree(HERE / "fonts", out / "fonts")
    shutil.copytree(evidence, out / "evidence")
    return out / "index.html"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--evidence", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--expect-sha")
    a = ap.parse_args()
    print(f"built {build(a.evidence, a.out, a.expect_sha)}")
