---
version: 1
slug: "site-index-html"
primary_target: "site/index.html"
related_targets: ["site/console.js","site/style.css"]
---

# Incident console (GitHub Pages)

Scope: the Pages site, `index.html` (scenario library) and `scenario/<name>/index.html` (one console per scenario). Mode: Operate.
Audience and job: senior hosting engineers verify that the evidence is real and read an incident end to end; learners practise diagnosis on real check outputs. Constraints: static, vanilla JS, relative URLs, every number from CI evidence at a stated commit, synthetic data labelled.
Unattended run: no interview and no decision page answer were possible (subagent); the assigned direction was built as dealt. Challenger verdicts: dark-first developer console competitive (audience identification), the other five declined.

## Direction contract

THESIS: An incident read like a multi-lead ECG strip: every channel (nginx request latency per request, PHP-FPM active workers and listen queue, InnoDB lock waits, PHP peak memory) runs on one calibrated time grid, so cause and effect line up vertically. Refuses the dark Grafana wall of panels with independent axes.

OWN-WORLD: Chart-paper white ground, cool not cream; a rose-red millimetre grid (minor 1 s, major 5 s) that is the real time scale; carbon-ink traces; the shell is a carbon-ink top bar with paper-white type. State colour sits on top only where it means something: crimson filled marks for 5xx, ink outline for 2xx, an amber band for the incident phase, a green band for verification. One reserved violet for the reader's own position (cursor, selection, current check), never for data (raise from orienteering: the course colour rides over the terrain). Atkinson Hyperlegible Next for UI, Atkinson Hyperlegible Mono only for logs, commands and measurements, tabular numerals.

STORY: The visitor sees which scenario, what broke, the before/after numbers and the commit they came from; scrubs the strip to watch the queue fill before the 504s; reads the log lines at the cursor; then switches to Diagnose and picks checks in their own order, reading the real output of each, before naming the cause and seeing the fix verified under the same load.

FIRST VIEWPORT: Carbon top bar (product name, scenario tabs, commit and CI run). Under it a summary row: scenario title, one-sentence verdict, four measured figures (incident 5xx, p95 incident vs after, decisive signal). Then the strip chart at full content width, about 380 px, lanes labelled at the left like ECG leads, phase bands and numbered event markers along the top. Below it, tabs: Logs at cursor, Diagnose, Runbook, Evidence.

FORM: Assigned candidate 5 of 7 (seismograph / ECG strip-chart paper), seed: b0160ec8e8689d22. Raises: every request drawn as its own mark, never aggregated away (from the data-field challenger); the grid is the real armature that aligns lanes and logs (from the construction-grid challenger); incident and after-fix are hard halves compared under the same load and the same scale (from the j-card challenger's side A / side B); one reserved colour for the reader's position (orienteering).

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
