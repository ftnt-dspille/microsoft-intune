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
    STATE.clear()
    STATE.update({"devices": {}, "tokens_issued": 0, "reject_tokens": set(), "force": None,
                  "force_times": 0, "hits": [], "bodies": [], "page": False, "retry_after": "0"})


def _mock(repo: Path, name):
    return json.loads((repo / "mocks" / name).read_text())


def start(repo: Path):
    reset(repo)
    empty_list = _mock(repo, "live/list_managed_devices.json")["result"]
    bogus_404 = _mock(repo, "live/get_managed_device_details_error_404.json")["error"]["message"]
    route_400 = _mock(repo, "live/execute_api_request_error_route_400.json")["result"]["body"]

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
