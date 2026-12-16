# WordPress incident lab. The scenarios need Docker with Compose v2; lint and test do not.
# Traffic stays on 127.0.0.1:10180 and the Compose network.
LAB := scripts/lab.sh
SCENARIOS := fpm-saturation slow-external-http innodb-lock-wait php-memory-exhaustion autoload-bloat
PHP_FILES := $(wildcard lab/wordpress/mu-plugins/*.php scenarios/*/*.php scenarios/*/plugin/*.php)
.PHONY: help lint test ci reset site serve $(addprefix scenario-,$(SCENARIOS))

help:
	@echo "make scenario-<name>   one full incident cycle; names: $(SCENARIOS)"
	@echo "make ci                every scenario plus evidence/meta.json (what CI runs)"
	@echo "make reset             remove the lab's containers and volumes"
	@echo "make lint test         static checks and unit tests (no Docker needed)"
	@echo "make site serve        build the console from ./evidence and serve it on 127.0.0.1:10150"

$(addprefix scenario-,$(SCENARIOS)): scenario-%:
	$(LAB) run $*

ci:    ; $(LAB) ci
reset: ; $(LAB) reset

lint:
	bash -n $(LAB)
	shellcheck -x $(LAB) scenarios/*/scenario.sh
	ruff check labtools tests site
	mypy
	actionlint
	for f in $(PHP_FILES); do php -l "$$f" > /dev/null || exit 1; done
	npx --no-install tsc -p site

test:
	pytest -q

site:  ; python3 site/build.py --evidence evidence --out _site
serve: ; python3 -m http.server 10150 --bind 127.0.0.1 -d _site
