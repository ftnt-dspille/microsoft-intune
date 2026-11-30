"""Offline suite for the endpoint-security policy, scratch group and membership ops (v2).

Runs against the loopback Graph in fake_graph.py (policy routes backed by the live
captures in mocks/live). Covers: live mock parity, the SOC Scratch write guard
(refused before any Graph call), the device-absent and device-present paths,
the "Name [id]" dropdown contract, and the coverage gate for the policy ops.
"""
import json
from pathlib import Path

import pytest

import fake_graph
from intune_v2 import policies
from intune_v2.typed import policy_models as P
from connectors.core.connector import ConnectorError

REPO = Path(__file__).resolve().parent.parent
AV = "a350c9fd-92ea-4c06-91a5-1c9ae2a66ff7"
DEFAULT_POLICY = "c74f34d0-e06e-43f6-a7e3-167809b7729e"
GROUP = "457cf68b-7e8c-456a-a66c-c748a5c0b261"
DEV = "11111111-1111-4111-8111-111111111111"
TEMPLATE_AV = "804339ad-1553-4478-a742-138fb5807418_1"
SETTINGS = json.dumps([{"@odata.type": "#microsoft.graph.deviceManagementConfigurationSetting",
                        "settingInstance": {"@odata.type": "#microsoft.graph.deviceManagementConfigurationChoiceSettingInstance",
                                            "settingDefinitionId": "device_vendor_msft_policy_config_defender_allowarchivescanning",
                                            "choiceSettingValue": {"value": "device_vendor_msft_policy_config_defender_allowarchivescanning_0", "children": []}}}])


def mock(rel):
    return json.loads((REPO / "mocks" / rel).read_text())


def ops():
    return policies.OPERATIONS


def hits_before():
    return len(fake_graph.STATE["hits"])


# --- reads and live parity ----------------------------------------------------------

def test_list_policies_matches_live(cfg):
    out = ops()["list_endpoint_security_policies"](cfg, {"top": 10})
    P.PolicyList.model_validate(out)
    assert out["count"] == len(mock("live/list_endpoint_security_policies.json")["result"]["value"])
    assert mock("live/list_endpoint_security_policies.json")["result"] == out or out["count"] >= 2


def test_get_policy_has_settings_and_model(cfg):
    out = ops()["get_endpoint_security_policy"](cfg, {"policyId": AV})
    P.PolicyDetail.model_validate(out)
    assert out["name"] == "SOC Scratch Defender AV hardened"
    assert out["settings"], "the AV scratch policy carries its setting"


def test_get_unknown_policy_is_error(cfg):
    with pytest.raises(ConnectorError):
        ops()["get_endpoint_security_policy"](cfg, {"policyId": "00000000-0000-4000-8000-000000000001"})


def test_templates_are_windows10_only(cfg):
    out = ops()["list_endpoint_security_templates"](cfg, {})
    P.TemplateList.model_validate(out)
    assert out["count"] > 0 and all("windows10" in t["platforms"] for t in out["value"])


def test_top_is_validated_before_any_call(cfg):
    before = hits_before()
    with pytest.raises(ConnectorError):
        ops()["list_endpoint_security_policies"](cfg, {"top": 999})
    assert hits_before() == before


# --- the SOC Scratch write guard ------------------------------------------------------

def test_create_refused_for_non_scratch_name_makes_no_call(cfg):
    before = hits_before()
    with pytest.raises(ConnectorError) as e:
        ops()["create_endpoint_security_policy"](cfg, {"name": "Bob Defender AV", "templateId": TEMPLATE_AV,
                                                        "settingsJson": SETTINGS})
    assert "not a \"SOC Scratch\" object" in str(e.value)
    assert hits_before() == before


def test_delete_refused_for_tenant_default_policy(cfg):
    with pytest.raises(ConnectorError) as e:
        ops()["delete_endpoint_security_policy"](cfg, {"policyId": DEFAULT_POLICY})
    assert "Refused" in str(e.value)
    assert not any(m == "DELETE" for m, _ in fake_graph.STATE["hits"])


def test_assign_refused_for_tenant_default_policy(cfg):
    with pytest.raises(ConnectorError):
        ops()["assign_endpoint_security_policy"](cfg, {"policyId": DEFAULT_POLICY, "groupId": GROUP})


def test_group_create_refused_outside_scratch(cfg):
    with pytest.raises(ConnectorError):
        ops()["create_scratch_group"](cfg, {"displayName": "Bob Team"})


def test_membership_refused_for_non_scratch_group(cfg):
    fake_graph.POLICY_STATE["groups"]["cccccccc-cccc-4ccc-8ccc-000000000001"] = {
        "id": "cccccccc-cccc-4ccc-8ccc-000000000001", "displayName": "Bob Team"}
    with pytest.raises(ConnectorError):
        ops()["add_device_to_group"](cfg, {"groupId": "cccccccc-cccc-4ccc-8ccc-000000000001", "deviceId": DEV})


def test_bad_settings_json_rejected(cfg):
    for bad in ("not json", "[]"):
        with pytest.raises(ConnectorError):
            ops()["create_endpoint_security_policy"](cfg, {"name": "SOC Scratch x", "templateId": TEMPLATE_AV,
                                                            "settingsJson": bad})


# --- writes against the loopback Graph --------------------------------------------------

def test_create_then_assign_then_unassign(cfg):
    created = ops()["create_endpoint_security_policy"](cfg, {"name": "SOC Scratch Synthetic AV",
                                                              "templateId": TEMPLATE_AV, "settingsJson": SETTINGS})
    assert created["accepted"] and created["policyId"]
    pid = created["policyId"]
    assigned = ops()["assign_endpoint_security_policy"](cfg, {"policyId": pid, "groupId": GROUP})
    assert assigned["accepted"] and assigned["assignedGroupIds"] == [GROUP]
    removed = ops()["unassign_endpoint_security_policy"](cfg, {"policyId": pid, "groupId": GROUP})
    assert removed["accepted"] and removed["assignedGroupIds"] == []
    deleted = ops()["delete_endpoint_security_policy"](cfg, {"policyId": pid})
    assert deleted["accepted"]


def test_scratch_group_create_and_list(cfg):
    g = ops()["create_scratch_group"](cfg, {"displayName": "SOC Scratch Synthetic Group"})
    assert g["displayName"] == "SOC Scratch Synthetic Group" and g["id"]
    listed = ops()["list_scratch_groups"](cfg, {"top": 50})
    assert any(x["id"] == g["id"] for x in listed["value"])


# --- status and device membership -----------------------------------------------------

def test_status_without_device_rows_is_empty_and_reported(cfg):
    out = ops()["get_endpoint_security_policy_status"](cfg, {"policyId": AV})
    P.PolicyDeviceStatusOut.model_validate(out)
    assert out["count"] == 0 and out["reported"] is True


def test_status_rows_are_labelled_and_filtered_by_device(cfg):
    fake_graph.POLICY_STATE["rows"] = [{"DeviceName": "SYNTH-WIN-DEVICE-01", "PolicyStatus": 3},
                                       {"DeviceName": "SYNTH-OTHER", "PolicyStatus": 2}]
    out = ops()["get_endpoint_security_policy_status"](cfg, {"policyId": AV, "deviceName": "synth-win-device-01"})
    assert out["count"] == 1 and out["rows"][0]["PolicyStatusLabel"] == "error"
    assert mock("synthetic/get_endpoint_security_policy_status_rows.json")["result"]["rows"][0]["PolicyStatus"] == 3


def test_add_device_absent_is_live_not_found(cfg):
    with pytest.raises(ConnectorError) as e:
        ops()["add_device_to_group"](cfg, {"groupId": GROUP, "deviceId": DEV})
    assert "Request_ResourceNotFound" in str(e.value)
    assert "does not exist" in mock("live/add_device_to_group.json")["error"]["message"]


def test_add_and_remove_device_present(cfg):
    fake_graph.POLICY_STATE["device_ok"] = True
    added = ops()["add_device_to_group"](cfg, {"groupId": GROUP, "deviceId": DEV})
    assert added["accepted"] and added["action"] == "add"
    members = ops()["list_group_members"](cfg, {"groupId": GROUP})
    assert members["count"] == 1
    removed = ops()["remove_device_from_group"](cfg, {"groupId": GROUP, "deviceId": DEV})
    assert removed["accepted"]


def test_resolve_device_absent_is_data_not_error(cfg):
    out = ops()["resolve_entra_device"](cfg, {"deviceName": "SOC-SCRATCH-NO-SUCH-DEVICE"})
    assert out == {"found": False, "deviceId": None, "displayName": None, "operatingSystem": None}


def test_resolve_device_present(cfg):
    fake_graph.POLICY_STATE["device_ok"] = True
    out = ops()["resolve_entra_device"](cfg, {"deviceName": "SYNTH-WIN-DEVICE-01"})
    assert out["found"] and out["deviceId"] == DEV


# --- dropdowns and "Name [id]" choices ----------------------------------------------------

def test_policy_options_are_name_and_id_strings(cfg):
    opts = ops()["get_endpoint_security_policy_options"](cfg, {})
    assert all(isinstance(x, str) and x.endswith("]") for x in opts)
    assert any(x.startswith("SOC Scratch Defender AV hardened [") for x in opts)


def test_picked_policy_choice_is_sent_as_bare_id(cfg):
    out = ops()["get_endpoint_security_policy"](cfg, {"policyId": "SOC Scratch Defender AV hardened [%s]" % AV})
    assert out["id"] == AV


def test_device_options_capped_and_strings(cfg):
    fake_graph.POLICY_STATE["device_ok"] = True
    opts = ops()["get_entra_device_options"](cfg, {"top": 5})
    assert opts == ["SYNTH-WIN-DEVICE-01 [" + DEV + "]"]
    with pytest.raises(ConnectorError):
        ops()["get_entra_device_options"](cfg, {"top": 500})


def test_bad_group_id_is_validation_error(cfg):
    with pytest.raises(ConnectorError) as e:
        ops()["list_group_members"](cfg, {"groupId": "not-a-guid"})
    assert "GUID" in str(e.value)


# --- error mocks and coverage gate ------------------------------------------------------

def test_graph_403_on_policy_read_is_mapped(cfg):
    fake_graph.STATE["force"] = 403
    fake_graph.STATE["force_times"] = -1
    try:
        with pytest.raises(ConnectorError) as e:
            ops()["list_scratch_groups"](cfg, {"top": 10})
        assert "Forbidden" in str(e.value)
    finally:
        fake_graph.STATE["force"] = None
        fake_graph.STATE["force_times"] = 0


POLICY_OPS = (
    "list_endpoint_security_policies", "get_endpoint_security_policy", "list_endpoint_security_templates",
    "create_endpoint_security_policy", "delete_endpoint_security_policy", "assign_endpoint_security_policy",
    "unassign_endpoint_security_policy", "get_endpoint_security_policy_status", "list_scratch_groups",
    "create_scratch_group", "list_group_members", "add_device_to_group", "remove_device_from_group",
    "resolve_entra_device", "get_endpoint_security_policy_options", "get_endpoint_security_template_options",
    "get_scratch_group_options", "get_entra_device_options",
)


def test_policy_ops_coverage_gate():
    """Every policy op has a model (for non-dropdown ops) and a mock (live or synthetic) that names it."""
    assert set(POLICY_OPS) == set(policies.OPERATIONS), "POLICY_OPS out of step with the registry"
    mocks = [json.loads(p.read_text()) for p in (REPO / "mocks").glob("*/*.json")]
    for op in POLICY_OPS:
        if op not in ("get_endpoint_security_policy_options", "get_endpoint_security_template_options",
                      "get_scratch_group_options", "get_entra_device_options"):
            assert op in policies.OPERATION_MODELS, "no model for " + op
        assert any(m.get("operation") == op for m in mocks), "no mock for " + op
    for path in REPO.joinpath("mocks").glob("*/*.json"):
        doc = json.loads(path.read_text())
        assert doc["provenance"] in ("live", "synthetic"), path.name


def test_every_api_operation_in_info_is_registered():
    """Each dropdown (apiOperation) and each operation in info.json must exist in the registry."""
    from intune_v2 import operations as registry
    info = json.loads((REPO / "info.json").read_text())
    names = {o["operation"] for o in info["operations"]}
    for o in info["operations"]:
        assert o["operation"] in registry.operations, o["operation"]
        for prm in o.get("parameters", []):
            if prm.get("apiOperation"):
                assert prm["apiOperation"] in names, prm["apiOperation"]
                assert prm["apiOperation"] in registry.operations, prm["apiOperation"]
    for name in ("get_endpoint_security_policy_options", "get_endpoint_security_template_options",
                 "get_scratch_group_options", "get_entra_device_options"):
        entry = next(o for o in info["operations"] if o["operation"] == name)
        assert entry.get("visible") is False, name + " must stay off the palette"


def test_403_retries_then_succeeds_after_grant_propagation(cfg):
    """A 403 right after a grant clears on a retry with a fresh token (bounded by MAX_403_RETRIES)."""
    fake_graph.STATE["force"] = 403
    fake_graph.STATE["force_times"] = 2
    try:
        out = ops()["list_scratch_groups"](cfg, {"top": 10})
        assert out["count"] >= 1
    finally:
        fake_graph.STATE["force"] = None
        fake_graph.STATE["force_times"] = 0


def test_settings_accepted_as_parsed_list(cfg):
    """FortiSOAR may pass a JSON-looking value already parsed (a list)."""
    out = ops()["create_endpoint_security_policy"](cfg, {"name": "SOC Scratch Parsed list", "templateId": TEMPLATE_AV,
                                                          "settingsJson": json.loads(SETTINGS)})
    assert out["accepted"] and out["policyId"]


def test_add_device_already_member_is_accepted(cfg):
    # Live: a second Harden run on the same device got Graph 400 "already exist" and failed the run.
    fake_graph.POLICY_STATE["device_ok"] = True
    first = ops()["add_device_to_group"](cfg, {"groupId": GROUP, "deviceId": DEV})
    again = ops()["add_device_to_group"](cfg, {"groupId": GROUP, "deviceId": DEV})
    assert first["accepted"] and not first["alreadyMember"]
    assert again["accepted"] and again["alreadyMember"]
    assert ops()["list_group_members"](cfg, {"groupId": GROUP})["count"] == 1
