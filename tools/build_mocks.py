"""Build mocks/ from raw live captures taken through the installed connector on 159.

Live mocks: the captured result or error, verbatim (the managedDeviceId is the
documented all-zero-but-one bogus GUID; no tenant data is present).
Synthetic mocks: states the lab tenant cannot produce (a device that exists, a
successful device action, 401/403/429, and every destructive operation's 404).
Each synthetic file says what it is based on.

Usage: python tools/build_mocks.py <captures_dir>
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
VERSION = "2.0.0"
BOGUS = "00000000-0000-4000-8000-000000000001"
SYNTH_DEVICE = "11111111-1111-4111-8111-111111111111"
DESTRUCTIVE = ["retire_device", "wipe_device", "clean_windows_device", "delete_user_from_shared_apple_device",
               "remote_lock_of_device", "bypass_activation_lock_of_device", "update_windows_device_account"]
ACTIONS = ["reset_passcode_of_device", "request_remote_assistance_of_device", "disable_lost_mode_of_device",
           "locate_device", "reboot_device", "shutdown_device", "recover_passcode_of_device",
           "logout_shared_apple_device_active_user", "sync_device", "windows_defender_update_signature",
           "windows_defender_scan"]
ALL_ACTIONS = ACTIONS + DESTRUCTIVE


def write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")


def live(cap, tag):
    raw = json.loads((cap / f"{tag}.json").read_text())
    if raw["ok"]:
        return {"provenance": "live", "connector_version": VERSION, "operation": raw["op"],
                "params": raw["params"], "result": raw["data"]}
    msg = raw["error"].split("  Connector ::")[0]
    return {"provenance": "live", "connector_version": VERSION, "operation": raw["op"],
            "params": raw["params"], "error": {"kind": "connector", "message": msg}}


def main(cap_dir):
    cap = Path(cap_dir)
    write(HERE / "mocks/live/list_managed_devices.json", live(cap, "list_managed_devices"))
    write(HERE / "mocks/live/get_managed_device_details_error_404.json",
          live(cap, "get_managed_device_details_error_404"))
    write(HERE / "mocks/live/execute_api_request_list.json", live(cap, "execute_api_request_list"))
    write(HERE / "mocks/live/execute_api_request_error_404.json", live(cap, "execute_api_request_error_404"))
    write(HERE / "mocks/live/execute_api_request_error_route_400.json",
          live(cap, "execute_api_request_error_route_400"))
    write(HERE / "mocks/live/execute_api_request_path_refused.json",
          live(cap, "execute_api_request_path_refused"))
    for op in ACTIONS:
        tag = f"{op}_error_404" if op != "windows_defender_scan" else "windows_defender_scan_error_404"
        write(HERE / f"mocks/live/{tag}.json", live(cap, tag))

    # Synthetic: a device exists (the lab has none), so list/get/actions succeed.
    device = {"id": SYNTH_DEVICE, "deviceName": "SYNTH-WIN-DEVICE-01", "operatingSystem": "Windows",
              "osVersion": "10.0.22631", "complianceState": "compliant", "managedDeviceOwnerType": "company",
              "userPrincipalName": "synthetic.user@example.invalid", "serialNumber": "SYNTH-0001",
              "azureADDeviceId": "22222222-2222-4222-8222-222222222222"}
    basis = "Lab tenant has no enrolled device; shape follows the Graph managedDevice resource."
    write(HERE / "mocks/synthetic/list_managed_devices_one_device.json",
          {"provenance": "synthetic", "connector_version": VERSION, "operation": "list_managed_devices",
           "basis": basis, "result": {"value": [device], "count": 1}})
    write(HERE / "mocks/synthetic/get_managed_device_details.json",
          {"provenance": "synthetic", "connector_version": VERSION, "operation": "get_managed_device_details",
           "basis": basis, "result": device})
    action_params = {"clean_windows_device": {"keepUserData": False},
                     "windows_defender_scan": {"quickScan": True},
                     "delete_user_from_shared_apple_device": {"userPrincipalName": "synthetic.user@example.invalid"},
                     "update_windows_device_account": {"updateWindowsDeviceAccountActionParameter": {"targetAccountType": "local"}}}
    for op in ALL_ACTIONS:
        write(HERE / f"mocks/synthetic/{op}_success.json",
              {"provenance": "synthetic", "connector_version": VERSION, "operation": op,
               "params": {"managedDeviceId": SYNTH_DEVICE, **action_params.get(op, {})},
               "basis": "Graph answers a device action with 204 No Content; no device exists in the lab, so the success response is synthetic.",
               "result": {"managedDeviceId": SYNTH_DEVICE, "action": op, "http_status": 204, "accepted": True}})
    for op in DESTRUCTIVE:
        write(HERE / f"mocks/synthetic/{op}_error_404.json",
              {"provenance": "synthetic", "connector_version": VERSION, "operation": op,
               "params": {"managedDeviceId": BOGUS, **action_params.get(op, {})},
               "basis": "Destructive action: excluded from the recurring live suite (live-tested once; see release notes). 404 shape copied from the live 404 captured for sibling device actions.",
               "error": {"kind": "connector", "message": "Not found (ResourceNotFound): device not found"}})
    for status, body in ((401, "InvalidAuthenticationToken"), (403, "Forbidden"), (429, "TooManyRequests")):
        write(HERE / f"mocks/synthetic/graph_error_{status}.json",
              {"provenance": "synthetic", "connector_version": VERSION, "operation": "list_managed_devices",
               "basis": f"Lab app holds the Intune roles, so Graph does not return {status} for it; shape is the Graph error envelope.",
               "error": {"kind": "http", "status": status, "code": body}})
    print("mocks written")


if __name__ == "__main__":
    main(sys.argv[1])
