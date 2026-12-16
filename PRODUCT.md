# Product

<!-- impeccable:product-schema 1 -->

<!-- Written without an interview: every fact below is inferred from the maintainer's written
     brief for this release (round 2 of the portfolio rework) and from the repository itself.
     Inferred facts are marked (inferred). -->

## Platform

web

## Users

- Senior hosting and WordPress engineers, platform leads and CTOs who open the GitHub repo or the Pages console to judge the author's depth. They skim first (about 60 seconds), then check whether the evidence is real. (inferred from the brief)
- Support and hosting engineers learning to diagnose WordPress incidents: they want to see what each check returns during a real incident and which check is decisive. (inferred)

## Product Purpose

A library of WordPress production incidents, each reproduced on real containers in GitHub Actions: trigger, load, captured evidence, diagnosis, fix, and verification under the same load. The Pages console shows only evidence captured by CI at a stated commit. Success: a reviewer can trace any number on the page to a raw file from a named CI run, and a learner can practise the diagnosis on real outputs.

## Positioning

Not a write-up of incidents: the incidents are re-run on every commit and the console refuses to publish evidence from another commit. The "diagnose it" mode shows the actual command output each check returned mid-incident, including checks that find nothing.

## Operating Context

- Read on GitHub Pages at desktop and phone widths; often opened from the README or the author's portfolio.
- Evidence files (nginx access/error logs, PHP-FPM log, slowlog, FPM access log, FPM status and MariaDB samples, k6 summaries, check outputs) ship next to the page.
- Scenarios: PHP-FPM pool saturation, hung partner API, InnoDB lock wait, PHP memory exhaustion, autoloaded options bloat.

## Capabilities and Constraints

- Static site, built in CI by `site/build.py` (stdlib Python) from the evidence artifact of the same run; vanilla JavaScript, no framework, no runtime dependencies.
- Must work under the `/wp-incident-lab/` subpath; relative URLs only.
- All site content is synthetic (fictional bakery, synthetic posts and traffic) and must be labelled as lab results from a shared CI runner.

## Brand Commitments

- Plain, specific technical English with numbers; no marketing prose, no emoji, no decorative arrows, no invented metrics. (from the brief)
- Do not name any employer.

## Evidence on Hand

- CI evidence artifact per run (`evidence/<scenario>/...`, `evidence/meta.json` with commit and run URL).
- No testimonials, users or benchmarks beyond the lab's own CI measurements; none may be invented.

## Product Principles

- Every number and log line traces to a CI-captured file at a stated commit.
- Show the raw evidence next to the interpretation, never only the interpretation.
- Say what is simulated and what the lab cannot show.
- Diagnosis order matters as much as the answer: cheap, decisive checks first.

## Accessibility & Inclusion

WCAG 2.2 AA: body contrast 4.5:1, visible focus on every control, keyboard operable timeline and diagnosis mode, 44 px targets, reduced motion respected, no horizontal page scroll at 390 px. (from the brief)
