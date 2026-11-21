#!/usr/bin/env python3
# Copyright 2026 b»robotized group
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""
Mock of the Franka Desk REST API (docs/desk_api.md), for tests without a robot.

Usage: mock_desk.py <host> <port> <certfile> <keyfile> [options]
  --user USER --password PASSWORD   login data (default: admin / secret)
  --owner NAME          another owner has control (for example frankaSafety)
  --confirm-at S        S seconds after the start, confirm the pending request
                        (button press on the Pilot)
  --request-timeout S   Desk cancels a pending request after S seconds (default 20)
  --fail-unlock         the unlock fails (HTTP 500)
  --safety-error NAME   the status reports this recoverable safety error
                        (for example fsoeConnectionError)
"""

import argparse
import itertools
import json
import secrets
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from franka_desk_client.desk_client import encode_password  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("host")
parser.add_argument("port", type=int)
parser.add_argument("certfile")
parser.add_argument("keyfile")
parser.add_argument("--user", default="admin")
parser.add_argument("--password", default="secret")
parser.add_argument("--owner")
parser.add_argument("--confirm-at", type=float)
parser.add_argument("--request-timeout", type=float, default=20.0)
parser.add_argument("--fail-unlock", action="store_true")
parser.add_argument("--safety-error")
args = parser.parse_args()

lock = threading.Lock()
ids = itertools.count(1)
session = secrets.token_hex(8)
start_time = time.monotonic()
state = {
    # active token: {"id", "token", "ownedBy"} or None
    "active": {"id": 0, "token": "other", "ownedBy": args.owner} if args.owner else None,
    "pending": {},  # token -> {"id", "time", "user"}
    "locked": True,
    "fci": False,
}


def log(text):
    print(f"[desk {args.host}] {text}", flush=True)


def update_pending():
    """Cancel old requests; confirm the pending request at --confirm-at."""
    now = time.monotonic()
    for token, request in list(state["pending"].items()):
        if now - request["time"] > args.request_timeout:
            del state["pending"][token]
            log(f"request {request['id']} cancelled")
        elif args.confirm_at is not None and now - start_time >= args.confirm_at:
            state["active"] = {"id": request["id"], "token": token, "ownedBy": request["user"]}
            state["pending"].clear()
            state["fci"] = False
            log(f"request {request['id']} confirmed")
            return


def system_status():
    """Short form of GET /admin/api/system-status."""
    locked = state["locked"]
    active = state["active"]
    error = args.safety_error
    return {
        "safety": {
            "safetyControllerStatus": "Recovery" if error else ("Idle" if locked else "Work"),
            "brakeState": ["Locked" if locked else "Unlocked"] * 7,
            "stoState": "SafeTorqueOff" if locked else "Off",
            "timeToTd2": 86000,
            "activeWarnings": {"temperatureHigh": False},
            "recoverableErrors": {"td2Timeout": False, **({error: True} if error else {})},
            "demandedRecoveries": {"jointLimitViolation": [False] * 7},
            "safetyControllerStatusReason": {"nonRecoverableSafetyError": False},
            "powerState": {"robot": "On", "endEffector": "Off"},
        },
        "robot": {"robotErrors": []},
        "controlToken": {
            "activeToken": {"id": active["id"], "ownedBy": active["ownedBy"]} if active else None,
            "fciActive": state["fci"],
        },
        "startup": {"tag": "Started"},
        "derived": {
            "operatingMode": "Execution" if state["fci"] else "Programming",
            "td2Tests": {"status": "OK"},
        },
    }


NAMEPLATE = {
    "status": "Connected",
    "robotSerial": "000000-00000",
    "robotLabel": "Franka Research 3 Arm",
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *a):
        pass

    def _reply(self, code, body=""):
        data = (json.dumps(body) if isinstance(body, dict) else body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        length = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(length) if length else b""

    def _logged_in(self):
        return f"authorization={session}" in self.headers.get("Cookie", "")

    def _has_control(self):
        active = state["active"]
        return active is not None and self.headers.get("X-Control-Token") == active["token"]

    def do_GET(self):
        if self.path == "/":
            return self._reply(200, "<html>Desk</html>")
        if self.path == "/admin/api/system-status":
            with lock:
                return self._reply(200, system_status())
        if self.path == "/admin/api/robot/nameplate":
            return self._reply(200, NAMEPLATE)
        if not self._logged_in():
            return self._reply(401)
        if self.path == "/admin/api/control-token":
            with lock:
                update_pending()
                return self._reply(200, {"activeToken": state["active"]})
        self._reply(404)

    def do_DELETE(self):
        body = json.loads(self._body() or b"{}")
        if not self._logged_in():
            return self._reply(401)
        if self.path != "/admin/api/control-token":
            return self._reply(404)
        with lock:
            update_pending()
            token = body.get("token")
            if state["active"] and state["active"]["token"] == token:
                state["active"] = None
                state["fci"] = False
                log("control released")
                return self._reply(200)
            if token in state["pending"]:
                del state["pending"][token]
                return self._reply(200)
        self._reply(400, "unknown token")

    def do_POST(self):
        raw = self._body()
        path = self.path
        if path == "/admin/api/login":
            body = json.loads(raw)
            if body == {
                "login": args.user,
                "password": encode_password(args.user, args.password),
            }:
                log("login")
                return self._reply(200, session)
            return self._reply(401, "wrong login")
        if not self._logged_in():
            return self._reply(401)
        with lock:
            update_pending()
            if path == "/admin/api/logout":
                log("logout")
                return self._reply(200)
            if path.startswith("/admin/api/control-token/request"):
                user = json.loads(raw)["requestedBy"]
                request = {"id": next(ids), "time": time.monotonic(), "user": user}
                token = secrets.token_hex(8)
                if state["active"] is None:
                    state["active"] = {"id": request["id"], "token": token, "ownedBy": user}
                else:
                    state["pending"][token] = request
                forced = path.endswith("?force")
                log(f"control request {request['id']}{' (physical access)' if forced else ''}")
                return self._reply(200, {"id": request["id"], "token": token})
            if path == "/admin/api/control-token/fci":
                token = json.loads(raw).get("token")
                if state["active"] is None or state["active"]["token"] != token:
                    return self._reply(403)
                state["fci"] = True
                log("FCI active")
                return self._reply(200)
            if not self._has_control():
                return self._reply(403, "no control")
            if path.startswith("/admin/api/safety/recoverable-safety-errors/acknowledge"):
                return self._reply(424, "NoAckRequired")
            if path == "/admin/api/safety/td2-tests/execute":
                log("self-test")
                return self._reply(200)
            if path in ("/desk/api/joints/unlock", "/desk/api/joints/lock"):
                if b'name="force"' not in raw:
                    return self._reply(400, "force missing")
                unlock = path.endswith("unlock")
                if unlock and args.fail_unlock:
                    return self._reply(500, "unlock failed")
                state["locked"] = not unlock
                if not unlock:
                    state["fci"] = False
                log("unlocked" if unlock else "locked")
                return self._reply(200)
        self._reply(404)


server = ThreadingHTTPServer((args.host, args.port), Handler)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(args.certfile, args.keyfile)
server.socket = context.wrap_socket(server.socket, server_side=True)
log(f"listening on port {args.port}")
server.serve_forever()
