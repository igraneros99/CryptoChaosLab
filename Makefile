SHELL := /bin/bash

.PHONY: tofu-check test-ui-allure test-ui-smoke up down test-unit test-all chaos-suite prom-check ci-pipeline secops-zap allure-publish report-html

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
	mkdir -p chaos/out
	PYTHONPATH=. .venv/bin/pytest tests/ -q --tb=short --junitxml=chaos/out/pytest-junit.xml
	PYTHONPATH=. .venv/bin/python scripts/write_pytest_summary.py

chaos-suite:
	bash chaos/run_chaos.sh

prom-check:
	bash chaos/check_slos.sh

ci-pipeline:
	bash scripts/ci_pipeline.sh

report-html:
	PYTHONPATH=. .venv/bin/python scripts/build_html_report.py

secops-zap:
	mkdir -p chaos/out
	set -o pipefail; docker run --rm --network chaos-net ghcr.io/zaproxy/zaproxy:stable zap-baseline.py -t http://ccl-haproxy:8000 -I | tee chaos/out/zap_raw.txt
	PYTHONPATH=. .venv/bin/python scripts/write_zap_report.py

test-ui-allure:
	PYTHONPATH=. .venv/bin/pytest tests/ui -q --tb=short --alluredir=allure-results

test-ui-smoke:
	PYTHONPATH=. .venv/bin/pytest tests/ui -m smoke -q --tb=short --alluredir=allure-results

allure-publish:
	PYTHONPATH=. .venv/bin/pytest tests/ -q --alluredir=allure-results
	bash -c 'args=(); for f in $$(find allure-results -type f); do args+=( -F "files[]=@$$f" ); done; curl -sf -X POST "http://localhost:5050/allure-docker-service/send-results?project_id=default" "$${args[@]}" >/dev/null'
	curl -sf -X GET "http://localhost:5050/allure-docker-service/generate-report?project_id=default" >/dev/null

k8s-up:
	cd infra/k8s && tofu init && tofu apply -auto-approve
	kubectl --context kind-cryptochaoslab create namespace cryptochaoslab --dry-run=client -o yaml | kubectl --context kind-cryptochaoslab apply -f -

.PHONY: k8s-up

k8s-down:
	kubectl --context kind-cryptochaoslab delete namespace cryptochaoslab --ignore-not-found --timeout=120s || true
	cd infra/k8s && tofu destroy -auto-approve

.PHONY: k8s-down

k8s-build-load:
	docker build -t cryptochaoslab/api:latest -f app/Dockerfile .
	docker build -t cryptochaoslab/worker:latest -f app/Dockerfile .
	@for img in cryptochaoslab/api:latest cryptochaoslab/worker:latest; do \
	  for node in $$(kind get nodes --name cryptochaoslab); do \
	    docker save $$img | docker exec -i $$node ctr --namespace=k8s.io images import --digests --snapshotter=overlayfs - ; \
	  done ; \
	done

.PHONY: k8s-build-load

k8s-deploy:
	helm upgrade --install crypto-ledger charts/crypto-ledger --namespace cryptochaoslab --create-namespace --kube-context kind-cryptochaoslab --wait --timeout 5m

.PHONY: k8s-deploy

k8s-health:
	kubectl --context kind-cryptochaoslab -n cryptochaoslab get pods -o wide
	kubectl --context kind-cryptochaoslab -n cryptochaoslab wait --for=condition=ready pod --all --timeout=300s
