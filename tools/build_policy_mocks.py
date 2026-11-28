"""Build mocks for the endpoint-security policy, group and membership ops from live captures.

Input: a captures directory of raw results written by a live run of the ops
(one JSON per call: {ok, op, params, data | error}). Output: mocks/live/<name>.json
(provenance live, the result or error verbatim after sanitising) and
mocks/synthetic/<name>.json (device-present states the lab cannot produce yet;
each names its basis).

Sanitising: display names of groups and policies that are not this suite's
scratch objects are replaced with neutral placeholders; no tenant domain, user,
device name or secret is written. Usage: python tools/build_policy_mocks.py <captures_dir>
"""
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
VERSION = "2.1.0"
OWN = {"SOC Scratch Hardened", "SOC Scratch Block IP", "SOC Scratch Defender AV hardened",
       "SOC Scratch Block IP firewall"}
DEVICE_NAME = re.compile(r"WIN-[A-Z0-9]{6,}|\b[A-Z0-9-]{6,}\.onmicrosoft\.com", re.I)


def sanitise(obj):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in ("displayName", "name") and isinstance(v, str) and v.startswith("SOC Scratch") and v not in OWN:
                v = "SOC Scratch Sample " + hashlib.sha1(v.encode()).hexdigest()[:4]
            elif k in ("displayName", "name") and isinstance(v, str) and not v.startswith("SOC Scratch"):
                pass
            out[k] = sanitise(v)
        return out
    if isinstance(obj, list):
        return [sanitise(x) for x in obj]
    if isinstance(obj, str):
        if "onmicrosoft" in obj.lower():
            return DEVICE_NAME.sub("tenant.example.invalid", obj)
        if re.search(r"\[[0-9a-f-]{36}\]$", obj) and obj.startswith("SOC Scratch "):
            name, _, rest = obj.rpartition(" [")
            if name not in OWN:
                return "SOC Scratch Sample " + hashlib.sha1(name.encode()).hexdigest()[:4] + " [" + rest
        return obj
    return obj


def write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")


def live(cap, tag, out_op=None):
    raw = json.loads((cap / f"{tag}.json").read_text())
    op = out_op or raw["op"].split("_after")[0].split("_bad")[0].split("_empty")[0]
    base = {"provenance": "live", "connector_version": VERSION, "operation": op,
            "params": raw["params"]}
    if raw["ok"]:
        base["result"] = sanitise(raw["data"])
    else:
        base["error"] = {"kind": "connector", "message": raw["error"].split("  Connector ::")[0]}
    return base


def main(cap_dir):
    cap = Path(cap_dir)
    mapping = {
        "list_endpoint_security_policies": "list_endpoint_security_policies",
        "get_endpoint_security_policy": "get_endpoint_security_policy",
        "list_endpoint_security_templates": "list_endpoint_security_templates",
        "get_endpoint_security_policy_options": "get_endpoint_security_policy_options",
        "get_endpoint_security_template_options": "get_endpoint_security_template_options",
        "list_scratch_groups": "list_scratch_groups",
        "get_scratch_group_options": "get_scratch_group_options",
        "list_group_members": "list_group_members",
        "get_entra_device_options": "get_entra_device_options",
        "resolve_entra_device": "resolve_entra_device",
        "get_endpoint_security_policy_status": "get_endpoint_security_policy_status",
        "create_endpoint_security_policy": "create_endpoint_security_policy",
        "delete_endpoint_security_policy": "delete_endpoint_security_policy",
        "assign_endpoint_security_policy": "assign_endpoint_security_policy",
        "unassign_endpoint_security_policy": "unassign_endpoint_security_policy",
        "create_scratch_group": "create_scratch_group",
        "add_device_to_group": "add_device_to_group",
        "remove_device_from_group": "remove_device_from_group",
    }
    for tag, op in mapping.items():
        path = cap / f"{tag}.json"
        if path.exists():
            write(HERE / f"mocks/live/{op}.json", live(cap, tag, op))
    # Live error and refusal envelopes (one per error shape).
    write(HERE / "mocks/live/add_device_to_group_error_404.json",
          live(cap, "add_device_to_group", "add_device_to_group"))
    write(HERE / "mocks/live/get_endpoint_security_policy_error_400.json",
          live(cap, "get_endpoint_security_policy_bad_id", "get_endpoint_security_policy"))
    write(HERE / "mocks/live/create_endpoint_security_policy_refused.json",
          live(cap, "create_endpoint_security_policy_not_scratch", "create_endpoint_security_policy"))
    write(HERE / "mocks/live/delete_endpoint_security_policy_refused.json",
          live(cap, "delete_endpoint_security_policy_not_scratch_policy", "delete_endpoint_security_policy"))
    write(HERE / "mocks/live/list_endpoint_security_policies_error_validation.json",
          live(cap, "list_endpoint_security_policies_bad_top", "list_endpoint_security_policies"))
    synthetic_device_states()


SYNTH_DEVICE = "11111111-1111-4111-8111-111111111111"
SYNTH_GROUP = "22222222-2222-4222-8222-222222222222"
SYNTH_POLICY = "33333333-3333-4333-8333-333333333333"


def synthetic_device_states():
    """Device-present states the lab tenant cannot produce yet (no Entra device, no Intune device)."""
    basis = ("Device-present state: the lab tenant has no Entra device object for the MDE-attached guest yet "
             "(devices list is empty in live captures). Shape and status codes follow Microsoft Graph "
             "(members/$ref returns 204; the report schema is the live non-compliance report).")
    def syn(name, operation, body, status=None):
        doc = {"provenance": "synthetic", "connector_version": VERSION, "operation": operation,
               "basis": basis, "result": body}
        if status:
            doc["http_status"] = status
        write(HERE / f"mocks/synthetic/{name}.json", doc)
    syn("add_device_to_group_success", "add_device_to_group",
        {"groupId": SYNTH_GROUP, "deviceId": SYNTH_DEVICE, "action": "add", "accepted": True}, 204)
    syn("remove_device_from_group_success", "remove_device_from_group",
        {"groupId": SYNTH_GROUP, "deviceId": SYNTH_DEVICE, "action": "remove", "accepted": True}, 204)
    syn("resolve_entra_device_found", "resolve_entra_device",
        {"found": True, "deviceId": SYNTH_DEVICE, "displayName": "SYNTH-WIN-DEVICE-01", "operatingSystem": "Windows"})
    syn("get_entra_device_options_one_device", "get_entra_device_options",
        ["SYNTH-WIN-DEVICE-01 [" + SYNTH_DEVICE + "]"])
    syn("list_group_members_one_device", "list_group_members",
        {"value": [{"id": SYNTH_DEVICE, "displayName": "SYNTH-WIN-DEVICE-01"}], "count": 1})
    syn("get_endpoint_security_policy_status_rows", "get_endpoint_security_policy_status",
        {"policyId": SYNTH_POLICY, "deviceName": "SYNTH-WIN-DEVICE-01", "count": 1,
         "rows": [{"DeviceName": "SYNTH-WIN-DEVICE-01", "PolicyStatus": 3, "PolicyStatusLabel": "error"}],
         "reported": True, "note": "synthetic row: a device with an error state"})


if __name__ == "__main__":
    main(sys.argv[1])
