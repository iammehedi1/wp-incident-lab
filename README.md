# WordPress Incident Lab

A disposable Docker Compose lab that reproduces one WordPress incident end to end: a PHP-FPM pool with one worker, a small burst of slow requests, and nginx answering **504 Gateway Timeout**. It records the baseline, the failure, the decisive nginx and PHP-FPM log lines, a measured fix, the recovery, and a clean second run.

Walkthrough (built from the CI evidence of the published commit): https://iammehedi1.github.io/wp-incident-lab/

All numbers in this repo and on the page are lab results from a GitHub Actions runner. The site, posts and traffic are synthetic.

## What is in the lab

| Service | Image | Role |
|---|---|---|
| `nginx` | `nginx:1.27-alpine` | Published on `127.0.0.1:10180` only. `fastcgi_read_timeout 5s`. |
| `php` | `wordpress:6.8-php8.3-fpm` | Pool `www` with `pm.max_children` from `FPM_MAX_CHILDREN` (default 1). |
| `db` | `mariadb:11.4` | WordPress database, no published port. |
| `wpcli` | `wordpress:cli-php8.3` | Seeds a fictional bakery site with three posts (profile `tools`). |

A must-use plugin (`lab/wordpress/lab-slow-endpoint.php`) makes `?lab-slow=N` hold the worker for N seconds, capped at 8. It stands in for a slow uncached plugin call.

## Run it

Needs Docker with Compose v2, `make`, `curl`, `openssl` and `python3`. Run it only on a machine or runner you can throw away. All traffic goes to `127.0.0.1:10180`; the scripts refuse ports outside 10100-10199.

```sh
make up        # start nginx, php-fpm, mariadb; seed WordPress with wp-cli
make baseline  # 3 single requests, expect 200
make repro     # 3 slow requests + 1 visitor at once, expect 504
make logs      # save logs and the decisive lines to evidence/run-1/
make fix       # measure worker memory, raise pm.max_children
make verify    # same burst, expect all 200
make reset     # remove containers and volumes, check none are left
```

`make run` does one full cycle. `make ci` does two cycles (the second proves the reset) and writes `evidence/meta.json`.

## Tests

- `make test`: `bash -n` and `shellcheck` on the scripts, then `site/test_build.py`, a self-check of the page builder against a tiny synthetic fixture. Runs locally without Docker.
- `docker compose config -q`: validates the Compose file (CI).
- `make ci`: the lab itself. Asserts baseline 3/3 200, at least one 504 in the burst, the nginx `upstream timed out` line and the PHP-FPM `pm.max_children` warning in the logs, all 200 after the fix, no volumes left after reset, and a fresh install on the second run.

CI (`.github/workflows/lab.yml`) runs `lint`, then `lab`, then `pages`. The `pages` job downloads the evidence artifact of the same run and builds the page with `--expect-sha $GITHUB_SHA`, so the walkthrough can only show evidence from the commit it was built from. If the lab fails, nothing is published.

## Architecture decisions

- **CI is the lab.** The lab needs Docker; GitHub Actions gives a throwaway host with Docker for every commit.
- **Short timeout, small burst.** A 5 second nginx timeout and 4 requests per burst make the failure fast and deterministic: one worker, 3 second requests, FIFO listen queue.
- **`pm = dynamic` with `min_spare_servers = 1`.** With one worker this makes PHP-FPM log `server reached pm.max_children setting` when it saturates. After the fix, start and max spare equal max_children, so all workers are ready before the burst.
- **Measured fix, not a guess.** `make fix` reads the peak RSS (`VmHWM`) of a worker that served WordPress pages and sets `max_children = min(8, floor(256 MB / peak))`. RSS includes shared memory, so the estimate is cautious.
- **Static page, built at CI time.** `site/build.py` (stdlib Python) turns the evidence files into HTML. No JavaScript. Raw evidence files ship next to the page.

## Known limits

- The slow endpoint is `sleep()`. Real slow requests also burn CPU and database time, which more workers can make worse.
- Raising `pm.max_children` buys headroom; it does not fix the slow call.
- Timings come from a shared CI runner and vary between runs. Compare status codes and log lines, not milliseconds.
- No local Docker was used while building this repo; the Compose lab has only run in GitHub Actions.

## Layout

```
compose.yaml               services, loopback port, volumes
lab/nginx/default.conf     server block, log format, 5 s FastCGI timeout
lab/php-fpm/zzz-lab-pool.conf  pool sizing from FPM_MAX_CHILDREN
lab/wordpress/             synthetic slow endpoint (mu-plugin)
scripts/lab.sh             up, baseline, repro, logs, fix, verify, reset, run, ci
site/                      page template, CSS, self-hosted fonts, builder and its test
docs/release-notes.md      tested commit, checks, CI and Pages results
```

## License

MIT. Fonts: Atkinson Hyperlegible Next and Mono, SIL Open Font License 1.1 (`site/fonts/OFL-*.txt`).
