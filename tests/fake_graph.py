"""Loopback stand-in for Microsoft Graph (v1.0) and the login service.

Serves the lab's live captures from mocks/live (empty device list, 404 and
route 400 envelopes) and synthetic device state set by the tests. STATE carries
the knobs: devices known to the fake, tokens to reject (401), a forced status,
and recorded request bodies.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

STATE = {}


def reset(repo: Path):
    policy_reset(repo)
    STATE.clear()
    STATE.update({"devices": {}, "tokens_issued": 0, "reject_tokens": set(), "force": None,
                  "force_times": 0, "hits": [], "bodies": [], "page": False, "retry_after": "0"})


def _mock(repo: Path, name):
    return json.loads((repo / "mocks" / name).read_text())


# --- endpoint-security policies, groups and membership (policies.py) -------------
POLICY_STATE = {}


def policy_reset(repo: Path):
    POLICY_STATE.clear()
    POLICY_STATE.update({"policies": {}, "assign": {}, "groups": {}, "members": {}, "rows": [], "device_ok": False})


def _pm(repo: Path, rel):
    return json.loads((repo / "mocks" / rel).read_text())


def policy_route(repo, method, path, query, body):
    """Returns (status, body) for policy/group/device paths, or None to fall through."""
    st = POLICY_STATE
    cp = "/beta/deviceManagement/configurationPolicies"
    if path == cp and method == "GET":
        base = _pm(repo, "live/list_endpoint_security_policies.json")["result"]["value"]
        return 200, {"value": base + list(st["policies"].values())}
    if path == cp and method == "POST":
        pid = "aaaaaaaa-aaaa-4aaa-8aaa-%012d" % (len(st["policies"]) + 1)
        st["policies"][pid] = {"id": pid, "name": body.get("name"), "platforms": body.get("platforms"),
                               "technologies": body.get("technologies"), "settingCount": len(body.get("settings", []))}
        return 201, dict(st["policies"][pid])
    if path.startswith(cp + "/"):
        rest = path[len(cp) + 1:].split("/")
        pid = rest[0]
        if len(rest) == 1 and method == "DELETE":
            if pid in st["policies"]:
                del st["policies"][pid]
                return 204, None
            return 400, {"error": {"code": "ResourceNotFound", "message": "not found"}}
        if len(rest) == 1 and method == "GET":
            if pid in st["policies"]:
                return 200, dict(st["policies"][pid])
            for item in _pm(repo, "live/list_endpoint_security_policies.json")["result"]["value"]:
                if item["id"] == pid:
                    return 200, dict(item)
            if pid == "a350c9fd-92ea-4c06-91a5-1c9ae2a66ff7":
                doc = _pm(repo, "live/get_endpoint_security_policy.json")["result"]
                return 200, {k: v for k, v in doc.items() if k not in ("settings", "assignedGroupIds")}
            return 400, {"error": {"code": "ResourceNotFound", "message": "An error has occurred"}}
        if rest[1:] == ["settings"]:
            doc = _pm(repo, "live/get_endpoint_security_policy.json")["result"]
            return 200, {"value": doc.get("settings", [])}
        if rest[1:] == ["assignments"]:
            groups = st["assign"].get(pid, [])
            return 200, {"value": [{"id": pid + "_" + g, "target": {"@odata.type": "#microsoft.graph.groupAssignmentTarget", "groupId": g}} for g in groups]}
        if rest[1:] == ["assign"] and method == "POST":
            st["assign"][pid] = [a["target"]["groupId"] for a in body.get("assignments", [])]
            return 200, None
    if path == "/beta/deviceManagement/configurationPolicyTemplates":
        return 200, {"value": _pm(repo, "live/list_endpoint_security_templates.json")["result"]["value"]}
    if path == "/beta/deviceManagement/reports/getConfigurationPolicyNonComplianceReport":
        schema = [{"Column": "DeviceName", "PropertyType": "String"}, {"Column": "PolicyStatus", "PropertyType": "Int32"}]
        vals = [[r["DeviceName"], r["PolicyStatus"]] for r in st["rows"]]
        return 200, {"Schema": schema, "Values": vals, "TotalRowCount": len(vals), "SessionId": "fake"}
    if path == "/v1.0/groups" and method == "GET":
        base = _pm(repo, "live/list_scratch_groups.json")["result"]["value"]
        return 200, {"value": base + list(st["groups"].values())}
    if path == "/v1.0/groups" and method == "POST":
        gid = "bbbbbbbb-bbbb-4bbb-8bbb-%012d" % (len(st["groups"]) + 1)
        st["groups"][gid] = {"id": gid, "displayName": body.get("displayName"), "securityEnabled": True}
        return 201, dict(st["groups"][gid])
    if path.startswith("/v1.0/groups/"):
        rest = path[len("/v1.0/groups/"):].split("/")
        gid = rest[0]
        if len(rest) == 1 and method == "GET":
            if gid == "457cf68b-7e8c-456a-a66c-c748a5c0b261":
                return 200, {"id": gid, "displayName": "SOC Scratch Hardened", "securityEnabled": True}
            if gid in st["groups"]:
                return 200, dict(st["groups"][gid])
            return 404, {"error": {"code": "Request_ResourceNotFound", "message": "Resource does not exist"}}
        if rest[1:] == ["members"] and method == "GET":
            return 200, {"value": [{"id": d, "displayName": "SYNTH-WIN-DEVICE-01"} for d in st["members"].get(gid, [])]}
        if rest[1:] == ["members", "$ref"] and method == "POST":
            did = body["@odata.id"].rsplit("/", 1)[1]
            if did == "11111111-1111-4111-8111-111111111111" and not st["device_ok"]:
                return 404, {"error": {"code": "Request_ResourceNotFound", "message": "Resource '%s' does not exist or one of its queried reference-property objects are not present." % did}}
            if did in st["members"].get(gid, []):  # live Graph text for a second add of the same member
                return 400, {"error": {"code": "Request_BadRequest", "message": "One or more added object references already exist for the following modified properties: 'members'."}}
            st["members"].setdefault(gid, []).append(did)
            return 204, None
        if len(rest) == 4 and rest[1] == "members" and rest[3] == "$ref" and method == "DELETE":
            did = rest[2]
            if st["device_ok"] and did in st["members"].get(gid, []):
                st["members"][gid].remove(did)
                return 204, None
            return 404, {"error": {"code": "Request_ResourceNotFound", "message": "Resource does not exist or one of its queried reference-property objects are not present."}}
    if path == "/v1.0/devices":
        return 200, {"value": [{"id": "11111111-1111-4111-8111-111111111111", "displayName": "SYNTH-WIN-DEVICE-01", "operatingSystem": "Windows"}] if st["device_ok"] else []}
    return None


def start(repo: Path):
    reset(repo)
    policy_reset(repo)
    empty_list = _mock(repo, "live/list_managed_devices.json")["result"]
    bogus_404 = _mock(repo, "live/get_managed_device_details_error_404.json")["error"]["message"]
    route_400 = _mock(repo, "live/execute_api_request_error_route_400.json")["result"]["body"]

    global REPO_PATH
    REPO_PATH = repo

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, status, body, headers=None):
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(payload)

        def _send_empty(self, status):
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}") if n else None

        def do_POST(self):
            path = urlparse(self.path).path
            if path.endswith("/oauth2/v2.0/token"):
                if STATE["force"] == "token":
                    return self._send(401, {"error": "invalid_client", "error_description": "AADSTS7000215: Invalid client secret."})
                STATE["tokens_issued"] += 1
                return self._send(200, {"access_token": "tok-%d" % STATE["tokens_issued"], "expires_in": 3600})
            return self._graph("POST", path, self._body())

        def do_DELETE(self):
            return self._graph("DELETE", urlparse(self.path).path, None)

        def do_GET(self):
            return self._graph("GET", urlparse(self.path).path, None)

        def _graph(self, method, path, body):
            STATE["hits"].append((method, path))
            auth = self.headers.get("Authorization", "")
            token = auth.replace("Bearer ", "")
            if token in STATE["reject_tokens"]:
                return self._send(401, {"error": {"code": "InvalidAuthenticationToken", "message": "Access token has expired."}})
            if STATE["force"] in (403, 429) and STATE["force_times"] != 0:
                if STATE["force_times"] > 0:
                    STATE["force_times"] -= 1
                if STATE["force"] == 403:
                    return self._send(403, {"error": {"code": "Forbidden", "message": "Insufficient privileges."}})
                return self._send(429, {"error": {"code": "TooManyRequests", "message": "throttled"}},
                                  {"Retry-After": STATE["retry_after"]})
            routed = policy_route(REPO_PATH, method, path, None, body)
            if routed is not None:
                st, out = routed
                return self._send(st, out) if out is not None else self._send_empty(st)
            if path.startswith("/v1.0/deviceManagement/nosuchthing"):
                return self._send(400, route_400)
            if path == "/v1.0/deviceManagement/managedDevices" and method == "GET":
                if STATE["page"]:
                    if "skiptoken" not in (urlparse(self.path).query or ""):
                        return self._send(200, {"value": [list(STATE["devices"].values())[0]],
                                                "@odata.nextLink": "http://" + self.headers["Host"] + "/v1.0/deviceManagement/managedDevices?$skiptoken=2"})
                    return self._send(200, {"value": list(STATE["devices"].values())[1:]})
                if STATE["devices"]:
                    return self._send(200, {"value": list(STATE["devices"].values())})
                return self._send(200, empty_list)
            if path.startswith("/v1.0/deviceManagement/managedDevices/"):
                rest = path[len("/v1.0/deviceManagement/managedDevices/"):].split("/")
                dev_id = rest[0]
                if len(rest) == 1 and method == "GET":
                    if dev_id in STATE["devices"]:
                        return self._send(200, STATE["devices"][dev_id])
                    return self._send(404, {"error": {"code": "ResourceNotFound", "message": bogus_404}})
                if len(rest) == 2 and method == "POST":
                    STATE["bodies"].append((rest[1], body))
                    if dev_id in STATE["devices"]:
                        self.send_response(204)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return None
                    return self._send(404, {"error": {"code": "ResourceNotFound", "message": bogus_404}})
            if path.startswith("/v1.0/deviceManagement"):
                return self._send(200, {"value": []})
            return self._send(404, {"error": {"code": "ResourceNotFound", "message": "not found"}})

    server = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"
