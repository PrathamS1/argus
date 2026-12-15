.PHONY: demo stop-demo test lint eval verify

SPLIT ?= test50
LIVE ?= 0
LIMIT ?= 0
RERUN_REASON ?=

ifeq ($(OS),Windows_NT)
  PYTHON := .venv/Scripts/python.exe
  PYTEST := .venv/Scripts/pytest.exe
  RUFF := .venv/Scripts/ruff.exe
else
  PYTHON := $(shell if [ -x .venv/bin/python ]; then echo .venv/bin/python; else echo python3; fi)
  PYTEST := $(shell if [ -x .venv/bin/pytest ]; then echo .venv/bin/pytest; else echo pytest; fi)
  RUFF := $(shell if [ -x .venv/bin/ruff ]; then echo .venv/bin/ruff; else echo ruff; fi)
endif

SPLIT_LABEL := $(if $(filter-out 0,$(LIMIT)),$(SPLIT)_n$(LIMIT),$(SPLIT))

demo:
	docker build -f deploy/Dockerfile -t argus-demo:latest .
	docker rm -f argus-demo 2>/dev/null || true
	docker run -d --name argus-demo --memory=512m --cpus=1 -p 127.0.0.1:8080:8000 argus-demo:latest

stop-demo:
	docker rm -f argus-demo

test:
	$(PYTEST) -v

lint:
	$(RUFF) check core benchmark app tests

eval:
	$(PYTHON) -c "import subprocess, sys; systems = ('vector', 'hybrid', 'graph_off', 'same_budget', 'ours'); extra = (['--live'] if '$(LIVE)' == '1' else []) + (['--limit', '$(LIMIT)'] if '$(LIMIT)' != '0' else []) + (['--rerun-reason', '$(RERUN_REASON)'] if '$(RERUN_REASON)'.strip() else []); [subprocess.check_call([sys.executable, '-m', 'benchmark.contract_nli', '--eval', '--split', '$(SPLIT)', '--system', s, *extra]) for s in systems]; subprocess.check_call([sys.executable, '-m', 'benchmark.stats', '--split', '$(SPLIT_LABEL)'])"

verify:
	$(PYTHON) -m benchmark.verify --split $(SPLIT_LABEL)
