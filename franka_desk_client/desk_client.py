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

"""Client for the REST API of Franka Desk (FR3), see docs/desk_api.md."""

import base64
import hashlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

import requests
import urllib3

# Desk uses a self-signed certificate.
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

REQUEST_TIMEOUT = 10.0  # s, timeout of one HTTP request
BRAKE_TIMEOUT = 60.0  # s, the brakes need up to about 25 s
CONTROL_REQUEST_PERIOD = 20.0  # s, Desk cancels a pending control request after this time
POLL_PERIOD = 1.0  # s


class DeskError(Exception):
    """A Desk request failed."""


@dataclass
class ControlToken:
    id: int
    token: str


def encode_password(user: str, password: str) -> str:
    """Encode the password as the Desk login expects it."""
    digest = hashlib.sha256(f"{password}#{user}@franka".encode()).digest()
    return base64.b64encode(",".join(str(byte) for byte in digest).encode()).decode()


class DeskClient:
    """
    Desk session of one robot.

    The methods raise DeskError when a request fails.
    """

    def __init__(
        self,
        host: str,
        user: str,
        password: str,
        logger=None,
        control_request_period: float = CONTROL_REQUEST_PERIOD,
    ):
        self.host = host
        self._url = f"https://{host}"
        self._user = user
        self._password = password
        self._log = logger or logging.getLogger(f"franka_desk_client.{host}")
        self._control_request_period = control_request_period
        self._session = requests.Session()
        self._session.verify = False
        self._token: ControlToken | None = None
        self._logged_in = False

    def set_credentials(self, user: str, password: str) -> None:
        """Set the Desk user and password for the next login."""
        self._user = user
        self._password = password

    @property
    def logged_in(self) -> bool:
        return self._logged_in

    def _call(self, method: str, path: str, ok=(200,), timeout=REQUEST_TIMEOUT, **kwargs):
        try:
            response = self._session.request(method, self._url + path, timeout=timeout, **kwargs)
        except requests.RequestException as e:
            raise DeskError(f"{method} {path}: {e}") from e
        if response.status_code not in ok:
            raise DeskError(f"{method} {path}: HTTP {response.status_code} {response.text[:200]}")
        return response

    def _token_header(self) -> dict:
        if self._token is None:
            raise DeskError("No control token.")
        return {"X-Control-Token": self._token.token}

    def answers(self) -> bool:
        """Check that Desk replies, without login."""
        try:
            self._session.get(self._url + "/", timeout=3.0)
            return True
        except requests.RequestException:
            return False

    # Session

    def login(self) -> None:
        if self._logged_in:
            return
        body = {"login": self._user, "password": encode_password(self._user, self._password)}
        response = self._call("POST", "/admin/api/login", json=body)
        self._session.cookies.set("authorization", response.text)
        self._logged_in = True

    def logout(self) -> None:
        """Release the control token (if any) and log out."""
        if not self._logged_in:
            return
        try:
            self.release_control()
            self._call("POST", "/admin/api/logout")
        finally:
            self._session.cookies.clear()
            self._logged_in = False

    # Control token

    def active_token(self) -> dict | None:
        """Return the active control token of Desk (without the secret), or None."""
        active = self._call("GET", "/admin/api/control-token").json().get("activeToken")
        if active is None:
            return None
        return {key: value for key, value in active.items() if key != "token"}

    def has_control(self) -> bool:
        if self._token is None:
            return False
        active = self.active_token()
        return active is not None and active.get("id") == self._token.id

    def _request_control(self, physical_access: bool) -> None:
        path = "/admin/api/control-token/request" + ("?force" if physical_access else "")
        data = self._call("POST", path, json={"requestedBy": self._user}).json()
        self._token = ControlToken(id=data["id"], token=data["token"])

    def release_control(self) -> None:
        if self._token is None:
            return
        token, self._token = self._token, None
        try:
            self._call("DELETE", "/admin/api/control-token", json={"token": token.token})
        except DeskError:
            # A pending request that Desk has cancelled cannot be released.
            active = self.active_token()
            if active is not None and active.get("id") == token.id:
                raise

    def take_control(
        self,
        timeout: float,
        physical_access: bool,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> bool:
        """
        Take the control token.

        When another owner has control, wait up to 'timeout' seconds for the confirmation:
        in Desk, or with 'physical_access' with the button on the Pilot. Desk cancels a
        pending request, so send it again periodically. Return False on timeout or when
        'cancelled' returns True.
        """
        if self.has_control():
            return True
        owner = self.active_token()
        if owner is None:
            self._request_control(physical_access=False)
            if self.has_control():
                return True
            owner = self.active_token()
        if timeout <= 0:
            self.release_control()
            self._log.error(f"No control: owned by '{owner.get('ownedBy') if owner else None}'.")
            return False

        self._log.warning(
            f"Control is owned by '{owner.get('ownedBy') if owner else None}'. "
            + (
                "Press the confirm button (blue circle) on the Pilot."
                if physical_access
                else "Confirm the request in Desk."
            )
        )
        deadline = time.monotonic() + timeout
        next_request = time.monotonic()
        while time.monotonic() < deadline and not cancelled():
            # Check first: a slow answer must not discard a confirmed request.
            if self._token is not None and self.has_control():
                return True
            if time.monotonic() >= next_request:
                self.release_control()
                self._request_control(physical_access)
                next_request = time.monotonic() + self._control_request_period
            time.sleep(POLL_PERIOD)
        if self._token is not None and self.has_control():
            return True
        self.release_control()
        owner = self.active_token()
        self._log.error(f"No control: owned by '{owner.get('ownedBy') if owner else None}'.")
        return False

    def activate_fci(self) -> None:
        if self._token is None:
            raise DeskError("No control token.")
        self._call("POST", "/admin/api/control-token/fci", json={"token": self._token.token})

    # Self-test and brakes

    def start_self_test(self) -> bool:
        """
        Acknowledge a self-test timeout and start the self-test.

        Return False if Desk does not start it now (for example not due).
        """
        self._call(
            "POST",
            "/admin/api/safety/recoverable-safety-errors/acknowledge?error_id=TD2Timeout",
            ok=(200, 204, 404, 424),
            headers=self._token_header(),
        )
        response = self._call(
            "POST",
            "/admin/api/safety/td2-tests/execute",
            ok=(200, 204, 424),
            headers=self._token_header(),
        )
        return response.status_code != 424

    def _brakes(self, action: str, force: bool) -> None:
        self._call(
            "POST",
            f"/desk/api/joints/{action}",
            timeout=BRAKE_TIMEOUT,
            headers=self._token_header(),
            files={"force": ("force", str(force))},
        )

    def unlock_brakes(self) -> None:
        self._brakes("unlock", force=True)

    def lock_brakes(self) -> None:
        self._brakes("lock", force=False)
