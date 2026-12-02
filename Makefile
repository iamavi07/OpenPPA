PY      ?= .venv/bin/python
OPENPPA ?= .venv/bin/openppa

.PHONY: help setup test test-eda doctor baseline demo check dashboard verify clean-runs

help:             ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed 's/:.*## /\t/'

setup:            ## install everything on macOS (Linux/WSL2: ./scripts/setup_linux.sh)
	./scripts/setup_macos.sh

test:             ## unit and integration tests that need no EDA tools (seconds)
	$(PY) -m pytest -q -m "not eda"

test-eda:         ## all tests, including real Yosys/OpenROAD runs in Docker and RTL simulation
	$(PY) -m pytest -q

doctor:           ## check the EDA tools
	$(OPENPPA) doctor

baseline:         ## run the original FIFO and save it as the "fifo" baseline
	$(OPENPPA) run configs/fifo_baseline.yaml --run-id fifo-baseline-$$(date +%Y%m%d-%H%M%S) | tee /tmp/openppa_baseline.log
	$(OPENPPA) baseline set $$(grep -o 'fifo-baseline-[0-9-]*' /tmp/openppa_baseline.log | tail -1) --name fifo

check:            ## run the modified FIFO and compare it with the baseline (exit 0 PASS, 1 REVIEW, 2 FAIL)
	$(OPENPPA) check configs/fifo_modified.yaml

demo: baseline check  ## baseline + modified FIFO through the full flow, then the regression report

dashboard:        ## Streamlit dashboard on http://127.0.0.1:8501
	$(OPENPPA) dashboard

verify:           ## cross-check a run against the raw tool reports: make verify RUN=<run_id> [BASELINE=fifo]
	$(PY) scripts/verify_run.py $(RUN) $(if $(BASELINE),--baseline $(BASELINE))

clean-runs:       ## delete all run directories (asks first; baselines/ are kept)
	@read -p "Delete runs/ and reports/? [y/N] " a && [ "$$a" = y ] && rm -rf runs reports || echo aborted
