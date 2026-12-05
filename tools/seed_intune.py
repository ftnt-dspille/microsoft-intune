#!/usr/bin/env python3
"""Seed the Intune live test: one scratch group and one scratch firewall policy, idempotently.

Writes scratch/seed.json (gitignored) for the live harness. The values are lab-specific
(IDs, the test IP, the template id), so they never go into tracked files: they come from
the local parameter file named by --params or INTUNE_PARAMS. Re-running changes nothing
that already exists (the objects are found by display name first).

Usage (through make, which loads the app credentials with envrun):
    make seed INSTANCE=<pyfsr-alias> INTUNE_PARAMS=<local params json>

Environment:
    PYFSR_INSTANCE / --instance   box alias (required; no default)
    INTUNE_PARAMS / --params      local JSON with template_id, remote_ip, bogus_device_id,
                                  bogus_device_name, scratch_name_prefix
    INTUNE_CONFIG                 configuration name on the box (default "M365 Intune Lab v2")

The seeded policy is the one the Harden and Block IP branches and the assign and unassign
operations use. The lifecycle hook (tools/live_lifecycle.py) creates and deletes its own
objects per run and never touches these.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
SEED = REPO / "scratch" / "seed.json"
PLAYBOOKS = REPO / "playbooks" / "playbooks.yaml"
CONN = "microsoft-intune-v2"
VERSION = "2.1.3"
GROUP_SUFFIX = " Seed Group"
POLICY_SUFFIX = " Seed Firewall"


def settings_json(playbooks_path: Path, remote_ip: str) -> str:
    """The firewall-rule settings the Block IP playbook sends, with the rule IP filled in."""
    for pb in yaml.safe_load(playbooks_path.read_text())["playbooks"]:
        for st in pb["steps"]:
            if st.get("name") == "Create Rule Policy":
                return st["params"]["settingsJson"].replace("{{ vars.input.params.remoteIp }}", remote_ip)
    raise SystemExit("Create Rule Policy step not found in playbooks.yaml")


def _data(client, op: str, params: dict, config: str | None = None):
    out = client.connectors.execute(CONN, op, version=VERSION, config=config, params=params)
    status = getattr(out, "status", None)
    if str(status or "Success").lower() != "success":
        raise SystemExit("seed refused: %s returned %s" % (op, getattr(out, "message", None) or status))
    return getattr(out, "data", out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--instance", default=os.environ.get("PYFSR_INSTANCE", ""))
    ap.add_argument("--params", default=os.environ.get("INTUNE_PARAMS", ""))
    args = ap.parse_args(argv)
    if not args.instance:
        ap.error("needs --instance or PYFSR_INSTANCE (no default box)")
    if not args.params:
        print("seed: set INTUNE_PARAMS to the local parameter file", file=sys.stderr)
        return 2
    params = json.loads(Path(os.path.expanduser(args.params)).read_text())
    config = os.environ.get("INTUNE_CONFIG", "M365 Intune Lab v2")

    from pyfsr.instances import InstanceRegistry

    client = InstanceRegistry.load().client(args.instance)
    client.timeout = 240
    cfg = client.connectors.resolve_config(CONN, config)
    if not cfg:
        print("seed: configuration %r is not on the box (create it first, see README)" % config, file=sys.stderr)
        return 2

    prefix = params["scratch_name_prefix"]
    group_name = prefix + GROUP_SUFFIX
    policy_name = prefix + POLICY_SUFFIX

    groups = _data(client, "list_scratch_groups", {"top": 50}, cfg).get("value", [])
    group = next((g for g in groups if g.get("displayName") == group_name), None)
    if group is None:
        group = _data(client, "create_scratch_group", {"displayName": group_name}, cfg)
    policies = _data(client, "list_endpoint_security_policies", {"top": 200}, cfg).get("value", [])
    policy = next((p for p in policies if p.get("name") == policy_name), None)
    if policy is None:
        created = _data(client, "create_endpoint_security_policy", {
            "name": policy_name, "description": "Seeded scratch policy for the live test",
            "templateId": params["template_id"], "platforms": "windows10",
            "technologies": "mdm,microsoftSense",
            "settingsJson": settings_json(PLAYBOOKS, params["remote_ip"]),
        }, cfg)
        policy_id = created.get("policyId") if isinstance(created, dict) else None
    else:
        policy_id = policy["id"]
    group_id = group.get("id") if isinstance(group, dict) else None
    if not group_id or not policy_id:
        print("seed: could not resolve the scratch group or policy", file=sys.stderr)
        return 1

    seed = {
        "template_id": params["template_id"],
        "remote_ip": params["remote_ip"],
        "bogus_device_id": params["bogus_device_id"],
        "bogus_device_name": params["bogus_device_name"],
        "scratch_name_prefix": prefix,
        "scratch_group_id": group_id,
        "scratch_policy_id": policy_id,
    }
    # Optional: real managed devices (lab-only values, kept in the local params file).
    # device_name/managed_device_id: the Defender-managed lab Server; mdm_device_id: the MDM-enrolled lab client.
    for key in ("device_name", "managed_device_id", "mdm_device_id"):
        if params.get(key):
            seed[key] = params[key]
    SEED.parent.mkdir(parents=True, exist_ok=True)
    SEED.write_text(json.dumps(seed, indent=2) + "\n", encoding="utf-8")
    print("seeded %s (scratch group, scratch policy)" % SEED)
    return 0


if __name__ == "__main__":
    sys.exit(main())
