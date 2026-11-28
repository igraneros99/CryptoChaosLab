.PHONY: tofu-check test-ui-allure test-ui-smoke up down test-unit test-all chaos-suite prom-check ci-pipeline

tofu-check:
	cd infra && tofu init -backend=false && tofu validate

up:
	cd infra && tofu init && tofu apply -auto-approve
	bash scripts/setup_toxiproxy.sh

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
	bash scripts/ci_pipeline.sh

test-ui-allure:
	PYTHONPATH=. .venv/bin/pytest tests/ui -q --tb=short --alluredir=allure-results

test-ui-smoke:
	PYTHONPATH=. .venv/bin/pytest tests/ui -m smoke -q --tb=short --alluredir=allure-results
