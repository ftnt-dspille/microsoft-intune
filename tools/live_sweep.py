#!/usr/bin/env python3
"""Live sweep of all 40 operations at the pinned version (2.1.1) on a FortiSOAR box.

Run with pyfsr installed and the box alias in the environment:
    PYFSR_INSTANCE=<alias> LIVE_PARAMS=<params.json> python tools/live_sweep.py

Read-only operations run against the lab tenant. Lab-tenant writes are limited
to one scratch group and one scratch endpoint-security policy, created here,
assigned to that group, then unassigned and deleted. Device-needing operations
are recorded as blocked-on-attach without a call, except get_managed_device_details,
which is called once with a GUID that is not a device, to record the connector's
not-found path that the device lookup playbook branches on.

Writes docs/live-record.json (section "ops", no timestamps) and the local
per-op record with ISO timestamps under LIVE_RUNS_DIR.
"""
import sys
import time
import uuid
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_common as L  # noqa: E402

ROOT = L.ROOT
PLAYBOOKS = ROOT / "playbooks" / "playbooks.yaml"

DEVICE_OPS = [
    "shutdown_device", "recover_passcode_of_device", "clean_windows_device",
    "logout_shared_apple_device_active_user", "reboot_device", "get_managed_device_details",
    "retire_device", "wipe_device", "reset_passcode_of_device", "remote_lock_of_device",
    "request_remote_assistance_of_device", "disable_lost_mode_of_device", "locate_device",
    "bypass_activation_lock_of_device", "delete_user_from_shared_apple_device", "sync_device",
    "windows_defender_scan", "windows_defender_update_signature", "update_windows_device_account",
    "add_device_to_group", "remove_device_from_group",
]


def settings_json(params):
    """The firewall-rule settings the Block IP playbook sends, with the rule IP filled in."""
    for pb in yaml.safe_load(PLAYBOOKS.read_text())["playbooks"]:
        for st in pb["steps"]:
            if st.get("name") == "Create Rule Policy":
                raw = st["params"]["settingsJson"]
                return raw.replace("{{ vars.input.params.remoteIp }}", params["remote_ip"])
    raise SystemExit("Create Rule Policy step not found in playbooks.yaml")


class Sweep:
    def __init__(self, c, params):
        self.c, self.p = c, params
        self.ops, self.local = [], []
        self.group_id = None
        self.policy_id = None

    def record(self, op, status, reason="", error_class=None, started=None):
        self.ops.append({"op": op, "version": L.VERSION, "status": status, "reason": L.sanitise(reason)})
        self.local.append({"op": op, "version": L.VERSION, "status": status, "reason": L.sanitise(reason),
                           "error_class": error_class, "ts": started or L.now_iso()})

    def run(self, op, check, op_params=None, retries=0):
        """Call an operation; pass when check(data) is true. Returns data or None.

        retries re-calls on Request_ResourceNotFound, which Graph returns for a group
        created a moment ago (directory replication lag); the pass reason says so.
        """
        started = L.now_iso()
        attempts = 0
        while True:
            attempts += 1
            try:
                ok, data, msg = L.execute(self.c, self.p, op, op_params)
            except Exception as exc:  # transport or connector exception
                self.record(op, "fail", "{0}: {1}".format(type(exc).__name__, exc), type(exc).__name__, started)
                return None
            if ok or attempts > retries or "Request_ResourceNotFound" not in msg:
                break
            time.sleep(10)
        if not ok:
            self.record(op, "fail", "connector error: " + msg, "connector", started)
            return None
        if not check(data):
            self.record(op, "fail", "output not plausible for the operation", "output", started)
            return None
        note = "passed on attempt {0}: new group not yet visible to Graph (replication lag)".format(attempts) \
            if attempts > 1 else ""
        self.record(op, "pass", note, None, started)
        return data

    def blocked(self, op, reason=L.BLOCKED_NO_DEVICE):
        self.record(op, "blocked", reason)

    def sweep(self):
        p = self.p
        run = self.run
        is_list = lambda d: isinstance(d, list)  # noqa: E731

        run("list_managed_devices", lambda d: isinstance(d, dict) and isinstance(d.get("value"), list)
            and d.get("count") == len(d["value"]))
        run("get_managed_device_options", is_list)
        run("list_endpoint_security_policies", lambda d: isinstance(d, dict) and isinstance(d.get("value"), list),
            {"top": 50})
        tmpl = run("list_endpoint_security_templates",
                   lambda d: isinstance(d, dict) and any(t.get("id") == p["template_id"] for t in d.get("value", [])))
        run("get_endpoint_security_policy_options", is_list)
        run("get_endpoint_security_template_options", is_list)
        run("list_scratch_groups", lambda d: isinstance(d, dict) and isinstance(d.get("value"), list), {"top": 50})
        run("get_scratch_group_options", is_list)
        run("get_entra_device_options", is_list, {"top": 5})
        run("resolve_entra_device", lambda d: isinstance(d, dict) and d.get("found") is False,
            {"deviceName": p["bogus_device_name"]})

        # Lab-tenant scratch objects: one group, one policy, then cleanup of the policy.
        tag = uuid.uuid4().hex[:6]
        gname = "{0} Group {1}".format(p["scratch_name_prefix"], tag)
        grp = run("create_scratch_group", lambda d: isinstance(d, dict) and bool(d.get("id")),
                  {"displayName": gname})
        self.group_id = grp["id"] if grp else None
        gid = self.group_id
        if gid:
            run("list_group_members", lambda d: isinstance(d, dict) and d.get("count") == 0
                and isinstance(d.get("value"), list), {"groupId": gid}, retries=6)
        else:
            for op in ("list_group_members",):
                self.record(op, "blocked", "precondition not met: scratch group was not created")

        pname = "{0} Firewall {1}".format(p["scratch_name_prefix"], tag)
        pol = None
        if tmpl is not None:
            pol = run("create_endpoint_security_policy",
                      lambda d: isinstance(d, dict) and d.get("accepted") is True and bool(d.get("policyId")),
                      {"name": pname, "description": "Scratch sweep policy", "templateId": p["template_id"],
                       "platforms": "windows10", "technologies": "mdm,microsoftSense",
                       "settingsJson": settings_json(p)})
        else:
            self.record("create_endpoint_security_policy", "blocked",
                        "precondition not met: template not listed on the tenant")
        self.policy_id = pol["policyId"] if pol else None
        pid = self.policy_id
        if pid:
            run("get_endpoint_security_policy", lambda d: isinstance(d, dict) and d.get("id") == pid,
                {"policyId": pid})
            run("get_endpoint_security_policy_status",
                lambda d: isinstance(d, dict) and d.get("reported") is True and isinstance(d.get("count"), int),
                {"policyId": pid})
            if gid:
                run("assign_endpoint_security_policy",
                    lambda d: isinstance(d, dict) and d.get("accepted") is True
                    and gid in d.get("assignedGroupIds", []),
                    {"policyId": pid, "groupId": gid})
                run("unassign_endpoint_security_policy",
                    lambda d: isinstance(d, dict) and d.get("accepted") is True
                    and gid not in d.get("assignedGroupIds", []),
                    {"policyId": pid, "groupId": gid})
            else:
                self.record("assign_endpoint_security_policy", "blocked",
                            "precondition not met: scratch group was not created")
                self.record("unassign_endpoint_security_policy", "blocked",
                            "precondition not met: scratch group was not created")
            run("delete_endpoint_security_policy",
                lambda d: isinstance(d, dict) and d.get("accepted") is True, {"policyId": pid})
        else:
            for op in ("get_endpoint_security_policy", "get_endpoint_security_policy_status",
                       "assign_endpoint_security_policy", "unassign_endpoint_security_policy",
                       "delete_endpoint_security_policy"):
                self.record(op, "blocked", "precondition not met: scratch policy was not created")

        run("execute_api_request",
            lambda d: isinstance(d, dict) and d.get("status_code") == 200 and d.get("body") is not None,
            {"endpoint": "/deviceManagement/managedDevices", "query": {"$top": "1"}})

        # Device-needing operations. Only get_managed_device_details is called, against a GUID that is
        # not a device, to record the not-found path the lookup playbook branches on.
        for op in DEVICE_OPS:
            if op == "get_managed_device_details":
                started = L.now_iso()
                try:
                    ok, _, msg = L.execute(self.c, p, op, {"managedDeviceId": p["bogus_device_id"]})
                    path = "not-found path returned a connector error" if not ok else "not-found path returned data"
                    detail = "; " + path + (": " + msg if not ok else "")
                except Exception as exc:
                    detail = "; not-found path raised " + type(exc).__name__
                self.record(op, "blocked", L.BLOCKED_NO_DEVICE + detail, None, started)
            else:
                self.blocked(op)


def main():
    params = L.load_params()
    c = L.client()
    sweep = Sweep(c, params)
    sweep.sweep()
    ops = _dedupe(sweep.ops)
    L.write_tracked("ops", [{"op": r["op"], "version": r["version"], "status": r["status"], "reason": r["reason"]}
                            for r in ops])
    L.write_local("microsoft-intune-v2-runs.json", {
        "connector": L.CONNECTOR, "version": L.VERSION, "ran_at": L.now_iso(),
        "scratch_group_id": sweep.group_id, "scratch_policy_id": sweep.policy_id,
        "ops": sweep.local,
    })
    counts = {}
    for r in ops:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("ops recorded:", len(ops), counts)


def _dedupe(rows):
    """One record per op, first decision wins (an op can be called once in the sweep)."""
    out, seen = [], set()
    for r in rows:
        if r["op"] in seen:
            continue
        seen.add(r["op"])
        out.append(r)
    return out


if __name__ == "__main__":
    main()
