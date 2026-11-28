"""Shared helpers for the live runs of the Microsoft Intune connector (v2).

The live tools talk to a FortiSOAR box through pyfsr. Nothing real is written
here: the box alias comes from PYFSR_INSTANCE, the lab parameters (IDs, names)
from a gitignored JSON file named by LIVE_PARAMS, and the local run record from
a gitignored directory named by LIVE_RUNS_DIR. The tracked record
(docs/live-record.json) holds statuses and sanitised reasons only.
"""
import json
import os
import re
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRACKED_RECORD = ROOT / "docs" / "live-record.json"
DEFAULT_PARAMS = Path(os.path.expanduser(
    "~/PycharmProjects/Miscellaneous/fortisoar/scratch/live-params/microsoft-intune-v2.json"))
DEFAULT_RUNS_DIR = Path(os.path.expanduser(
    "~/PycharmProjects/Miscellaneous/fortisoar/scratch/live-runs"))
CONNECTOR = "microsoft-intune-v2"
VERSION = "2.1.1"
BLOCKED_NO_DEVICE = "blocked-on-attach: no enrolled device on the lab tenant"

GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
IPV4 = re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b")
TENANT = re.compile(r"[\w-]+\.onmicrosoft\.com", re.I)


def sanitise(text, limit=220):
    """Strip GUIDs, mail addresses, IPv4 addresses and tenant domains from a reason string."""
    s = str(text or "")
    s = GUID.sub("<guid>", s)
    s = EMAIL.sub("<mail>", s)
    s = TENANT.sub("<tenant>", s)
    s = IPV4.sub("<ip>", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit]


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_params():
    path = Path(os.environ.get("LIVE_PARAMS") or DEFAULT_PARAMS)
    return json.loads(path.read_text())


def runs_dir():
    return Path(os.environ.get("LIVE_RUNS_DIR") or DEFAULT_RUNS_DIR)


def client():
    """One pyfsr client per process, on the box named by PYFSR_INSTANCE."""
    warnings.filterwarnings("ignore")
    alias = os.environ.get("PYFSR_INSTANCE")
    if not alias:
        sys.exit("PYFSR_INSTANCE is not set (the box alias)")
    from pyfsr.instances import InstanceRegistry
    c = InstanceRegistry.load().client(alias)
    c.timeout = 240
    return c


def execute(c, params, op, op_params=None):
    """Run one operation at the pinned version. Returns (ok, data, message)."""
    r = c.connectors.execute(CONNECTOR, op, version=VERSION, config=params["config"], params=op_params or {})
    return bool(r.ok), r.data, sanitise(r.message)


def load_tracked():
    if TRACKED_RECORD.exists():
        return json.loads(TRACKED_RECORD.read_text())
    return {"connector": CONNECTOR, "version": VERSION, "ops": [], "branches": []}


def write_tracked(section, rows):
    """Replace one section (ops or branches) of the tracked record; no timestamps."""
    doc = load_tracked()
    doc["connector"], doc["version"] = CONNECTOR, VERSION
    doc[section] = rows
    TRACKED_RECORD.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")


def write_local(name, doc):
    d = runs_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
