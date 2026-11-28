"""Playbook checks.

- Every connector step's mock_result validates against its operation's output model.
- Each decision's branch condition evaluates correctly on the mock data (offline
  branches: device present, device found) and on the live result (empty inventory,
  device not found).
- The compiled JSON is present and carries every playbook.
"""
import json
from pathlib import Path

import jinja2
import pytest
import yaml

from intune_v2.typed.models import OPERATION_MODELS, ManagedDevice, ManagedDeviceList, ActionResult

REPO = Path(__file__).resolve().parent.parent


def _pbs():
    return yaml.safe_load((REPO / "playbooks/playbooks.yaml").read_text())["playbooks"]


def _connector_steps():
    for pb in _pbs():
        for st in pb["steps"]:
            if st.get("type") == "connector":
                yield pb["name"], st


def test_connector_steps_present():
    assert len(list(_connector_steps())) == 3


@pytest.mark.parametrize("pb,step", list(_connector_steps()), ids=lambda x: x["name"] if isinstance(x, dict) else x)
def test_mock_result_matches_model(pb, step):
    op = step["operation"]
    _, out_model = OPERATION_MODELS[op]
    out_model.model_validate(step["mock_result"]["data"])


def _when(pb_name, display):
    for pb in _pbs():
        if pb["name"] != pb_name:
            continue
        for st in pb["steps"]:
            if st.get("type") == "decision":
                for cond in st.get("conditions", []):
                    if cond["display"] == display:
                        return cond["when"]
    raise AssertionError(f"no condition {display} in {pb_name}")


env = jinja2.Environment(undefined=jinja2.StrictUndefined)


def _render(expr, steps):
    tpl = expr.strip().strip('"').strip("{}").strip()
    return env.from_string("{{ " + tpl + " }}").render(vars={"steps": steps, "input": {"params": {}}}).strip()


def test_inventory_empty_branch_live():
    live = json.loads((REPO / "mocks/live/list_managed_devices.json").read_text())["result"]
    steps = {"List_Devices": {"data": live}}
    assert _render(_when("Intune - Inventory check", "no devices"), steps) == "True"


def test_inventory_devices_present_branch_offline():
    mock = {"value": [{"id": "x"}], "count": 1}
    steps = {"List_Devices": {"data": mock}}
    assert _render(_when("Intune - Inventory check", "no devices"), steps) == "False"


def test_device_found_branch_offline():
    steps = {"Get_Device": {"data": {"id": "11111111-1111-4111-8111-111111111111"}}}
    expr = _when("Intune - Device lookup and sync", "found")
    assert _render(expr, steps) == "True"


def test_device_not_found_branch_live():
    # The live get returned an error (ignore_errors), so the step has no data.
    expr = _when("Intune - Device lookup and sync", "found")
    assert _render(expr, {"Get_Device": {}}) == "False"


def test_compiled_json_present_and_in_sync():
    doc = json.loads((REPO / "playbooks/playbooks.json").read_text())
    text = json.dumps(doc)
    for pb in _pbs():
        assert pb["name"] in text, f"{pb['name']} missing from playbooks.json; rebuild with playbooks/build.py"
