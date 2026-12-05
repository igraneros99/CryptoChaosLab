SHELL := /bin/bash

bdd-all:
	mkdir -p allure-results
	PYTHONPATH=. .venv/bin/pytest tests/bdd -q --alluredir=allure-results
	@if curl -sf -m 3 "http://127.0.0.1:5252/allure-docker-service/version" >/dev/null 2>&1; then (cd allure-results && FILES=$$(find . -maxdepth 1 -type f -printf '-F files[]=@%p ') && curl -sf -m 120 -X POST "http://127.0.0.1:5252/allure-docker-service/send-results?project_id=default" $$FILES >/dev/null && echo "bdd-all: uploaded allure results to :5252" || echo "bdd-all: allure upload skipped (results kept locally)"); else echo "bdd-all: Allure service at 127.0.0.1:5252 unreachable, results kept locally"; fi

.PHONY: bdd-all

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

k8s-test-keda:
	kubectl --context kind-cryptochaoslab -n cryptochaoslab exec statefulset/crypto-ledger-redis-replica -- redis-cli llen settlement_queue || true
	kubectl --context kind-cryptochaoslab -n cryptochaoslab exec statefulset/crypto-ledger-redis-replica -- sh -c 'for i in $$(seq 1 60); do redis-cli lpush settlement_queue "{\"tx_id\":\"keda-test-$i\"}" >/dev/null; done'
	@echo "Burst pushed: 60 jobs onto settlement_queue"
	@for i in $$(seq 1 40); do R=$$(kubectl --context kind-cryptochaoslab -n cryptochaoslab get deploy crypto-ledger-worker -o jsonpath='{.status.readyReplicas}' 2>/dev/null); echo "poll $$i: READY=$$R"; [ "$${R:-0}" -ge 2 ] && break; L=$$(kubectl --context kind-cryptochaoslab -n cryptochaoslab exec statefulset/crypto-ledger-redis-replica -- redis-cli llen settlement_queue 2>/dev/null); if [ "$${L:-0}" -lt 5 ]; then kubectl --context kind-cryptochaoslab -n cryptochaoslab exec statefulset/crypto-ledger-redis-replica -- sh -c 'for i in $$(seq 1 10); do redis-cli lpush settlement_queue "{\"tx_id\":\"keda-test-x-$$i-$$(date +%s)\"}" >/dev/null; done'; fi; sleep 3; done
	@READY=$$(kubectl --context kind-cryptochaoslab -n cryptochaoslab get deploy crypto-ledger-worker -o jsonpath='{.status.readyReplicas}'); echo "Scale-out check: READY=$$READY"; [ "$${READY:-0}" -ge 2 ] && echo "PASS: scale-out > 1" || { echo "FAIL: expected READY>=2"; exit 1; }
	@echo "Waiting for queue drain and scale-in..."
	@for i in $$(seq 1 150); do L=$$(kubectl --context kind-cryptochaoslab -n cryptochaoslab exec statefulset/crypto-ledger-redis-replica -- redis-cli llen settlement_queue 2>/dev/null); R=$$(kubectl --context kind-cryptochaoslab -n cryptochaoslab get deploy crypto-ledger-worker -o jsonpath='{.status.readyReplicas}' 2>/dev/null); echo "drain $$i: queue=$$L READY=$$R"; [ "$${L:-1}" = "0" ] && [ "$${R:-0}" = "1" ] && break; sleep 5; done
	@R=$$(kubectl --context kind-cryptochaoslab -n cryptochaoslab get deploy crypto-ledger-worker -o jsonpath='{.status.readyReplicas}'); echo "Scale-in check: READY=$$R"; [ "$${R:-0}" = "1" ] && echo "PASS: scaled back to 1" || { echo "FAIL: expected READY=1"; exit 1; }

.PHONY: k8s-test-keda

k8s-chaos-suite:
	.venv/bin/python scripts/k8s_chaos_suite.py

.PHONY: k8s-chaos-suite

.PHONY: k8s-ci-pipeline

# Unified v2.0 pipeline gate: lint → health → KEDA proof → chaos suite → BDD → report
k8s-ci-pipeline:
	helm lint charts/crypto-ledger
	$(MAKE) k8s-health
	$(MAKE) k8s-test-keda
	$(MAKE) k8s-chaos-suite
	$(MAKE) bdd-all
	.venv/bin/python scripts/build_html_report.py
