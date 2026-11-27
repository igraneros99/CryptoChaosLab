.PHONY: tofu-check up down test-unit test-all chaos-suite prom-check ci-pipeline

tofu-check:
	cd infra && tofu init -backend=false && tofu validate

up:
	cd infra && tofu init && tofu apply -auto-approve

down:
	cd infra && tofu destroy -auto-approve

test-unit:
	PYTHONPATH=. .venv/bin/pytest tests/unit -q --tb=short

test-all:
	PYTHONPATH=. .venv/bin/pytest tests/ -q --tb=short

chaos-suite:
	bash chaos/run_chaos.sh

prom-check:
	bash .opencode/skills/prom-audit/check_slos.sh

ci-pipeline:
	$(MAKE) up && $(MAKE) test-all && $(MAKE) chaos-suite && $(MAKE) prom-check && $(MAKE) down
