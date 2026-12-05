#!/usr/bin/env python3
"""Live proof for the Data Ingestion Wizard collection: Intune managed devices become FortiSOAR alerts.

Runs the wizard's own ingest path on one box (trigger_ingestion, the Trigger Ingestion Now button) and checks
the outcome against Intune itself (read back through the connector's read-only execute_api_request, so the
harness needs no Graph credentials of its own) and against the alerts module:

  C1 first pull       every managed device whose lastSyncDateTime falls in the window becomes one alert, keyed
                      on intune- plus the device id, and the last-pull-time watermark advances
  C2 re-pull          nothing new: no new alert records, no duplicates, the watermark still advances
  C3 in-place update  the connector's sync_device action asks the device for an MDM sync; a completed sync keeps
                      the device id and moves lastSyncDateTime, so the device re-enters the window and the
                      re-pull updates the SAME FortiSOAR record -- the description's sync stamp advances (to
                      the polled value or newer: a freshly-enrolled device can sync again between the poll
                      and the pull) -- and the analyst's own alert status is left alone. sync_device is
                      read-only for device data
                      (it asks Intune to re-sync the device; it changes no compliance state), so there is no
                      restore step: whichever alert the sync refreshed stays refreshed. Whether a sync action
                      actually moves lastSyncDateTime is THE experiment here (the release notes do not say);
                      the harness reports it either way and the fetch window property is only considered proven
                      when C3 passes.
  C4 mapping preview  the Data Mapping preview (env_setup) runs Return Sample and writes no alerts and does not
                      move the watermark

Expected devices come from the connector's own execute_api_request over the same Graph window the playbook
reads. The tenant needs at least one MDM-enrolled device (the Server 2022 Defender-sync record in the lab
tenant qualifies; a freshly MDM-enrolled Windows client makes the C3 action reachable on a real device);
sync_device is refused on devices Intune cannot action (the lab's Server 2022 record refuses it), so the
harness targets -- in order -- INTUNE_DEVICE_ID, then a device named like INTUNE_DEVICE_NAME, then the first
device that accepts the action. Nothing is printed except counts, ids, statuses and timestamps. The schedule
is never enabled here.

Environment (read at run time, never printed):
  PYFSR_INSTANCE         pyfsr instance alias of the FortiSOAR box (required)
  LIVE_CONFIG/INTUNE_CONFIG  connector configuration name (default "M365 Intune Lab v2")
  INTUNE_DEVICE_ID       target device for C3 (managedDevice GUID; skips auto-selection)
  INTUNE_DEVICE_NAME     target device for C3 (substring matched against deviceName)
  LIVE_INGEST_EVIDENCE   local evidence file (default scratch/ingestion-evidence.json, gitignored)

Flags: --reset (replace the per-configuration ingestion clone first), --c3c4 (run only C3 and C4).
Run through make: make ingestion INSTANCE=<alias> LIVE_ENV=<envrun file>
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CONNECTOR = "microsoft-intune-v2"
CONFIG_DEFAULT = "M365 Intune Lab v2"
LABEL = "Microsoft Intune (v2)"
MACRO_STEM = "MicrosoftIntunev2LastPullTime_"
OK_RUN = {"Succeeded", "finished"}
BACKFILL_DAYS = 30
MAX_ITEMS = 500
WAIT_S = 900
SOURCE_PREFIX = "intune-"
EVIDENCE = Path(os.environ.get("LIVE_INGEST_EVIDENCE") or REPO / "scratch" / "ingestion-evidence.json")
# A device action is asynchronous: Intune queues the sync; the device picks it up on its next MDM
# contact and lastSyncDateTime moves only then. Graph serves a stale search index for a while
# after the write, so the poll is bounded but generous (live-tuned on the lab tenant).
STATE_POLL_S = 45
STATE_WAIT_S = 780
DEVICE_SELECT = ("id,deviceName,operatingSystem,complianceState,managementState,lastSyncDateTime,"
                 "userPrincipalName")


def _now_stamp(shift_days: int = 0, shift_seconds: int = 0) -> str:
    t = datetime.now(timezone.utc) + timedelta(days=shift_days, seconds=shift_seconds)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


class Harness:
    def __init__(self, client, config: str):
        self.c = client
        self.config = config
        self.version = self.c.connectors.resolve_version(CONNECTOR)
        status = self.c.connectors.ingestion_status(CONNECTOR, config=config, live_schedule=True)
        if not status.configured:
            raise SystemExit("ingestion is not set up for this configuration: run make ingestion-setup first")
        self.status = status
        self.macro = MACRO_STEM + status.playbooks.fetch.uuid.replace("-", "_")
        self.ingest_uuid = status.playbooks.ingest.uuid
        self.results: list[dict] = []
        self.evidence: dict = {"connector": CONNECTOR, "version": self.version, "config": config,
                               "schedule_enabled_before": status.schedule_enabled,
                               "started": _now_stamp(), "checks": [], "runs": []}

    # --- reads ---------------------------------------------------------------------------------
    def intune(self, op: str, **params):
        out = self.c.connectors.execute(CONNECTOR, op, version=self.version, config=self.config, params=params)
        status = str(getattr(out, "status", None) or "Success").lower()
        if status != "success":
            raise SystemExit(f"{op} refused: {getattr(out, 'message', None) or status}")
        return getattr(out, "data", out)

    def devices_since(self, stamp: str) -> dict[str, dict]:
        """sourceId (intune- plus the device id) -> device, for every device the playbook's window reads."""
        data = self.intune("execute_api_request", endpoint="/deviceManagement/managedDevices",
                           query={"$filter": f"lastSyncDateTime ge {stamp}", "$top": str(MAX_ITEMS),
                                  "$select": DEVICE_SELECT})
        rows = ((data or {}).get("body") or {}).get("value") or []
        return {SOURCE_PREFIX + str(d["id"]): d for d in rows}

    def device_by_id(self, device_id: str) -> dict | None:
        data = self.intune("execute_api_request", endpoint=f"/deviceManagement/managedDevices('{device_id}')",
                            query={"$select": DEVICE_SELECT})
        body = (data or {}).get("body") or {}
        return body or None

    def all_devices(self) -> list[dict]:
        data = self.intune("execute_api_request", endpoint="/deviceManagement/managedDevices",
                           query={"$top": str(MAX_ITEMS), "$select": DEVICE_SELECT})
        return ((data or {}).get("body") or {}).get("value") or []

    def sync_device(self, device_id: str) -> dict:
        """The C3 mutation: ask for an MDM sync. Returns the action result (accepted / http_status)."""
        return self.intune("sync_device", managedDeviceId=device_id)

    def watermark(self) -> str | None:
        try:
            return self.c.wf_tools.dynamic_variable(self.macro)
        except Exception:  # noqa: BLE001 - a missing variable is the cold-start state
            return None

    def alerts(self) -> list[dict]:
        """Every alert this connector's wizard writes (source = the collection's label)."""
        resp = self.c.get("/api/3/alerts", params={"source": LABEL, "$limit": 1000})
        total = int(resp.get("hydra:totalItems") or 0)
        members = resp.get("hydra:member") or []
        if total > len(members):
            raise SystemExit(f"more than {len(members)} alerts from {LABEL}: raise the page size in the harness")
        return [a for a in members if a.get("source") == LABEL]

    @staticmethod
    def by_source_id(alerts: list[dict]) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for a in alerts:
            out.setdefault(str(a.get("sourceId")), []).append(a)
        return out

    @staticmethod
    def record_id(alert: dict) -> str:
        return alert.get("uuid") or str(alert.get("@id", "")).rsplit("/", 1)[-1]

    # --- writes the checks perform -------------------------------------------------------------
    def trigger_and_wait(self, label: str) -> dict:
        started = time.time()
        task = self.c.connectors.trigger_ingestion(CONNECTOR, config=self.config)
        task_id = task.get("task_id") if isinstance(task, dict) else getattr(task, "task_id", None)
        node = self.c.playbooks.wait_for_task(task_id, timeout=WAIT_S, poll_interval=5)
        rec = {"label": label, "task_id": task_id, "status": getattr(node, "status", None),
               "seconds": round(time.time() - started, 1)}
        self.evidence["runs"].append(rec)
        return rec

    def analyst_status(self) -> str:
        """A non-default AlertStatus value from the box (prefers Investigating), never hard-coded."""
        pick = self.c.picklists.get_picklist("AlertStatus")
        values = [i.get("itemValue") for i in (getattr(pick, "picklists", None) or []) if i.get("itemValue")]
        if "Investigating" in values:
            return "Investigating"
        options = [v for v in values if v != "Open"]
        if not options:
            raise SystemExit(f"no non-default AlertStatus value on the box: {values}")
        return options[0]

    def check(self, name: str, ok: bool, **detail) -> None:
        row = {"check": name, "ok": bool(ok), **detail}
        self.evidence["checks"].append(row)
        print(("PASS " if ok else "FAIL ") + name + " " + json.dumps(detail, default=str, sort_keys=True))

    # --- the checks ----------------------------------------------------------------------------
    def run(self, only_c3c4: bool) -> int:
        self.check_setup()
        if only_c3c4:
            self.check_in_place(self.by_source_id(self.alerts()))
            self.check_preview(self.alerts(), self.watermark())
        else:
            self.check_pulls()
        self.evidence["finished"] = _now_stamp()
        EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE.write_text(json.dumps(self.evidence, indent=2, default=str))
        failed = [c["check"] for c in self.evidence["checks"] if not c["ok"]]
        print(f"evidence: {EVIDENCE}")
        return 1 if failed else 0

    def check_setup(self) -> None:
        st = self.c.connectors.ingestion_status(CONNECTOR, config=self.config, live_schedule=True)
        self.check("preflight: schedule is disabled", st.schedule_enabled is False and st.configured,
                   version=self.version, configured=st.configured, schedule_enabled=st.schedule_enabled)

    def check_pulls(self) -> None:
        before = self.alerts()
        base_ids = {str(a["sourceId"]) for a in before if a.get("sourceId")}
        wm0 = self.watermark()
        window1 = wm0 or _now_stamp(shift_days=-BACKFILL_DAYS)
        expected1 = self.devices_since(window1)

        # C1: first pull (or the next one after the watermark)
        r1 = self.trigger_and_wait("pull")
        after1 = self.alerts()
        by1 = self.by_source_id(after1)
        new1 = set(by1) - base_ids
        wm1 = self.watermark()
        dups1 = sum(1 for v in by1.values() if len(v) > 1)
        expected_new = set(expected1) - base_ids
        self.check("C1 pull creates one alert per managed device in the window",
                   r1["status"] in OK_RUN and bool(expected1) and set(expected1) <= set(by1)
                   and dups1 == 0 and new1 == expected_new and wm1 is not None and (wm0 is None or wm1 > wm0),
                   run=r1["task_id"], run_status=r1["status"], devices_in_window=len(expected1),
                   alerts_before=len(before), alerts_after=len(after1), alerts_new=len(new1),
                   duplicate_source_ids=dups1, watermark_before=wm0, watermark_after=wm1, window_from=window1,
                   note="no managed device in the window: nothing to prove" if not expected1 else None)

        # C2: re-pull with nothing new
        expected2 = self.devices_since(wm1 or window1)
        n_before2 = len(after1)
        r2 = self.trigger_and_wait("re-pull")
        after2 = self.alerts()
        by2 = self.by_source_id(after2)
        wm2 = self.watermark()
        new2 = len(after2) - n_before2
        expected_new2 = set(expected2) - set(by1)
        self.check("C2 re-pull creates only newly-synced devices, no duplicates",
                   r2["status"] in OK_RUN and new2 == len(expected_new2)
                   and sum(1 for v in by2.values() if len(v) > 1) == 0
                   and wm2 is not None and (wm1 is None or wm2 > wm1),
                   run=r2["task_id"], run_status=r2["status"], devices_in_window=len(expected2),
                   alerts_before=n_before2, alerts_after=len(after2), alerts_new=new2,
                   expected_new=len(expected_new2), watermark_before=wm1, watermark_after=wm2)

        self.check_in_place(by2)
        # Fresh reads: C3's re-pull legitimately advanced the watermark; a stale baseline
        # here would blame C3's real runs for C4's (non-)movement.
        self.check_preview(self.alerts(), self.watermark())

    def pick_device(self) -> tuple[dict, str]:
        """The C3 target: --device / INTUNE_DEVICE_ID, then INTUNE_DEVICE_NAME, then the first
        device whose sync action Intune accepts (some lab records refuse device actions)."""
        want_id = os.environ.get("INTUNE_DEVICE_ID", "").strip()
        want_name = os.environ.get("INTUNE_DEVICE_NAME", "").strip()
        devices = self.all_devices()
        if want_id:
            dev = next((d for d in devices if d.get("id") == want_id), None)
            if dev and self.sync_device(dev["id"]).get("accepted"):
                return dev, "env INTUNE_DEVICE_ID"
        if want_name:
            dev = next((d for d in devices if want_name.lower() in str(d.get("deviceName") or "").lower()), None)
            if dev and self.sync_device(dev["id"]).get("accepted"):
                return dev, "env INTUNE_DEVICE_NAME"
        for dev in devices:
            if self.sync_device(dev["id"]).get("accepted"):
                return dev, "first device accepting the action"
        raise SystemExit("no managed device accepted sync_device (C3 needs an actionable MDM device)")

    def check_in_place(self, by_id: dict[str, list[dict]]) -> None:
        """One sync_device action re-enters the window (lastSyncDateTime moves); the re-pull updates
        the same FortiSOAR record. sync changes no compliance state, so the alert's own fields are
        stable -- the carry is the refreshed description (the new sync time, as the list projection
        the fetch reads serves it; Graph's item view moves first, so the wait is on the list view)."""
        dev, how = self.pick_device()
        device_id = str(dev["id"])
        target = SOURCE_PREFIX + device_id
        record = (by_id.get(target) or [None])[0]
        if record is None:
            self.check("C3 in-place update", False,
                       reason="the target device has no alert yet (C1 must pass first)", device_id=device_id)
            return
        rec_id = self.record_id(record)
        analyst = self.analyst_status()
        self.c.alerts.update(str(rec_id), {"status": analyst})
        before = self.c.alerts.get(str(rec_id), resolve_picklists=True)
        self.evidence["in_place_target_device"] = device_id
        self.evidence["in_place_target_device_name"] = dev.get("deviceName")
        self.evidence["in_place_target_record"] = str(rec_id)
        self.evidence["in_place_selected_by"] = how

        # The stamp sits 10s back: a bare-Z second-precision stamp sorts cleanly against the
        # second-precision Graph writes, but slack costs nothing.
        stamp = _now_stamp(shift_seconds=-10)
        self.sync_device(device_id)
        moved = self.wait_sync_move(device_id, stamp)
        if moved is None:
            self.check("C3 in-place update", False,
                       reason=f"sync_device did not move lastSyncDateTime within {STATE_WAIT_S}s "
                              f"in the list projection the pull reads; the fetch window property "
                              f"needs a different mutation",
                       device_id=device_id, device_name=dev.get("deviceName"))
            return
        new_sync = str(moved.get("lastSyncDateTime"))
        r3 = self.trigger_and_wait("in-place update")
        same = [a for a in self.alerts() if str(a.get("sourceId")) == target]
        cur = self.c.alerts.get(str(rec_id), resolve_picklists=True)

        # The description's sync stamp is the carry. A freshly-enrolled device keeps syncing
        # in bursts, so the stamp the fetch carries can be NEWER than the one the poll
        # captured (the device synced again between the capture and the pull): equal-or-
        # newer is the honest assertion, coupled with a strict advance over the pre-run value.
        stamp_re = r"last MDM sync (\S+)"
        d_before = re.search(stamp_re, before.get("description") or "")
        d_after = re.search(stamp_re, cur.get("description") or "")
        carried = (d_after.group(1).rstrip(".") if d_after else None)
        carried_before = (d_before.group(1).rstrip(".") if d_before else None)
        carry_ok = bool(carried) and carried >= new_sync and (carried_before is None or carried > carried_before)
        same_id = bool(same) and self.record_id(same[0]) == rec_id
        self.check("C3 in-place update keeps the record and the analyst status",
                   r3["status"] in OK_RUN and len(same) == 1 and same_id
                   and cur.get("status") == analyst and cur.get("state") == before.get("state")
                   and carry_ok,
                   run=r3["task_id"], run_status=r3["status"], device_id=device_id,
                   mutation="sync_device", new_last_sync=new_sync, matching_alerts=len(same),
                   record_id_same=same_id, analyst_status_before=before.get("status"),
                   analyst_status_after=cur.get("status"), state_before=before.get("state"),
                   state_after=cur.get("state"),
                   carried_sync_in_description=carried, carried_ok=carry_ok,
                   sync_stamp_before=carried_before)

    def wait_sync_move(self, device_id: str, since: str) -> dict | None:
        """The device whose sync moved, as the LIST endpoint serves it.

        The item and list endpoints are different Graph projections: after sync_device
        the item view showed the new lastSyncDateTime within seconds, while the list
        view (the projection the window $filter and the playbook fetch read) still
        served the pre-sync stamp -- the pull upserted correctly but carried nothing
        new, and the item-stamp check found nothing. Poll the list projection and
        return the stamp IT serves; the check then expects exactly that value.
        """
        deadline = time.time() + STATE_WAIT_S
        while time.time() < deadline:
            dev = next((d for d in self.all_devices() if str(d.get("id")) == device_id), None)
            if dev and str(dev.get("lastSyncDateTime") or "") > since:
                return dev
            time.sleep(STATE_POLL_S)
        return None

    def check_preview(self, alerts_before: list[dict], wm_before: str | None) -> None:
        """Data Mapping preview: the ingest playbook fires with request.env_setup (the wizard's own method)."""
        resp = self.c.post(f"/api/triggers/1/notrigger/{self.ingest_uuid}", data={"request": {"env_setup": True}})
        tid = resp.get("task_id") or (resp.get("task_ids") or [None])[0]
        node = self.c.playbooks.wait(tid, timeout=WAIT_S, interval=5)
        tree = self.c.playbooks.run_tree(tid)
        status = getattr(node, "status", None) or getattr(tree, "status", None)
        self.evidence["runs"].append({"label": "mapping preview (env_setup)", "task_id": tid, "status": status})
        steps = {}
        try:
            steps = self.c.playbooks.run_env(str(tree.pk)).steps
        except Exception:  # noqa: BLE001 - step results need debug logging; the step names still come back
            steps = {}
        raw = steps["Return Sample"].result if steps.get("Return Sample") else None
        sample = raw.get("sample") if isinstance(raw, dict) else None
        after = self.alerts()
        wm_after = self.watermark()
        create_status = steps["Create Record"].status if steps.get("Create Record") else "not run"
        sample_ok = isinstance(sample, dict) and bool(sample.get("title") or sample.get("id"))
        self.check("C4 mapping preview returns a sample, skips Create Record, moves nothing",
                   status in OK_RUN and sample_ok and create_status in ("not run", "skipped")
                   and len(after) == len(alerts_before) and wm_after == wm_before,
                   run=tid, run_status=status, sample_returned=sample_ok, create_record_step=create_status,
                   alerts_before=len(alerts_before), alerts_after=len(after),
                   watermark_before=wm_before, watermark_after=wm_after, steps_seen=sorted(steps))


def reset_setup(client, config: str) -> dict:
    """Replace the per-configuration ingestion clone with one built from the installed sample, schedule disabled."""
    removed = client.connectors.remove_ingestion(CONNECTOR, config=config)
    made = client.connectors.ensure_ingestion(CONNECTOR, config=config, cron="*/15 * * * *", enabled=False)
    return {"removed": str(removed)[:200], "existed_after": getattr(made, "existed", None)}


def main() -> int:
    alias = os.environ.get("PYFSR_INSTANCE", "")
    if not alias:
        print("set PYFSR_INSTANCE to the box alias", file=sys.stderr)
        return 2
    from pyfsr.instances import InstanceRegistry

    config = os.environ.get("LIVE_CONFIG") or os.environ.get("INTUNE_CONFIG") or CONFIG_DEFAULT
    client = InstanceRegistry.load().client(alias)  # one client for this process
    client.timeout = 300  # the reset path deletes/rebuilds a collection; 30s times out under load
    setup = reset_setup(client, config) if "--reset" in sys.argv else None
    harness = Harness(client, config)
    if setup:
        harness.evidence["reset"] = setup
        print("reset", setup, flush=True)
    return harness.run(only_c3c4="--c3c4" in sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
