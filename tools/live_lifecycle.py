#!/usr/bin/env python3
"""Create-and-delete lifecycle of the Intune live test, on objects this run creates.

The live harness (`python -m pyfsr.connector_live`, see live.yaml) cannot pass one call's
output into the next, so the lifecycle that chains IDs lives here. Each run creates one scratch
group and one scratch firewall policy (tagged per run), assigns the policy to the group,
unassigns it, reads it back, and deletes the policy. Nothing is assigned to a user or a device.
The group is not deleted: the connector has no delete-group operation, and the lab keeps the
scratch groups it creates.

Usage (through make):
    make live-lifecycle INSTANCE=<pyfsr-alias> LIVE_ENV=<envrun file> INTUNE_PARAMS=<local json>

The result goes to scratch/live-lifecycle.json (gitignored), with the run's object IDs. Nothing
is written to the tracked record. Exit status is 1 if any step fails.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed_intune import CONN, PLAYBOOKS, VERSION, settings_json  # noqa: E402

LOCAL = REPO / "scratch" / "live-lifecycle.json"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--instance", default=os.environ.get("PYFSR_INSTANCE", ""))
    ap.add_argument("--params", default=os.environ.get("INTUNE_PARAMS", ""))
    args = ap.parse_args(argv)
    if not args.instance or not args.params:
        ap.error("needs --instance (or PYFSR_INSTANCE) and --params (or INTUNE_PARAMS)")
    params = json.loads(Path(os.path.expanduser(args.params)).read_text())
    config = os.environ.get("INTUNE_CONFIG", "M365 Intune Lab v2")

    import warnings
    warnings.filterwarnings("ignore")
    from pyfsr.instances import InstanceRegistry

    client = InstanceRegistry.load().client(args.instance)
    client.timeout = 240
    cfg = client.connectors.resolve_config(CONN, config)
    if not cfg:
        print("lifecycle: configuration %r is not on the box" % config, file=sys.stderr)
        return 2

    rows: list[dict] = []
    ids: dict = {}

    def call(op, check, op_params=None, retries=0):
        started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        attempts = 0
        while True:
            attempts += 1
            try:
                out = client.connectors.execute(CONN, op, version=VERSION, config=cfg, params=op_params or {})
            except Exception as exc:  # the client raises on a Graph error
                if attempts <= retries and "ResourceNotFound" in str(exc):
                    time.sleep(10)  # Graph replication lag on a group created a moment ago
                    continue
                rows.append({"op": op, "status": "fail", "reason": type(exc).__name__, "ts": started})
                return None
            ok = str(getattr(out, "status", "Success") or "Success").lower() == "success"
            msg = str(getattr(out, "message", "") or "")
            if ok or attempts > retries or "Request_ResourceNotFound" not in msg:
                break
            time.sleep(10)  # Graph replication lag on a group created a moment ago
        data = getattr(out, "data", out)
        if not ok:
            rows.append({"op": op, "status": "fail", "reason": "connector error: " + msg[:200], "ts": started})
            return None
        if not check(data):
            rows.append({"op": op, "status": "fail", "reason": "output not plausible", "ts": started})
            return None
        rows.append({"op": op, "status": "pass", "attempts": attempts, "ts": started})
        return data

    tag = uuid.uuid4().hex[:6]
    prefix = params["scratch_name_prefix"]
    grp = call("create_scratch_group", lambda d: isinstance(d, dict) and bool(d.get("id")),
               {"displayName": "{0} Lifecycle Group {1}".format(prefix, tag)})
    gid = grp["id"] if grp else None
    if gid:
        ids["group_id"] = gid
        call("list_group_members", lambda d: isinstance(d, dict) and d.get("count") == 0,
             {"groupId": gid}, retries=6)
    pol = call("create_endpoint_security_policy",
               lambda d: isinstance(d, dict) and d.get("accepted") is True and bool(d.get("policyId")),
               {"name": "{0} Lifecycle Firewall {1}".format(prefix, tag), "description": "Lifecycle test policy",
                "templateId": params["template_id"], "platforms": "windows10",
                "technologies": "mdm,microsoftSense",
                "settingsJson": settings_json(PLAYBOOKS, params["remote_ip"])})
    pid = pol["policyId"] if pol else None
    if pid:
        ids["policy_id"] = pid
        call("get_endpoint_security_policy", lambda d: isinstance(d, dict) and d.get("id") == pid,
             {"policyId": pid})
        call("get_endpoint_security_policy_status",
             lambda d: isinstance(d, dict) and d.get("reported") is True and isinstance(d.get("count"), int),
             {"policyId": pid})
        if gid:
            call("assign_endpoint_security_policy",
                 lambda d: isinstance(d, dict) and d.get("accepted") is True and gid in d.get("assignedGroupIds", []),
                 {"policyId": pid, "groupId": gid}, retries=6)
            call("unassign_endpoint_security_policy",
                 lambda d: isinstance(d, dict) and d.get("accepted") is True and gid not in d.get("assignedGroupIds", []),
                 {"policyId": pid, "groupId": gid})
        call("delete_endpoint_security_policy", lambda d: isinstance(d, dict) and d.get("accepted") is True,
             {"policyId": pid})

    LOCAL.parent.mkdir(parents=True, exist_ok=True)
    LOCAL.write_text(json.dumps({"ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                 "ids": ids, "steps": rows}, indent=2) + "\n", encoding="utf-8")
    failed = [r for r in rows if r["status"] == "fail"]
    print("lifecycle steps:", len(rows), "pass:", len(rows) - len(failed), "fail:", len(failed))
    for r in rows:
        print("  %-36s %s %s" % (r["op"], r["status"], r.get("reason", "")))
    return 1 if failed or not pid else 0


if __name__ == "__main__":
    sys.exit(main())
