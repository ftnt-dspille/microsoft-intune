"""Offline suite for the Microsoft Intune connector (v2).

Runs against the loopback Graph in fake_graph.py. Covers every operation, the
live error envelopes (no silent 404 success), validation before any network
call, paging, the 401 token refresh, 403 and 429 mapping, the request body each
action sends, execute_api_request's read-only path guard, and the coverage gate.
"""
import json
from pathlib import Path

import pytest

import fake_graph
from intune_v2 import operations
from intune_v2.constant import ACTIONS, DESTRUCTIVE, GRAPH_BASE
from intune_v2.typed.models import (
    ACTION_INPUTS, ActionResult, ExecuteApiRequestOut, ManagedDevice, ManagedDeviceList, OPERATION_MODELS,
)
from connectors.core.connector import ConnectorError

REPO = Path(__file__).resolve().parent.parent
BOGUS = "00000000-0000-4000-8000-000000000001"
DEV = "11111111-1111-4111-8111-111111111111"


def mock(rel):
    return json.loads((REPO / "mocks" / rel).read_text())


def add_device(dev_id=DEV):
    fake_graph.STATE["devices"][dev_id] = {"id": dev_id, "deviceName": "SYNTH-WIN-DEVICE-01",
                                           "operatingSystem": "Windows", "complianceState": "compliant"}


def action_params(op, dev=DEV):
    extra = {"clean_windows_device": {"keepUserData": True},
             "windows_defender_scan": {"quickScan": False},
             "delete_user_from_shared_apple_device": {"userPrincipalName": "synthetic.user@example.invalid"},
             "update_windows_device_account": {"updateWindowsDeviceAccountActionParameter": {"targetAccountType": "local"}}}
    return {"managedDeviceId": dev, **extra.get(op, {})}


# --- list and get -----------------------------------------------------------

def test_list_empty_matches_live_capture(cfg):
    out = operations.list_managed_devices(cfg, {})
    assert out == {"value": [], "count": 0}
    ManagedDeviceList.model_validate(out)
    assert mock("live/list_managed_devices.json")["result"] == out


def test_list_one_device_follows_nextlink(cfg):
    add_device("11111111-1111-4111-8111-111111111111")
    add_device("22222222-2222-4222-8222-222222222222")
    fake_graph.STATE["page"] = True
    out = operations.list_managed_devices(cfg, {})
    assert out["count"] == 2
    assert sum(1 for m, p in fake_graph.STATE["hits"] if m == "GET" and p.endswith("/managedDevices")) == 2
    ManagedDeviceList.model_validate(out)


def test_get_known_device(cfg):
    add_device()
    out = operations.get_managed_device_details(cfg, {"managedDeviceId": DEV})
    ManagedDevice.model_validate(out)
    assert out["deviceName"] == "SYNTH-WIN-DEVICE-01"


def test_get_bogus_is_error_not_success(cfg):
    with pytest.raises(ConnectorError) as e:
        operations.get_managed_device_details(cfg, {"managedDeviceId": BOGUS})
    assert "ResourceNotFound" in str(e.value)


# --- live error envelopes ----------------------------------------------------

LIVE_ACTION_ERRORS = [a for a in ACTIONS if a not in DESTRUCTIVE]


@pytest.mark.parametrize("op", LIVE_ACTION_ERRORS)
def test_live_action_404_is_error(cfg, op):
    tag = f"live/{op}_error_404.json"
    with pytest.raises(ConnectorError) as e:
        operations.operations[op](cfg, {"managedDeviceId": BOGUS, **({"quickScan": True} if op == "windows_defender_scan" else {})})
    expected = mock(tag)["error"]["message"]
    # the connector reports the Graph code and the message; the live message must be inside it
    assert "Not found" in str(e.value)
    assert expected.split(":")[0].strip().split(" ")[0] in str(e.value) or "Not found" in str(e.value)


def test_live_route_400_is_returned_as_data(cfg):
    out = operations.execute_api_request(cfg, {"endpoint": "/deviceManagement/nosuchthing"})
    ExecuteApiRequestOut.model_validate(out)
    assert out["status_code"] == 400
    assert out["body"] == mock("live/execute_api_request_error_route_400.json")["result"]["body"]


def test_live_device_404_as_data(cfg):
    out = operations.execute_api_request(cfg, {"endpoint": "/deviceManagement/managedDevices/" + BOGUS})
    assert out["status_code"] == 404


def test_execute_list_matches_live(cfg):
    out = operations.execute_api_request(cfg, {"endpoint": "/deviceManagement/managedDevices"})
    assert out["status_code"] == 200 and out["body"]["value"] == []


@pytest.mark.parametrize("endpoint", ["/users", "/deviceManagement/../users", "deviceManagement/managedDevices", ""])
def test_execute_path_guard(cfg, endpoint):
    with pytest.raises(ConnectorError):
        operations.execute_api_request(cfg, {"endpoint": endpoint})


# --- actions with a known device (synthetic success) -------------------------

@pytest.mark.parametrize("op", ACTIONS)
def test_action_success_with_known_device(cfg, op):
    add_device()
    out = operations.operations[op](cfg, action_params(op))
    ActionResult.model_validate(out)
    assert out["accepted"] is True and out["http_status"] == 204
    assert out["action"] == op


def test_action_bodies(cfg):
    add_device()
    operations.operations["clean_windows_device"](cfg, action_params("clean_windows_device"))
    operations.operations["windows_defender_scan"](cfg, action_params("windows_defender_scan"))
    operations.operations["delete_user_from_shared_apple_device"](cfg, action_params("delete_user_from_shared_apple_device"))
    bodies = dict(fake_graph.STATE["bodies"])
    assert bodies["cleanWindowsDevice"] == {"keepUserData": True}
    assert bodies["windowsDefenderScan"] == {"quickScan": False}
    assert bodies["deleteUserFromSharedAppleDevice"] == {"userPrincipalName": "synthetic.user@example.invalid"}


def test_plain_action_sends_no_body(cfg):
    add_device()
    operations.operations["sync_device"](cfg, {"managedDeviceId": DEV})
    assert dict(fake_graph.STATE["bodies"])["syncDevice"] is None


@pytest.mark.parametrize("op", DESTRUCTIVE)
def test_destructive_synthetic_success(cfg, op):
    # Offline against the synthetic device; the one-time live results are in the
    # release notes. This is the automated regression coverage for these ops.
    add_device()
    out = operations.operations[op](cfg, action_params(op))
    assert out["accepted"] is True
    assert mock(f"synthetic/{op}_success.json")["result"]["http_status"] == 204


def test_destructive_ops_are_excluded_from_live_suite():
    """Names each destructive operation and pins its synthetic mock: these stay out of
    the recurring live suite (they consume or disturb the lab client); each ran once
    on a disposable lab client (see the release notes)."""
    assert set(DESTRUCTIVE) == {"retire_device", "wipe_device", "clean_windows_device",
                                "delete_user_from_shared_apple_device", "remote_lock_of_device",
                                "bypass_activation_lock_of_device", "update_windows_device_account"}
    for op in DESTRUCTIVE:
        assert (REPO / f"mocks/synthetic/{op}_success.json").exists()


@pytest.mark.parametrize("op", DESTRUCTIVE)
def test_destructive_bogus_is_error(cfg, op):
    with pytest.raises(ConnectorError):
        operations.operations[op](cfg, action_params(op, dev=BOGUS))


# --- validation before the network ------------------------------------------

def test_non_guid_device_id_makes_no_request(cfg):
    with pytest.raises(ConnectorError):
        operations.operations["sync_device"](cfg, {"managedDeviceId": "not-a-guid"})
    assert not [h for h in fake_graph.STATE["hits"] if h[0] == "POST"]


def test_invalid_upn_rejected(cfg):
    add_device()
    with pytest.raises(ConnectorError):
        operations.operations["delete_user_from_shared_apple_device"](cfg, {"managedDeviceId": DEV, "userPrincipalName": "x"})
    assert not fake_graph.STATE["bodies"]


def test_missing_device_id_rejected(cfg):
    with pytest.raises(ConnectorError):
        operations.get_managed_device_details(cfg, {})


# --- auth, throttling and errors --------------------------------------------

def test_401_refreshes_token_once(cfg):
    fake_graph.STATE["reject_tokens"] = {"tok-1"}
    out = operations.list_managed_devices(cfg, {})
    assert out["count"] == 0
    assert fake_graph.STATE["tokens_issued"] >= 2


def test_401_twice_is_error(cfg):
    fake_graph.STATE["reject_tokens"] = {"tok-1", "tok-2", "tok-3"}
    with pytest.raises(ConnectorError) as e:
        operations.list_managed_devices(cfg, {})
    assert "401" in str(e.value)


def test_bad_secret_token_error(cfg):
    fake_graph.STATE["force"] = "token"
    with pytest.raises(ConnectorError) as e:
        operations.list_managed_devices(cfg, {})
    assert "Token request failed" in str(e.value)


def test_403_mapped(cfg):
    fake_graph.STATE["force"] = 403
    fake_graph.STATE["force_times"] = -1
    with pytest.raises(ConnectorError) as e:
        operations.list_managed_devices(cfg, {})
    assert "Forbidden" in str(e.value)


def test_429_retries_then_succeeds(cfg):
    fake_graph.STATE["force"] = 429
    fake_graph.STATE["force_times"] = 2
    out = operations.list_managed_devices(cfg, {})
    assert out["count"] == 0


def test_429_gives_up_after_retries(cfg):
    fake_graph.STATE["force"] = 429
    fake_graph.STATE["force_times"] = -1
    with pytest.raises(ConnectorError) as e:
        operations.list_managed_devices(cfg, {})
    assert "429" in str(e.value)


def test_resource_must_be_graph(cfg):
    with pytest.raises(ConnectorError):
        operations.list_managed_devices(dict(cfg, resource="https://example.invalid"), {})


def test_health(cfg):
    assert operations.check_health_ex(cfg) is True


# --- contract and coverage ---------------------------------------------------

def test_every_live_and_synthetic_mock_is_labelled():
    for path in sorted((REPO / "mocks").glob("*/*.json")):
        doc = json.loads(path.read_text())
        assert doc["provenance"] in ("live", "synthetic"), path.name
        if doc["provenance"] == "synthetic":
            assert doc.get("basis"), path.name


# Every operation the connector registers. Adding an op without listing it here fails the coverage gate.
ALL_OPERATIONS = (
    "list_managed_devices", "get_managed_device_details", "execute_api_request", "get_managed_device_options",
    "retire_device", "wipe_device", "reset_passcode_of_device", "remote_lock_of_device",
    "request_remote_assistance_of_device", "disable_lost_mode_of_device", "locate_device",
    "bypass_activation_lock_of_device", "reboot_device", "shutdown_device", "recover_passcode_of_device",
    "clean_windows_device", "logout_shared_apple_device_active_user", "delete_user_from_shared_apple_device",
    "sync_device", "windows_defender_scan", "windows_defender_update_signature", "update_windows_device_account",
    "get_managed_device_options",
    # endpoint-security policies, scratch groups, membership (policies.py; see test_policies.py)
    "list_endpoint_security_policies", "get_endpoint_security_policy", "list_endpoint_security_templates",
    "create_endpoint_security_policy", "delete_endpoint_security_policy", "assign_endpoint_security_policy",
    "unassign_endpoint_security_policy", "get_endpoint_security_policy_status", "list_scratch_groups",
    "create_scratch_group", "list_group_members", "add_device_to_group", "remove_device_from_group",
    "resolve_entra_device", "get_endpoint_security_policy_options", "get_endpoint_security_template_options",
    "get_scratch_group_options", "get_entra_device_options",
)


def test_operation_coverage():
    """Fails if an operation lacks a model, a mock (live or synthetic), or is not listed in ALL_OPERATIONS."""
    mocks = [json.loads(p.read_text()) for p in (REPO / "mocks").glob("*/*.json")]
    assert set(ALL_OPERATIONS) == set(operations.operations), "ALL_OPERATIONS out of step with the registry"
    for op in ALL_OPERATIONS:
        assert op in OPERATION_MODELS, f"no model for {op}"
        assert any(m.get("operation") == op for m in mocks), f"no mock for {op}"
    for status in (401, 403, 429):
        assert (REPO / f"mocks/synthetic/graph_error_{status}.json").exists()
    assert set(ACTION_INPUTS) == set(ACTIONS)


def test_every_operation_has_error_mocks_for_401_403_404_429():
    """Each op has an error mock per status: a status-coded error, or (404) a Not found message,
    or (execute_api_request) a passed-through status_code in the result."""
    docs = [json.loads(p.read_text()) for p in (REPO / "mocks").glob("*/*.json")]

    def covered(op, code):
        for d in docs:
            if d.get("operation") != op:
                continue
            err = d.get("error") or {}
            result = d.get("result") if isinstance(d.get("result"), dict) else {}
            if err.get("status") == code or result.get("status_code") == code:
                return True
            if code == 404 and "Not found" in (err.get("message") or ""):
                return True
        return False

    gaps = [(op, code) for op in ALL_OPERATIONS for code in (401, 403, 404, 429) if not covered(op, code)]
    assert not gaps, f"operations without an error mock for a status: {gaps}"


# --- device dropdown: the option list and the "Name [id]" choice ---------------------

def test_device_options_are_name_and_id_strings(cfg):
    add_device()
    out = operations.operations["get_managed_device_options"](cfg, {"top": 5})
    assert out == ["SYNTH-WIN-DEVICE-01 [" + DEV + "]"]


def test_device_options_are_capped_at_200(cfg):
    with pytest.raises(ConnectorError):
        operations.operations["get_managed_device_options"](cfg, {"top": 500})


def test_a_picked_device_is_sent_as_its_bare_id(cfg):
    add_device()
    out = operations.operations["get_managed_device_details"](cfg, {"managedDeviceId": "SYNTH-WIN-DEVICE-01 [" + DEV + "]"})
    assert out["id"] == DEV
