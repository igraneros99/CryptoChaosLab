SHELL := /bin/bash

PYTEST := $(shell [ -x .venv/bin/pytest ] && echo .venv/bin/pytest || echo pytest)

# ---- GitOps Phase 3.1 ----

gitops-drill:
	bash scripts/gitops_drill.sh

.PHONY: gitops-drill

# ---- Cluster bring-up / tear-down ----

up: k8s-up
	@echo "Cluster bring-up complete (alias for k8s-up)"

.PHONY: up

k8s-up:
	cd infra/k8s && tofu init && tofu apply -auto-approve
	kubectl --context kind-cryptochaoslab create namespace cryptochaoslab --dry-run=client -o yaml | kubectl --context kind-cryptochaoslab apply -f -

.PHONY: k8s-up

# Pause ArgoCD automation (selfHeal + prune) so manual operations are not overwritten.
k8s-pause:
	kubectl --context kind-cryptochaoslab -n argocd patch application crypto-ledger --type=merge \
	  -p '{"spec":{"syncPolicy":{"automated":{"prune":false,"selfHeal":false}}}}'
	@echo "ArgoCD automation paused for crypto-ledger"

.PHONY: k8s-pause

k8s-down:
	kubectl --context kind-cryptochaoslab delete namespace cryptochaoslab --ignore-not-found --timeout=120s || true
	cd infra/k8s && tofu destroy -auto-approve

.PHONY: k8s-down

k8s-build-load:
	@TAG=$$(grep -E '^  tag:' charts/crypto-ledger/values.yaml | awk '{print $$2}') && \
	  docker build -t cryptochaoslab/api:$$TAG -f app/Dockerfile --target api . && \
	  docker build -t cryptochaoslab/worker:$$TAG -f app/Dockerfile --target worker . && \
	  for img in cryptochaoslab/api:$$TAG cryptochaoslab/worker:$$TAG; do \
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

.PHONY: k8s-health

# ---- Tests ----

test-all:
	mkdir -p chaos/out allure-results
	UI_BASE_URL=http://127.0.0.1:8088 API_BASE_URL=http://127.0.0.1:8088 PYTHONPATH=. $(PYTEST) tests/ -q --tb=short --junitxml=chaos/out/pytest-junit.xml --alluredir=allure-results
	PYTHONPATH=. .venv/bin/python scripts/write_pytest_summary.py
	@bash scripts/allure_sync.sh

.PHONY: test-all test-fuzz

test-fuzz:
	PYTHONPATH=. $(PYTEST) tests/fuzz/ -q --tb=short


bdd-all:
	mkdir -p allure-results
	UI_BASE_URL=http://127.0.0.1:8088 API_BASE_URL=http://127.0.0.1:8088 PYTHONPATH=. $(PYTEST) tests/ -q --alluredir=allure-results
	@if ! curl -sf -m 2 "http://127.0.0.1:5050/allure-docker-service/version" >/dev/null 2>&1; then $(MAKE) k8s-forward >/dev/null; fi
	@bash scripts/allure_sync.sh

.PHONY: bdd-all

report-html:
	PYTHONPATH=. .venv/bin/python scripts/build_html_report.py

.PHONY: report-html

secops-zap:
	mkdir -p chaos/out
	set -o pipefail; docker run --rm --network chaos-net ghcr.io/zaproxy/zaproxy:stable zap-baseline.py -t http://ccl-haproxy:8000 -I | tee chaos/out/zap_raw.txt
	PYTHONPATH=. .venv/bin/python scripts/write_zap_report.py

.PHONY: secops-zap

# ---- Observability ----

k8s-forward:
	@pkill -f "[p]ort-forward.*crypto-ledger-prometheus" 2>/dev/null || true
	@pkill -f "[p]ort-forward.*crypto-ledger-allure" 2>/dev/null || true
	@setsid kubectl --context kind-cryptochaoslab -n cryptochaoslab port-forward svc/crypto-ledger-prometheus 9090:9090 </dev/null >/tmp/pf-prom.log 2>&1 &
	@setsid kubectl --context kind-cryptochaoslab -n cryptochaoslab port-forward svc/crypto-ledger-allure 5050:5050 </dev/null >/tmp/pf-allure.log 2>&1 &
	@sleep 2
	@echo "Port-forwards: Prometheus http://127.0.0.1:9090 | Allure API http://127.0.0.1:5050 | Allure UI http://127.0.0.1:5252"

.PHONY: k8s-forward

k8s-port-forward:
	@ss -tln | grep -q ':5050 ' || nohup kubectl --context kind-cryptochaoslab -n cryptochaoslab port-forward svc/crypto-ledger-allure 5050:5050 >/tmp/pf-allure-api.log 2>&1 &
	@ss -tln | grep -q ':9090 ' || nohup kubectl --context kind-cryptochaoslab -n cryptochaoslab port-forward svc/crypto-ledger-prometheus 9090:9090 >/tmp/pf-prometheus.log 2>&1 &
	@ss -tln | grep -q ':30525 ' || nohup kubectl --context kind-cryptochaoslab -n cryptochaoslab port-forward svc/crypto-ledger-allure 30525:5252 >/tmp/pf-allure-ui.log 2>&1 &

.PHONY: k8s-port-forward

headlamp-token:
	kubectl --context kind-cryptochaoslab -n headlamp get serviceaccount headlamp
	@echo "Headlamp SA token (use for localhost:4466 dashboard login):"
	@kubectl --context kind-cryptochaoslab -n headlamp create token headlamp --duration=1h

.PHONY: headlamp-token

headlamp:
	@pkill -f "[p]ort-forward.*headlamp" 2>/dev/null || true
	@setsid kubectl --context kind-cryptochaoslab -n headlamp port-forward svc/headlamp 4466:80 </dev/null >/tmp/pf-headlamp.log 2>&1 &
	@sleep 2
	@echo "Headlamp: http://localhost:4466"

.PHONY: headlamp

# ---- Scaling / Chaos ----

k8s-test-keda:
	@MASTER_POD=$$(for p in crypto-ledger-redis-master-0 crypto-ledger-redis-replica-0; do \
	  ROLE=$$(kubectl --context kind-cryptochaoslab -n cryptochaoslab exec $$p -- redis-cli role 2>/dev/null | head -n 1); \
	  [ "$$ROLE" = "master" ] && echo $$p && break; \
	done); \
	echo "Active Redis master pod: $$MASTER_POD"; \
	kubectl --context kind-cryptochaoslab -n cryptochaoslab exec $$MASTER_POD -- redis-cli llen settlement_queue || true; \
	kubectl --context kind-cryptochaoslab -n cryptochaoslab exec $$MASTER_POD -- sh -c 'for i in $$(seq 1 60); do redis-cli lpush settlement_queue "{\"tx_id\":\"keda-test-$$i\"}" >/dev/null; done'; \
	echo "Burst pushed: 60 jobs onto settlement_queue"; \
	for i in $$(seq 1 40); do \
	  R=$$(kubectl --context kind-cryptochaoslab -n cryptochaoslab get deploy crypto-ledger-worker -o jsonpath='{.status.readyReplicas}' 2>/dev/null); \
	  echo "poll $$i: READY=$$R"; \
	  [ "$${R:-0}" -ge 2 ] && break; \
	  L=$$(kubectl --context kind-cryptochaoslab -n cryptochaoslab exec $$MASTER_POD -- redis-cli llen settlement_queue 2>/dev/null); \
	  if [ "$${L:-0}" -lt 25 ]; then \
	    kubectl --context kind-cryptochaoslab -n cryptochaoslab exec $$MASTER_POD -- sh -c 'for j in $$(seq 1 40); do redis-cli lpush settlement_queue "{\"tx_id\":\"keda-test-x-$$j-$$(date +%s)\"}" >/dev/null; done'; \
	  fi; \
	  sleep 3; \
	done; \
	READY=$$(kubectl --context kind-cryptochaoslab -n cryptochaoslab get deploy crypto-ledger-worker -o jsonpath='{.status.readyReplicas}'); \
	echo "Scale-out check: READY=$$READY"; \
	[ "$${READY:-0}" -ge 2 ] && echo "PASS: scale-out > 1" || { echo "FAIL: expected READY>=2"; exit 1; }; \
	echo "Waiting for queue drain and scale-in..."; \
	for i in $$(seq 1 150); do \
	  L=$$(kubectl --context kind-cryptochaoslab -n cryptochaoslab exec $$MASTER_POD -- redis-cli llen settlement_queue 2>/dev/null); \
	  R=$$(kubectl --context kind-cryptochaoslab -n cryptochaoslab get deploy crypto-ledger-worker -o jsonpath='{.status.readyReplicas}' 2>/dev/null); \
	  echo "drain $$i: queue=$$L READY=$$R"; \
	  [ "$${L:-1}" = "0" ] && [ "$${R:-0}" = "1" ] && break; \
	  sleep 5; \
	done; \
	R=$$(kubectl --context kind-cryptochaoslab -n cryptochaoslab get deploy crypto-ledger-worker -o jsonpath='{.status.readyReplicas}'); \
	echo "Scale-in check: READY=$$R"; \
	[ "$${R:-0}" = "1" ] && echo "PASS: scaled back to 1" || { echo "FAIL: expected READY=1"; exit 1; }

.PHONY: k8s-test-keda

k8s-chaos-suite:
	.venv/bin/python scripts/k8s_chaos_suite.py

.PHONY: k8s-chaos-suite

k8s-secops-zap:
	mkdir -p chaos/out
	set -o pipefail; docker run --rm --network host ghcr.io/zaproxy/zaproxy:stable zap-baseline.py -t http://127.0.0.1:8088 -I | tee chaos/out/zap_raw.txt || true
	PYTHONPATH=. .venv/bin/python scripts/write_zap_report.py

.PHONY: k8s-secops-zap

k8s-sync-artifacts:
	@for pod in $$(kubectl --context kind-cryptochaoslab -n cryptochaoslab get pods -l app.kubernetes.io/component=api -o jsonpath='{.items[*].metadata.name}'); do \
	  kubectl --context kind-cryptochaoslab -n cryptochaoslab exec $$pod -- mkdir -p /srv/chaos/out; \
	  kubectl --context kind-cryptochaoslab -n cryptochaoslab cp chaos/out/. $$pod:/srv/chaos/out/; \
	done

.PHONY: k8s-sync-artifacts

# ---- Unified pipeline gate ----

k8s-ci-pipeline:
	$(MAKE) k8s-port-forward
	helm lint charts/crypto-ledger
	$(MAKE) k8s-health
	$(MAKE) test-all
	$(MAKE) k8s-sync-artifacts
	$(MAKE) k8s-test-keda
	$(MAKE) k8s-chaos-suite
	$(MAKE) k8s-sync-artifacts
	$(MAKE) bdd-all
	$(MAKE) k8s-secops-zap
	$(MAKE) k8s-sync-artifacts
	.venv/bin/python scripts/build_html_report.py

.PHONY: k8s-ci-pipeline

open-ui:
	bash scripts/open_lab_urls.sh

.PHONY: open-ui

# ---- GameDay ----

gameday:
	python3 scripts/gameday.py

.PHONY: gameday
