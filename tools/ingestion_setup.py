#!/usr/bin/env python3
"""Set up the Data Ingestion Wizard for the connector on one box, with the schedule left DISABLED.

The wizard's writes (the per-configuration collection, the cloned playbooks, the periodic task and the data-import
record) come from pyfsr's ensure_ingestion: idempotent, so a second run changes nothing. The schedule is created
disabled. Enable it in the Data Ingestion screen when a poller is wanted.

Usage (through make): make ingestion-setup INSTANCE=<alias> LIVE_ENV=<envrun file>
Environment: PYFSR_INSTANCE (the box alias), LIVE_CONFIG / INTUNE_CONFIG (the configuration name,
default "M365 Intune Lab v2" -- the Makefile default).
"""
from __future__ import annotations

import os
import sys

CONNECTOR = "microsoft-intune-v2"
CONFIG_DEFAULT = "M365 Intune Lab v2"
CRON = "*/15 * * * *"  # the cadence once enabled; the schedule is created disabled


def main() -> int:
    alias = os.environ.get("PYFSR_INSTANCE", "")
    if not alias:
        print("set PYFSR_INSTANCE to the box alias", file=sys.stderr)
        return 2
    from pyfsr.instances import InstanceRegistry

    config = os.environ.get("LIVE_CONFIG") or os.environ.get("INTUNE_CONFIG") or CONFIG_DEFAULT
    client = InstanceRegistry.load().client(alias)
    result = client.connectors.ensure_ingestion(CONNECTOR, config=config, cron=CRON, enabled=False)
    status = client.connectors.ingestion_status(CONNECTOR, config=config, live_schedule=True)
    print(f"existed={result.existed} configured={status.configured} schedule_enabled={status.schedule_enabled}")
    return 0 if status.configured and status.schedule_enabled is False else 1


if __name__ == "__main__":
    raise SystemExit(main())
