# Test, seed and live targets for microsoft-intune-v2.
#   make test                                  offline pytest with a coverage gate (no tenant)
#   make seed INSTANCE=<alias> INTUNE_PARAMS=<local json>   idempotent: scratch group and policy
#   make live INSTANCE=<alias>                 live run on one box (instance is required)
#   make live-lifecycle INSTANCE=<alias>       create/assign/unassign/delete on per-run objects
#   make ingestion-spec                        regenerate playbooks/ingestion.yaml (needs the framework; see README)
#   make ingestion-setup INSTANCE=<alias>      idempotent: the wizard, schedule disabled
#   make ingestion INSTANCE=<alias>            live C1 to C4 (never enables the schedule)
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

FSR_FW_PY ?= $(HOME)/PycharmProjects/fsr-playbook-framework/.venv/bin/python
FSR_FW_SRC ?=
PYFSR_SRC ?=
FSRPB ?= $(HOME)/PycharmProjects/fsr-playbook-framework/.venv/bin/fsrpb

.PHONY: setup test seed live live-lifecycle ingestion-spec ingestion-setup ingestion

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
	$(ENVRUN) env INTUNE_CONFIG="$(INTUNE_CONFIG)" $(PYTHON) -m pyfsr.connector_live --instance $(INSTANCE) --fsrpb $(FSRPB)

live-lifecycle: setup
	@test -n "$(INSTANCE)" || { echo "usage: make live-lifecycle INSTANCE=<pyfsr-alias>" >&2; exit 2; }
	@test -n "$(INTUNE_PARAMS)" || { echo "set INTUNE_PARAMS to the local parameter file" >&2; exit 2; }
	$(ENVRUN) env PYFSR_INSTANCE=$(INSTANCE) INTUNE_PARAMS="$(INTUNE_PARAMS)" INTUNE_CONFIG="$(INTUNE_CONFIG)" \
		$(PYTHON) tools/live_lifecycle.py --instance $(INSTANCE)

ingestion-spec:
	@test -n "$(FSR_FW_SRC)" -a -n "$(PYFSR_SRC)" || { echo "usage: make ingestion-spec FSR_FW_SRC=<fsr-playbook-framework checkout> PYFSR_SRC=<pyfsr src>" >&2; exit 2; }
	PYTHONPATH=$(FSR_FW_SRC):$(PYFSR_SRC) $(FSR_FW_PY) playbooks/ingestion_spec.py

ingestion-setup: setup
	@test -n "$(INSTANCE)" || { echo "usage: make ingestion-setup INSTANCE=<pyfsr-alias>" >&2; exit 2; }
	$(ENVRUN) env PYFSR_INSTANCE=$(INSTANCE) INTUNE_CONFIG="$(INTUNE_CONFIG)" $(PYTHON) tools/ingestion_setup.py

ingestion: setup
	@test -n "$(INSTANCE)" || { echo "usage: make ingestion INSTANCE=<pyfsr-alias>" >&2; exit 2; }
	$(ENVRUN) env PYFSR_INSTANCE=$(INSTANCE) INTUNE_CONFIG="$(INTUNE_CONFIG)" $(PYTHON) tools/live_ingestion.py $(LIVE_FLAGS)
