#!/usr/bin/env python3
"""Generate playbooks/ingestion.yaml: the Data Ingestion Wizard collection for Microsoft Intune (v2).

Built from fsr_playbooks.ingestion_template (the framework's three-playbook chain: Init Macros,
Fetch, Ingest). Fully declarative: fetch_connector / fetch_operation make the template emit the
connector's own read-only ``execute_api_request`` Fetch step; the endpoint/query pair carries the
windowed Graph read; no post-processing.

The use case: Intune managed devices become FortiSOAR alerts, one per device -- a compliance
trail a SOC can triage and correlate. The fetch reads devices whose MDM sync re-entered the
window (lastSyncDateTime since the watermark), so a device that syncs -- on its own or through
the connector's device actions (sync_device, ...) -- refreshes its alert in place.

* Fetch is a read-only Graph call under /deviceManagement (the only subtree the connector's
  execute_api_request allows): managedDevices, $filter lastSyncDateTime ge the watermark,
  $top the per-run cap, $select the 13 fields the mapping uses (the exact $select list is
  live-verified against the tenant; a wrong member 400s the whole fetch).
* Create Record upserts an alert per device, keyed on sourceId = "intune-" plus the device id.
  State and status are create-only, so an analyst's triage in FortiSOAR is never reset by a
  later pull; the full device payload rides in sourcedata, and the description carries the
  compliance state and the last MDM sync time.
* severity maps the device complianceState: compliant reads as Low (a healthy device still
  belongs in the trail), noncompliant as High, everything else (unknown, error, conflict,
  notApplicable) as Medium -- noncompliance is the whole reason to look.

Regenerate with the framework's interpreter (it owns the template and the ``yaml`` dumper):

    PYTHONPATH=<framework checkout>:<pyfsr src> \\
        ~/PycharmProjects/fsr-playbook-framework/.venv/bin/python playbooks/ingestion_spec.py

Then run ``playbooks/build.py --instance <box-alias>`` to compile both YAML sources into
playbooks.json (the compile checks the connector step against the box's catalog).
"""
from __future__ import annotations

import json
import pathlib
import sys

import yaml
from fsr_playbooks.ingestion_template import IngestionSpec, _Dumper, ingestion_template

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "ingestion.yaml"
INFO = ROOT / "info.json"

CONNECTOR = "microsoft-intune-v2"
LABEL = "Microsoft Intune (v2)"

# Live-verified $select projection on /deviceManagement/managedDevices (every member accepted:
# Graph 400s the whole request on one unknown property; enrollmentType is NOT a managedDevice
# property even though it reads like one).
DEVICE_SELECT = (
    "id,deviceName,operatingSystem,osVersion,complianceState,lastSyncDateTime,userPrincipalName,"
    "managementState,managedDeviceOwnerType,model,manufacturer,enrolledDateTime,userId"
)

# Synthetic record: the Data Mapping preview and the offline mock both read it. Reserved domains
# and zero GUIDs only; no nulls or booleans (Jinja would render them wrong inside the preview).
SAMPLE_DEVICE = {
    "id": "00000000-0000-0000-0000-000000000000",
    "deviceName": "WIN-SAMPLE",
    "operatingSystem": "Windows",
    "osVersion": "11.0.26100",
    "userPrincipalName": "device-owner@example.invalid",
    "userId": "00000000-0000-0000-0000-000000000000",
    "complianceState": "compliant",
    "lastSyncDateTime": "2026-01-01T00:00:00Z",
    "enrolledDateTime": "2026-01-01T00:00:00Z",
    "managementState": "managed",
    "managedDeviceOwnerType": "company",
    "model": "Virtual Machine",
    "manufacturer": "example",
}

FETCH_COMMENT = (
    "Intune managed devices whose MDM sync re-entered the window: lastSyncDateTime since the "
    "watermark, at most max_items per run (Graph $top; the read is read-only and pinned under "
    "/deviceManagement, the only subtree execute_api_request allows). A device that syncs again "
    "-- on its own, or through a connector device action such as sync_device -- keeps its id and "
    "moves its lastSyncDateTime, so the pull upserts and refreshes the same alert in place. "
    "Create Record keys the alert on intune- plus the device id. State and status are "
    "create-only, so an analyst's triage in FortiSOAR is never reset by a later pull. The window "
    "has no upper bound: the watermark is the lagged clock read before the fetch, so nothing "
    "synced after it is skipped."
)


def build_spec(version: str) -> IngestionSpec:
    return IngestionSpec(
        slug=CONNECTOR,
        label=LABEL,
        module="alerts",
        source_id_field="id",
        records_path="body.value",
        name_template=(
            "Intune managed device {{ vars.item.deviceName | default(vars.item.id, true) }} "
            "({{ vars.item.complianceState | default('unknown') }})"
        ),
        description_template=(
            "Intune managed device {{ vars.item.deviceName | default(vars.item.id, true) }}: "
            "{{ vars.item.operatingSystem | default('') }} {{ vars.item.osVersion | default('') }}, "
            "compliance {{ vars.item.complianceState | default('unknown') }}, management state "
            "{{ vars.item.managementState | default('unknown') }}, owner "
            "{{ vars.item.userPrincipalName | default('unassigned', true) }}, "
            "last MDM sync {{ vars.item.lastSyncDateTime | default('never', true) }}."
        ),
        severity_field="complianceState",
        severity_map={"compliant": "Low", "noncompliant": "High", "unknown": "Medium",
                      "error": "Medium", "conflict": "Medium", "notApplicable": "Low"},
        default_severity="Medium",
        # The intune- prefix keeps this connector's records distinct from every other M365
        # connector's records (FortiSOAR alerts.sourceId is unique across sources).
        source_id_prefix="intune-",
        sample_record=SAMPLE_DEVICE,
        backfill_days=30,
        max_items=500,
        lag_seconds=120,
        version=version,
        collection=f"Sample - {LABEL} Ingestion - {version}",
        fetch_connector=CONNECTOR,
        fetch_operation="execute_api_request",
        fetch_params={
            "endpoint": "/deviceManagement/managedDevices",
            "query": {
                "$filter": "lastSyncDateTime ge {{ vars.window_from }}",
                "$top": "{{ vars.max_items }}",
                "$select": DEVICE_SELECT,
            },
        },
        fetch_comment=FETCH_COMMENT,
    )


def render() -> str:
    """The ingestion collection as YAML text (what ingestion.yaml holds)."""
    version = json.loads(INFO.read_text())["version"]
    doc = ingestion_template(build_spec(version))
    header = (
        f"# Data ingestion playbooks for {LABEL} ({CONNECTOR}).\n"
        "# Generated by playbooks/ingestion_spec.py from fsr_playbooks.ingestion_template\n"
        "# (fetch_connector / fetch_operation / fetch_params on the spec; no post-processing).\n"
        "# Fetch is the connector's execute_api_request: a read-only /deviceManagement/managedDevices\n"
        "# call windowed on lastSyncDateTime; Create Record upserts alerts on intune- plus the device id.\n\n"
    )
    return header + yaml.dump(doc, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100)


def main() -> int:
    OUT.write_text(render(), encoding="utf-8")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
