# Test, seed and live targets for microsoft-intune-v2.
#   make test                                  offline pytest with a coverage gate (no tenant)
#   make seed INSTANCE=<alias> INTUNE_PARAMS=<local json>   idempotent: scratch group and policy
#   make live INSTANCE=<alias>                 live run on one box (instance is required)
#   make live-lifecycle INSTANCE=<alias>       create/assign/unassign/delete on per-run objects
# Credentials for the app registration load from an envrun file (never printed):
#   make live INSTANCE=<alias> LIVE_ENV=~/path/to/.env.m365
# Setup: see README "Setting up a test environment".

VENV ?= .venv
PY ?= python3
PYTHON := $(VENV)/bin/python
PYFSR ?= pyfsr
COV_MIN ?= 80
INSTANCE ?=
LIVE_ENV ?=
INTUNE_PARAMS ?=
INTUNE_CONFIG ?= M365 Intune Lab v2

ENVRUN := $(if $(LIVE_ENV),envrun $(LIVE_ENV) --,)

.PHONY: setup test seed live live-lifecycle

setup: $(VENV)/.installed

$(VENV)/.installed: requirements-dev.txt
	$(PY) -m venv $(VENV)
	$(VENV)/bin/pip install -q -r requirements-dev.txt pytest-cov $(PYFSR)
	@touch $@

test: setup
	$(PYTHON) -m pytest -q --cov=. --cov-config=.coveragerc --cov-report=term --cov-fail-under=$(COV_MIN)

seed: setup
	@test -n "$(INSTANCE)" || { echo "usage: make seed INSTANCE=<pyfsr-alias> INTUNE_PARAMS=<local json>" >&2; exit 2; }
	@test -n "$(INTUNE_PARAMS)" || { echo "set INTUNE_PARAMS to the local parameter file" >&2; exit 2; }
	$(ENVRUN) env PYFSR_INSTANCE=$(INSTANCE) INTUNE_PARAMS="$(INTUNE_PARAMS)" INTUNE_CONFIG="$(INTUNE_CONFIG)" \
		$(PYTHON) tools/seed_intune.py --instance $(INSTANCE)

live: setup
	@test -n "$(INSTANCE)" || { echo "usage: make live INSTANCE=<pyfsr-alias>" >&2; exit 2; }
	$(ENVRUN) env INTUNE_CONFIG="$(INTUNE_CONFIG)" $(PYTHON) -m pyfsr.connector_live --instance $(INSTANCE)

live-lifecycle: setup
	@test -n "$(INSTANCE)" || { echo "usage: make live-lifecycle INSTANCE=<pyfsr-alias>" >&2; exit 2; }
	@test -n "$(INTUNE_PARAMS)" || { echo "set INTUNE_PARAMS to the local parameter file" >&2; exit 2; }
	$(ENVRUN) env PYFSR_INSTANCE=$(INSTANCE) INTUNE_PARAMS="$(INTUNE_PARAMS)" INTUNE_CONFIG="$(INTUNE_CONFIG)" \
		$(PYTHON) tools/live_lifecycle.py --instance $(INSTANCE)
