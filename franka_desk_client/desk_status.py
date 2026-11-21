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
Read-only status of one robot from Desk.

The status requests need no login and no control. See docs/desk_api.md.
"""

import requests
import urllib3

from franka_desk_client.desk_client import DeskError

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

STATUS_TIMEOUT = 2.0  # s


class DeskStatus:
    """Status reader of one robot. It has its own HTTP session."""

    def __init__(self, host: str, timeout: float = STATUS_TIMEOUT):
        self.host = host
        self._url = f"https://{host}"
        self._timeout = timeout
        self._session = requests.Session()
        self._session.verify = False

    def _get(self, path: str):
        try:
            response = self._session.get(self._url + path, timeout=self._timeout)
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as e:
            raise DeskError(f"GET {path}: {e}") from e

    def read(self) -> dict:
        """Return {"system": <system-status>, "nameplate": <robot nameplate>}."""
        return {
            "system": self._get("/admin/api/system-status"),
            "nameplate": self._get("/admin/api/robot/nameplate"),
        }
