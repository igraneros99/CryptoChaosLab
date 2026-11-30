.PHONY: tofu-check test-ui-allure test-ui-smoke up down test-unit test-all chaos-suite prom-check ci-pipeline secops-zap

tofu-check:
	cd infra && tofu init -backend=false && tofu validate

up:
	cd infra && tofu init && tofu apply -auto-approve
	bash scripts/setup_toxiproxy.sh
	@for i in $$(seq 1 30); do curl -sf http://localhost:8000/health/ready >/dev/null 2>&1 && break; sleep 1; done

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

secops-zap:
	docker run --rm --network chaos-net ghcr.io/zaproxy/zaproxy:stable zap-baseline.py -t http://haproxy:8000 -I

test-ui-allure:
	PYTHONPATH=. .venv/bin/pytest tests/ui -q --tb=short --alluredir=allure-results

test-ui-smoke:
	PYTHONPATH=. .venv/bin/pytest tests/ui -m smoke -q --tb=short --alluredir=allure-results
