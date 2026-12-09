# WordPress incident lab. Needs Docker with Compose v2. Traffic stays on 127.0.0.1:10180.
LAB := scripts/lab.sh
.PHONY: up baseline repro logs fix verify reset run ci lint test site

up:       ; $(LAB) up        # start nginx + php-fpm + mariadb and seed WordPress
baseline: ; $(LAB) baseline  # healthy requests, expect 200
repro:    ; $(LAB) repro     # bounded burst against the 1-worker pool, expect 504
logs:     ; $(LAB) logs      # save logs and the decisive nginx/php-fpm lines
fix:      ; $(LAB) fix       # measure worker memory, raise pm.max_children
verify:   ; $(LAB) verify    # same burst, expect all 200
reset:    ; $(LAB) reset     # remove containers and volumes
run:      ; $(LAB) run       # one full cycle: up baseline repro logs fix verify reset
ci:       ; $(LAB) ci        # two full cycles plus evidence/meta.json (used by CI)

lint:
	bash -n scripts/*.sh
	shellcheck scripts/*.sh
	python3 -m py_compile site/build.py

test: lint
	python3 site/test_build.py

site:     ; python3 site/build.py --evidence evidence --out _site
