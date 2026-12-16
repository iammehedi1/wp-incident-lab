#!/usr/bin/env python3
"""Build the incident console (GitHub Pages) from one CI run's evidence. Stdlib only.

Usage: build.py --evidence evidence --out _site [--expect-sha SHA]

Refuses to build when the evidence is missing, comes from another commit, or any scenario
missed its expect.json. Every number on the pages is read from the evidence or computed from it;
authored text in scenarios/<name>/console.json reaches numbers only through {{path:format}}
placeholders, and an unresolved placeholder fails the build.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from labtools.analyze import load  # noqa: E402
from labtools.timeline import build_timeline  # noqa: E402

REPO_URL = "https://github.com/iammehedi1/wp-incident-lab"
ORDER = ["fpm-saturation", "innodb-lock-wait", "slow-external-http", "php-memory-exhaustion", "autoload-bloat"]

# The diagnosis checks every scenario runs mid-incident (scripts/lab.sh run_checks), in menu order.
CHECKS: list[tuple[str, str]] = [
    ("http-probe", "Request the home page"),
    ("nginx-error-log", "nginx error log"),
    ("nginx-access-status", "nginx status codes and failing URIs"),
    ("fpm-status", "PHP-FPM status page"),
    ("fpm-log", "PHP-FPM log"),
    ("fpm-slowlog", "PHP-FPM slowlog"),
    ("fpm-access-top", "Slowest and largest PHP requests"),
    ("mysql-processlist", "MariaDB processlist"),
    ("innodb-lock-waits", "InnoDB lock waits"),
    ("innodb-status", "InnoDB status: transactions"),
    ("mysql-slow-log", "MariaDB slow query log"),
    ("wp-autoload", "Autoloaded options size"),
    ("wp-plugins", "Active plugins"),
    ("docker-stats", "Container CPU and memory"),
]
VERDICTS = {
    "decisive": "Decisive",
    "supports": "Supports the cause",
    "rules-out": "Rules something out",
    "noise": "Nothing here",
}


ARIA_CURRENT = ' aria-current="page"'
NUM_CLASS = ' class="num"'


class BuildError(Exception):
    pass


def esc(s: object) -> str:
    return html.escape(str(s), quote=True)


# ---------------------------------------------------------------- number formatting and templates

def _get(data: Any, path: str) -> Any:
    cur = data
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def fmt(value: Any, kind: str) -> str:
    if value is None:
        raise BuildError("value missing")
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError) as e:
        raise BuildError(f"value {value!r} is not a number") from e
    if kind == "int":
        return f"{round(v):,}"
    if kind == "ms":
        return f"{round(v):,} ms"
    if kind == "s":
        return f"{v / 1000:,.1f} s"
    if kind == "mb":  # from KB
        return f"{v / 1024:,.1f} MB"
    if kind == "bmb":  # from bytes
        return f"{v / 1048576:,.1f} MB"
    if kind == "pct":
        return f"{v * 100:,.1f}%"
    if kind == "x":
        return f"{v:,.1f}x"
    if kind == "num":
        return f"{v:,.2f}".rstrip("0").rstrip(".")
    raise BuildError(f"unknown format {kind!r}")


_PLACEHOLDER = re.compile(r"\{\{([\w.\-]+)(?::(\w+))?\}\}")


def render_plain(text: str, ctx: dict[str, Any], where: str) -> str:
    """Fill {{path:format}} placeholders without HTML escaping (for attributes/titles)."""

    def sub(m: re.Match[str]) -> str:
        val = _get(ctx, m.group(1))
        if val is None:
            raise BuildError(f"{where}: placeholder {m.group(0)} has no value in the evidence")
        return fmt(val, m.group(2) or "num") if isinstance(val, (int, float)) else str(val)

    return _PLACEHOLDER.sub(sub, text)


def render_text(text: str, ctx: dict[str, Any], where: str) -> str:
    """Escape authored text, then fill {{path:format}} placeholders from the summary."""

    def sub(m: re.Match[str]) -> str:
        val = _get(ctx, m.group(1))
        if val is None:
            raise BuildError(f"{where}: placeholder {m.group(0)} has no value in the evidence")
        return esc(fmt(val, m.group(2) or "num") if isinstance(val, (int, float)) else val)

    out = _PLACEHOLDER.sub(sub, esc(text).replace("&#x27;", "'"))
    # `code` spans in authored text
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", out)


def safe_url(url: object) -> str | None:
    text = str(url)
    return text if re.match(r"(?i)^https?://", text) else None


def script_json(data: Any) -> str:
    return json.dumps(data).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


# ---------------------------------------------------------------- shared page parts

ICON = (
    '<svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true" focusable="false">'
    '<rect x="0.5" y="0.5" width="21" height="21" rx="4" fill="none" stroke="#b89cff"/>'
    '<path d="M2 13h4l2-7 3 11 2-6 1.5 2H20" fill="none" stroke="#f3f4f6" stroke-width="1.75" '
    'stroke-linejoin="round" stroke-linecap="round"/></svg>'
)


def page(title: str, description: str, prefix: str, current: str, scenarios: list[dict[str, Any]],
         meta: dict[str, Any], body: str, scripts: str = "") -> str:
    nav = "".join(
        f'<li><a href="{prefix}scenario/{esc(s["name"])}/"'
        f'{ARIA_CURRENT if s["name"] == current else ""}>{esc(s["console"]["nav"])}</a></li>'
        for s in scenarios
    )
    sha = str(meta.get("sha", "local"))
    commit = (f'<a href="{REPO_URL}/commit/{esc(sha)}">commit <code>{esc(sha[:7])}</code></a>'
              if sha != "local" else "local build")
    run_url = safe_url(meta["run_url"]) if meta.get("run_url") else None
    run = (f'<a href="{esc(run_url)}">CI run {esc(meta.get("run_id"))}</a>'
           if run_url else "no CI run")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<meta name="color-scheme" content="light">
<link rel="preload" href="{prefix}fonts/atkinson-hyperlegible-next-latin.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="{prefix}style.css">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 22 22'%3E%3Crect width='22' height='22' rx='4' fill='%2315171c'/%3E%3Cpath d='M2 13h4l2-7 3 11 2-6 1.5 2H20' fill='none' stroke='%23fff' stroke-width='2'/%3E%3C/svg%3E">
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="shell">
  <div class="shell-inner">
    <a class="brand" href="{prefix}">{ICON}<span>WordPress Incident Lab</span></a>
    <nav aria-label="Scenarios"><ul class="tabs-nav">{nav}</ul></nav>
    <p class="prov"><span>Evidence from {commit}</span><span>{run}</span>
      <span><time datetime="{esc(meta.get("generated_at", ""))}">{esc(str(meta.get("generated_at", "")).replace("T", " ").replace("Z", " UTC"))}</time></span></p>
  </div>
</header>
<main id="main" tabindex="-1">
{body}
</main>
<footer><div class="inner">
  <span>Lab results from a shared GitHub Actions runner. The site, posts, plugins and traffic are synthetic.</span>
  <a href="{REPO_URL}">Source and README</a>
  <a href="{REPO_URL}/blob/main/docs/release-notes.md">Release notes</a>
</div></footer>
{scripts}
</body>
</html>
"""


def table(caption: str, head: list[str], rows: list[list[str]], num_cols: set[int] | None = None,
          row_header: bool = True) -> str:
    num_cols = num_cols or set()
    th = "".join(f'<th scope="col"{NUM_CLASS if i in num_cols else ""}>{h}</th>' for i, h in enumerate(head))
    body = []
    for r in rows:
        cells = []
        for i, c in enumerate(r):
            cls = ' class="num"' if i in num_cols else ""
            if i == 0 and row_header:
                cells.append(f'<th scope="row">{c}</th>')
            else:
                cells.append(f"<td{cls}>{c}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (f'<div class="table-wrap" role="region" tabindex="0" aria-label="{esc(re.sub("<[^>]+>", "", caption))}">'
            f"<table><caption>{caption}</caption><thead><tr>{th}</tr></thead><tbody>{''.join(body)}</tbody></table></div>")


def n(v: Any, kind: str = "num") -> str:
    return "–" if v is None else fmt(v, kind)


# ---------------------------------------------------------------- scenario page

def status_text(status: dict[str, int]) -> str:
    return ", ".join(f"{k}: {v:,}" for k, v in sorted(status.items())) or "–"


def scenario_body(s: dict[str, Any]) -> str:
    c, summ, name = s["console"], s["summary"], s["name"]
    ctx = s["ctx"]
    ph = summ["phases"]
    inc, ver, base = ph["incident"], ph["verify"], ph["baseline"]
    where = f"scenarios/{name}/console.json"

    def t(text: str) -> str:
        return render_text(text, ctx, where)

    figures = f"""
    <dl class="figures">
      <div class="figure"><dt>Errors during the incident</dt><dd class="{"fail-text" if inc["errors_5xx"] else ""}">{inc["errors_5xx"]:,} of {inc["requests"]:,}<small>{esc(status_text(inc["status"]))}</small></dd></div>
      <div class="figure"><dt>p95 response, incident</dt><dd>{n(inc["p95_ms"], "ms")}<small>baseline {n(base["p95_ms"], "ms")}</small></dd></div>
      <div class="figure"><dt>p95 after the fix, same load</dt><dd class="ok-text">{n(ver["p95_ms"], "ms")}<small>{ver["errors_5xx"]:,} errors in {ver["requests"]:,} requests</small></dd></div>
      <div class="figure"><dt>Decisive signal</dt><dd><small>{t(c["decisive"])}</small></dd></div>
    </dl>"""

    events = "".join(
        f'<li><button type="button" data-t="{e["t"]}"><span class="num">{i}</span>'
        f'<span class="t">t={e["t"]:.1f} s</span><span><span class="kind">{esc(e["kind"].capitalize())}</span> {esc(e["detail"])}</span></button></li>'
        for i, e in enumerate(s["timeline"]["events"], start=1)
    )

    # Diagnose: every check's real output, in menu order.
    check_items, outputs = [], []
    for cid, label in CHECKS:
        chk = s["timeline"]["checks"].get(cid)
        note = c["checks"].get(cid)
        if chk is None or note is None:
            raise BuildError(f"{name}: check {cid} missing from evidence or console.json")
        v = note["verdict"]
        if v not in VERDICTS:
            raise BuildError(f"{where}: unknown verdict {v!r} for {cid}")
        check_items.append(
            f'<li><button type="button" data-check="{cid}" aria-pressed="false" aria-controls="out-{cid}">'
            f'<span>{esc(label)}<br><span class="where">{esc(chk["where"])}</span></span>'
            f'<span class="seen" hidden>seen</span></button></li>')
        outputs.append(f"""
        <section class="output" id="out-{cid}" aria-labelledby="out-{cid}-h">
          <div class="output-head">
            <h3 id="out-{cid}-h">{esc(label)}</h3>
            <span class="cmd">[{esc(chk["where"])}] {esc(chk["command"])}</span>
            <span class="note">Ran at t={chk["t"]:.1f} s, during the incident load; took {chk["took_ms"]:,} ms.</span>
          </div>
          <pre tabindex="0" aria-label="Output of {esc(label)}"><code>{esc(chk["output"])}</code></pre>
          <div class="reading">
            <span class="verdict verdict-{v}">{VERDICTS[v]}</span>
            <p>{t(note["note"])}</p>
          </div>
        </section>""")

    q = c["question"]
    options = "".join(
        f'<label class="radio"><input type="radio" name="cause" value="{esc(o["id"])}"><span>{t(o["text"])}</span></label>'
        for o in q["options"])
    runbook = "".join(
        f'<li><div><h3>{t(step["title"])}</h3><p>{t(step["text"])}</p>'
        + (f'<pre tabindex="0"><code>{esc(step["cmd"])}</code></pre>' if step.get("cmd") else "")
        + "</div></li>"
        for step in c["runbook"])

    phase_rows = []
    for pname in ("baseline", "incident", "verify"):
        p = ph[pname]
        phase_rows.append([
            esc(pname), n(p["requests"], "int"), n(p["rate_rps"]), esc(status_text(p["status"])),
            n(p["p50_ms"], "ms"), n(p["p95_ms"], "ms"), n(p["p99_ms"], "ms"),
            n(p["fpm"]["max_active"], "int"), n(p["fpm"]["max_listen_queue"], "int"),
            n(p["db"]["max_lock_waits"], "int"), n(p["php"]["peak_mem_kb_p50"], "mb"),
        ])
    phases_table = table(
        "Per phase, from the nginx access log, PHP-FPM status samples, MariaDB samples and the FPM access log",
        ["Phase", "Requests", "req/s", "Status codes", "p50", "p95", "p99", "FPM busy max", "FPM queue max",
         "Lock waits max", "PHP memory p50"], phase_rows, num_cols={1, 2, 4, 5, 6, 7, 8, 9, 10})
    kind_rows = []
    for pname in ("incident", "verify"):
        for kind, kv in ph[pname]["by_kind"].items():
            pk = ph[pname]["php"]["by_kind"].get(kind, {})
            kind_rows.append([f"{esc(pname)}, {esc(kind)}", n(kv["requests"], "int"), esc(status_text(kv["status"])),
                              n(kv["p50_ms"], "ms"), n(kv["p95_ms"], "ms"), n(pk.get("duration_ms_p50"), "ms"),
                              n(pk.get("peak_mem_kb_max"), "mb")])
    kinds_table = table("By request kind, incident and after the fix",
                        ["Phase, kind", "Requests", "Status codes", "p50", "p95", "PHP time p50", "PHP memory max"],
                        kind_rows, num_cols={1, 3, 4, 5, 6})
    exp_rows = [[f'<code>{esc(r["metric"])}</code>', f'{esc(r["op"])} {esc(r["expected"])}',
                 esc(n(r["actual"]) if isinstance(r["actual"], (int, float)) else r["actual"]),
                 '<span class="pass">pass</span>' if r["ok"] else '<span class="failed">fail</span>', esc(r["why"])]
                for r in summ.get("expectations", [])]
    exp_table = table(f"Assertions from <code>scenarios/{esc(name)}/expect.json</code>, checked in CI",
                      ["Metric", "Expected", "Actual", "Result", "Why"], exp_rows, num_cols={2}, row_header=False)
    sig_rows = [[esc(v["label"]), n(v["count"], "int"), esc(", ".join(f"{k}: {x}" for k, x in v["by_phase"].items())),
                 f'<code>{esc(v["first_line"][:220])}</code>'] for v in summ["signatures"].values()]
    sig_table = table("Log signatures found in this run", ["Signature", "Lines", "By phase", "First line"],
                      sig_rows, num_cols={1}) if sig_rows else '<p class="note">No log signatures matched in this run.</p>'

    files = "".join(f'<li><a href="{esc(rel)}"><code>{esc(rel.split("/", 2)[-1])}</code></a>'
                    f'<span class="size">{size:,} bytes</span></li>' for rel, size in s["files"])
    versions = table("Software in this run (read from the containers)", ["Component", "Version"],
                     [[esc(k), f"<code>{esc(v)}</code>"] for k, v in summ["versions"].items()], row_header=True)

    story = "".join(f"<p>{t(p)}</p>" for p in c["story"])
    return f"""
<div class="summary">
  <div>
    <h1>{esc(c["title"])}</h1>
    <p class="lede">{t(c["verdict"])}</p>
  </div>
  {figures}
</div>

<section class="strip" aria-labelledby="strip-h">
  <div class="strip-head">
    <h2 id="strip-h" class="h3" style="font-size:var(--step-1)">Timeline, seconds since the baseline load started</h2>
    <ul class="legend" aria-label="Chart key">
      <li><span class="key key-ok"></span>request answered</li>
      <li><span class="key key-fail"></span>5xx</li>
      <li><span class="key key-timeout"></span>nginx timeout, 10 s</li>
      <li><span class="key key-line"></span>busy PHP workers</li>
      <li><span class="key key-queue"></span>queued for a worker</li>
      <li><span class="key key-you"></span>your cursor</li>
    </ul>
  </div>
  <div class="chart" id="chart" data-src="data.json" aria-describedby="chart-desc">
    <p class="note" id="chart-state">Loading the timeline from <code>data.json</code>.</p>
  </div>
  <p id="chart-desc" class="visually-hidden">Four lanes share one time axis: response time per request on a log scale,
    PHP-FPM busy workers and listen queue, InnoDB transactions waiting on a lock, and PHP peak memory per request.
    The phase table under Numbers carries the same values as text.</p>
  <div class="scrub">
    <label for="cursor">Cursor</label>
    <input type="range" id="cursor" min="0" max="{s["timeline"]["end_s"]}" step="0.5" value="0" disabled>
    <output id="cursor-out" for="cursor">t=0.0 s</output>
  </div>
  <dl class="readout" id="readout" aria-live="polite">
    <div><dt>Requests started here (±1 s)</dt><dd id="ro-req">–</dd></div>
    <div><dt>PHP-FPM busy / queued</dt><dd id="ro-fpm">–</dd></div>
    <div><dt>InnoDB lock waits / queries</dt><dd id="ro-db">–</dd></div>
    <div><dt>Phase</dt><dd id="ro-phase">–</dd></div>
  </dl>
  <ol class="events" aria-label="What the lab did, in order">{events}</ol>
</section>

<section class="work" aria-label="Work areas">
  <div role="tablist" aria-label="Work areas" id="tabs">
    <button role="tab" id="tab-diagnose" aria-controls="p-diagnose" aria-selected="true" type="button">Diagnose it</button>
    <button role="tab" id="tab-logs" aria-controls="p-logs" aria-selected="false" type="button" tabindex="-1">Logs at cursor</button>
    <button role="tab" id="tab-runbook" aria-controls="p-runbook" aria-selected="false" type="button" tabindex="-1">Runbook and fix</button>
    <button role="tab" id="tab-numbers" aria-controls="p-numbers" aria-selected="false" type="button" tabindex="-1">Numbers</button>
    <button role="tab" id="tab-evidence" aria-controls="p-evidence" aria-selected="false" type="button" tabindex="-1">Evidence files</button>
  </div>

  <div role="tabpanel" id="p-diagnose" aria-labelledby="tab-diagnose" tabindex="0">
    <p>{t(c["diagnose_intro"])} Each check below is what the lab ran at the time shown, while the incident load was running.
      Pick them in the order you would.</p>
    <div class="diag">
      <div>
        <ol class="checks" aria-label="Checks">{"".join(check_items)}</ol>
        <ol class="path" id="path" aria-label="Your path" hidden></ol>
      </div>
      <div id="outputs">
        <p class="note" id="diag-empty" hidden>Pick a check on the left. Its real output from this run appears here,
          with what an engineer reads in it.</p>
        {"".join(outputs)}
      </div>
    </div>
    <form class="answer" id="answer">
      <fieldset>
        <legend>{t(q["prompt"])}</legend>
        {options}
      </fieldset>
      <div class="actions"><button class="btn" type="submit">Check my answer</button>
        <span class="note" id="answer-hint">You can answer at any time; most engineers look at two or three checks first.</span></div>
      <div id="result" aria-live="polite"></div>
      <noscript><details><summary>Show the answer</summary><p>{t(q["explain"])}</p></details></noscript>
    </form>
    <template id="explain">{t(q["explain"])}</template>
    <script type="application/json" id="answer-key">{script_json({"answer": q["answer"]})}</script>
  </div>

  <div role="tabpanel" id="p-logs" aria-labelledby="tab-logs" tabindex="0">
    <p>Lines from the nginx error log, the PHP-FPM log and the slowlog, in time order. Move the cursor or pick an event
      to jump; lines within 1 s of the cursor are marked. Select a line to move the cursor to it.</p>
    <fieldset class="filters" id="log-filters">
      <legend>Sources</legend>
      <label class="check"><input type="checkbox" value="nginx-error.log" checked> nginx error log</label>
      <label class="check"><input type="checkbox" value="php-fpm.log" checked> PHP-FPM log</label>
      <label class="check"><input type="checkbox" value="php-fpm-slow.log" checked> slowlog (first frames)</label>
    </fieldset>
    <ol class="logs" id="logs" aria-label="Log lines"><li class="logs-empty">Log lines load with the timeline.</li></ol>
    <p class="note" id="logs-note"></p>
  </div>

  <div role="tabpanel" id="p-runbook" aria-labelledby="tab-runbook" tabindex="0">
    <div class="two-col">
      <div>
        <h2>Runbook</h2>
        <ol class="runbook" style="margin-top:1rem">{runbook}</ol>
      </div>
      <div>
        <h2>What happened</h2>
        <div style="margin-top:1rem">{story}</div>
      </div>
    </div>
  </div>

  <div role="tabpanel" id="p-numbers" aria-labelledby="tab-numbers" tabindex="0">
    {phases_table}
    <div style="margin-top:1.5rem">{kinds_table}</div>
    <div style="margin-top:1.5rem">{sig_table}</div>
    <div style="margin-top:1.5rem">{exp_table}</div>
  </div>

  <div role="tabpanel" id="p-evidence" aria-labelledby="tab-evidence" tabindex="0">
    <p>The raw files this page was built from. <code>summary.json</code> is what <code>python3 -m labtools analyze</code>
      computed from them in CI; <code>data.json</code> is the timeline this page draws.</p>
    <ul class="files" style="margin-top:1rem">{files}</ul>
    <div style="margin-top:1.5rem">{versions}</div>
  </div>
</section>
"""


# ---------------------------------------------------------------- index page

def index_body(scenarios: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    rows = []
    for s in scenarios:
        ph = s["summary"]["phases"]
        inc, ver = ph["incident"], ph["verify"]
        passed = all(r["ok"] for r in s["summary"].get("expectations", []))
        rows.append([
            f'<a href="scenario/{esc(s["name"])}/">{esc(s["console"]["title"])}</a>',
            f'<span class="sym">{render_text(s["console"]["symptom"], s["ctx"], s["name"])}</span>',
            render_text(s["console"]["decisive"], s["ctx"], s["name"]),
            f'<span class="{"fail-text" if inc["errors_5xx"] else ""}">{inc["errors_5xx"]:,}/{inc["requests"]:,}</span> 5xx<br>p95 {n(inc["p95_ms"], "ms")}',
            f'<span class="ok-text">{ver["errors_5xx"]:,}/{ver["requests"]:,}</span> 5xx<br>p95 {n(ver["p95_ms"], "ms")}',
            f'<span class="pass">{len(s["summary"]["expectations"])} of {len(s["summary"]["expectations"])}</span>' if passed
            else '<span class="failed">failed</span>',
        ])
    lib = table("Incidents reproduced in this CI run", ["Scenario", "What the visitor sees", "Decisive signal",
                "Incident", "After the fix, same load", "Assertions"], rows, row_header=True)
    versions = scenarios[0]["summary"]["versions"] if scenarios else {}
    vrows = [[esc(k), f"<code>{esc(v)}</code>"] for k, v in versions.items()]
    sha = str(meta.get("sha", "local"))
    return f"""
<div>
  <h1>WordPress incidents, reproduced on every commit</h1>
  <p class="lede">Production failures a WordPress host sees every week, each run on real containers in GitHub Actions:
    trigger, load, evidence captured mid-incident, the fix, and a second run of the same load to prove it.
    Every number and log line on these pages comes from CI run {esc(meta.get("run_id") or "local")} at commit
    <code>{esc(sha[:7])}</code>.</p>
</div>
<section class="section" aria-labelledby="lib-h">
  <h2 id="lib-h" class="visually-hidden">Scenario library</h2>
  {lib}
</section>
<section class="section two-col" aria-label="How it works">
  <div>
    <h2>How each scenario runs</h2>
    <ol class="steps">
      <li><strong>Up:</strong> nginx, PHP-FPM, MariaDB and WordPress in Docker Compose, from empty volumes.</li>
      <li><strong>Baseline:</strong> k6 sends an open-model load (fixed arrival rate) for 15 s.</li>
      <li><strong>Trigger:</strong> the scenario breaks one thing: traffic, a partner API, a lock, an import, an option.</li>
      <li><strong>Incident:</strong> the same load for 30 s; 14 diagnosis checks run in the middle of it.</li>
      <li><strong>Fix:</strong> a measured pool size, a patched plugin, a killed transaction, or an option change.</li>
      <li><strong>Verify:</strong> the incident load again, then <code>labtools analyze</code> checks <code>expect.json</code>.</li>
      <li><strong>Reset:</strong> containers and volumes removed; the next scenario starts clean.</li>
    </ol>
  </div>
  <div>
    <h2>Software in this run</h2>
    <div style="margin-top:0.75rem">{table("Read from the containers during the run", ["Component", "Version"], vrows)}</div>
  </div>
</section>
<section class="section" aria-labelledby="limits-h">
  <h2 id="limits-h">What the lab does not show</h2>
  <ul class="steps">
    <li>Timings come from one shared 4-vCPU runner; compare phases within a run, not across runs or with production.</li>
    <li>nginx waits 10 s for PHP instead of the usual 60 s, so incidents surface within a 30 s load window.</li>
    <li>Slow work is simulated where noted (a 2 s wait, a partner API that never answers); the WordPress code paths are real.</li>
    <li>No page cache or object cache runs in the lab, so every request reaches PHP.</li>
  </ul>
</section>
"""


# ---------------------------------------------------------------- build

def build(evidence: Path | str, out: Path | str, expect_sha: str | None = None) -> Path:
    evidence, out = Path(evidence), Path(out)
    meta_path = evidence / "meta.json"
    if not meta_path.is_file():
        raise BuildError(f"missing {meta_path}")
    meta = json.loads(meta_path.read_text())
    if expect_sha and meta.get("sha") != expect_sha:
        raise BuildError(f"evidence is from {meta.get('sha')}, expected {expect_sha}")
    if meta.get("failed"):
        raise BuildError(f"scenarios failed in this run: {meta['failed']}; refusing to publish")

    scenarios: list[dict[str, Any]] = []
    names = [n for n in ORDER if n in meta.get("scenarios", [])]
    if not names:
        raise BuildError("meta.json lists no known scenarios")
    for name in names:
        d = evidence / name
        if not d.is_dir():
            raise BuildError(f"missing evidence for scenario {name}")
        summary = json.loads((d / "summary.json").read_text())
        exp = summary.get("expectations")
        if not exp or not all(r["ok"] for r in exp):
            raise BuildError(f"{name}: expectations missing or failed; refusing to publish")
        console = json.loads((ROOT / "scenarios" / name / "console.json").read_text())
        timeline = build_timeline(load(d))
        ctx = dict(summary)
        scenarios.append({"name": name, "summary": summary, "console": console, "timeline": timeline, "ctx": ctx})

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copy(HERE / "style.css", out / "style.css")
    shutil.copy(HERE / "console.js", out / "console.js")
    shutil.copytree(HERE / "fonts", out / "fonts")
    shutil.copytree(evidence, out / "evidence")

    for s in scenarios:
        d = out / "scenario" / s["name"]
        d.mkdir(parents=True)
        files = sorted(p for p in (evidence / s["name"]).rglob("*") if p.is_file())
        s["files"] = [(f"../../evidence/{p.relative_to(evidence).as_posix()}", p.stat().st_size) for p in files]
        (d / "data.json").write_text(json.dumps(s["timeline"], separators=(",", ":")))
        body = scenario_body(s)
        c = s["console"]
        where = f"scenarios/{name}/console.json"
        title = render_plain(str(c["title"]), s["ctx"], where)
        description = render_plain(str(c["symptom"]), s["ctx"], where)
        (d / "index.html").write_text(page(
            f'{title} | WordPress Incident Lab', description, "../../", s["name"], scenarios, meta, body,
            '<script type="module" src="../../console.js"></script>'))
    (out / "index.html").write_text(page(
        "WordPress Incident Lab: WordPress incidents reproduced in CI",
        "PHP-FPM saturation, a hung partner API, an InnoDB lock wait, PHP memory exhaustion and autoload bloat, "
        "each reproduced on real containers with CI-captured evidence.",
        "", "", scenarios, meta, index_body(scenarios, meta)))
    (out / ".nojekyll").write_text("")
    return out / "index.html"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    ap.add_argument("--evidence", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--expect-sha")
    a = ap.parse_args()
    try:
        print(f"built {build(a.evidence, a.out, a.expect_sha)}")
    except (BuildError, FileNotFoundError, json.JSONDecodeError, KeyError) as e:
        print(f"build.py: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
