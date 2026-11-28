#!/usr/bin/env python3
"""Live run of every playbook branch on a FortiSOAR box at the pinned version (2.1.1).

Run with pyfsr installed and the box alias in the environment:
    PYFSR_INSTANCE=<alias> LIVE_PARAMS=<params.json> python tools/live_playbooks.py

The collection (playbooks/playbooks.yaml, compiled to playbooks/playbooks.json)
must already be deployed on the box under its name. Each branch that needs no
enrolled device runs once and is decided by the terminal step that finished.
Branches that need a device are recorded blocked-on-attach without a run.
Scratch objects: the scratch group from the ops sweep (LIVE_RUNS_DIR record)
and the scratch policy the Block IP playbook creates. Nothing is assigned to a
real user or device.

Writes docs/live-record.json (section "branches", no timestamps) and a local
record with run pks and per-step status under LIVE_RUNS_DIR.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_common as L  # noqa: E402

COLLECTION = "SOC Use Cases - Microsoft Intune v2 (lab)"
NO_DEVICE = L.BLOCKED_NO_DEVICE

INVENTORY = "Intune - Inventory check"
LOOKUP = "Intune - Device lookup and sync"
HARDEN = "Harden endpoint on incident"
BLOCK_IP = "Block IP on endpoint firewall"

# Steps whose error is the branch condition (ignore_errors in the playbook), per playbook.
IGNORED_ERRORS = {LOOKUP: {"Get Device"}}

# (playbook, terminal branch step, run needed?, blocked reason when not run)
BRANCHES = [
    (INVENTORY, "No Enrolled Devices", True, None),
    (INVENTORY, "Devices Present", False, NO_DEVICE + "; branch needs at least one device in the inventory"),
    (LOOKUP, "Device Not Found", True, None),
    (LOOKUP, "Sync Requested", False, NO_DEVICE + "; branch needs a found device to sync"),
    (HARDEN, "Device Not Found", True, None),
    (HARDEN, "Policy Clean", False, NO_DEVICE + "; branch needs an Entra device in the group and a policy status read"),
    (HARDEN, "Policy Reported Problem", False,
     NO_DEVICE + "; branch needs a non-compliance row for a device"),
    (BLOCK_IP, "Rule Assigned", True, None),
    (BLOCK_IP, "Policy Reported Problem", False,
     NO_DEVICE + "; branch needs a non-compliance row for a device"),
]


def playbook_uuids(c):
    out = {}
    for name in {b[0] for b in BRANCHES}:
        rows = c.playbooks.list(name=name, limit=5)
        if len(rows) != 1:
            sys.exit("expected one playbook named {0!r} on the box, found {1}".format(name, len(rows)))
        out[name] = rows[0]["uuid"]
    return out


def scratch_group_id():
    path = L.runs_dir() / "microsoft-intune-v2-runs.json"
    return json.loads(path.read_text())["scratch_group_id"]


def block_ip_policy_id(c, params):
    """The policy the Block IP playbook created, found by its name on the tenant (read-only)."""
    ok, data, msg = L.execute(c, params, "list_endpoint_security_policies", {"top": 200})
    if not ok:
        raise RuntimeError("list_endpoint_security_policies failed: " + msg)
    want = "SOC Scratch Block " + params["remote_ip"]
    hits = [p["id"] for p in data.get("value", []) if p.get("name") == want]
    if not hits:
        raise RuntimeError("no scratch policy named for the rule IP on the tenant")
    return hits[-1]


def run_playbook(c, uuid, env):
    rr = c.playbooks.run_and_wait(playbook_uuid=uuid, env=env, timeout=300, poll_interval=3)
    steps = [{"name": s.get("name"), "status": s.get("status")} for s in (rr.steps or [])]
    return rr, steps


def main():
    params = L.load_params()
    c = L.client()
    uuids = playbook_uuids(c)
    group = scratch_group_id()
    bogus_id = params["bogus_device_id"]
    bogus_name = params["bogus_device_name"]

    results, local = [], []
    runs = {}  # playbook name -> (pk, steps)

    def record(pb, branch, status, reason="", pk=None, steps=None, started=None):
        results.append({"playbook": pb, "branch": branch, "status": status, "run_pk": pk,
                        "reason": L.sanitise(reason)})
        local.append({"playbook": pb, "branch": branch, "status": status, "run_pk": pk,
                      "reason": L.sanitise(reason), "steps": steps or [], "ts": started or L.now_iso()})

    def env_for(pb):
        if pb == INVENTORY:
            return {}
        if pb == LOOKUP:
            return {"managedDeviceId": bogus_id}
        if pb == HARDEN:
            return {"deviceName": bogus_name, "groupId": group, "policyId": runs["policy"]}
        if pb == BLOCK_IP:
            return {"remoteIp": params["remote_ip"], "groupId": group}
        raise KeyError(pb)

    # Block IP first: Harden needs the policy id that the Block IP playbook creates.
    order = [INVENTORY, LOOKUP, BLOCK_IP, HARDEN]
    for pb in order:
        wanted = [b for b in BRANCHES if b[0] == pb and b[2]]
        if not wanted:
            continue
        started = L.now_iso()
        try:
            if pb == HARDEN:
                runs["policy"] = block_ip_policy_id(c, params)
            rr, steps = run_playbook(c, uuids[pb], env_for(pb))
        except Exception as exc:
            for _, branch, _, _ in wanted:
                record(pb, branch, "fail", "{0}: {1}".format(type(exc).__name__, exc), started=started)
            continue
        finished = {s["name"] for s in steps if s["status"] == "finished"}
        errored = {s["name"] for s in steps if "error" in str(s["status"])}
        # Get Device is ignore_errors: its not-found error is the branch condition, not a run failure.
        tolerated = IGNORED_ERRORS.get(pb, set())
        run_ok = rr.status in ("finished", "finished with error") and not (errored - tolerated) and not rr.failure
        for _, branch, _, _ in wanted:
            reached = branch in finished
            status = "pass" if (run_ok and reached) else "fail"
            reason = "" if status == "pass" else (
                "run {0}: {1}; terminal step not reached".format(rr.status, rr.failure or "no failure text"))
            if status == "pass" and errored:
                reason = "; ".join("{0} returned its not-found error (ignore_errors)".format(n) for n in sorted(errored))
            record(pb, branch, status, reason, pk=rr.pk, steps=steps, started=started)
        runs[pb] = (rr.pk, steps)

    for pb, branch, needs_run, reason in BRANCHES:
        if not needs_run:
            record(pb, branch, "blocked", reason)

    # Keep the tracked order of BRANCHES.
    order_index = {(b[0], b[1]): i for i, b in enumerate(BRANCHES)}
    results.sort(key=lambda r: order_index[(r["playbook"], r["branch"])])
    local.sort(key=lambda r: order_index[(r["playbook"], r["branch"])])

    L.write_tracked("branches", [{k: r[k] for k in ("playbook", "branch", "status", "run_pk", "reason")}
                                 for r in results])
    L.write_local("microsoft-intune-v2-playbook-runs.json", {
        "connector": L.CONNECTOR, "version": L.VERSION, "ran_at": L.now_iso(),
        "collection": COLLECTION, "branches": local,
    })
    counts = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("branches recorded:", len(results), counts)


if __name__ == "__main__":
    main()
