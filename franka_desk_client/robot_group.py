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
Group of robots that are always used together.

Each action runs on all robots in parallel. When it fails on one robot, the
group returns the other robots to the previous state.
"""

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from franka_desk_client.desk_client import DeskClient, DeskError

POLL_PERIOD = 1.0  # s


class RobotGroup:
    def __init__(self, robots: list[DeskClient], logger=None):
        self.robots = {robot.host: robot for robot in robots}
        self._log = logger or logging.getLogger("franka_desk_client")
        self._executor = ThreadPoolExecutor(max_workers=len(self.robots))

    def set_logger(self, logger) -> None:
        self._log = logger
        for robot in self.robots.values():
            robot._log = logger

    def _run(
        self,
        action: str,
        func: Callable[[DeskClient], bool | None],
        hosts: list[str] | None = None,
    ) -> list[str]:
        """Run 'func' on the robots in parallel; return the hosts where it succeeded."""
        hosts = list(self.robots) if hosts is None else hosts
        futures = {host: self._executor.submit(func, self.robots[host]) for host in hosts}
        succeeded = []
        for host, future in futures.items():
            try:
                ok = future.result() is not False
                error = "" if ok else "not done"
            except DeskError as e:
                ok, error = False, str(e)
            if ok:
                succeeded.append(host)
                self._log.info(f"[{host}] {action}: done")
            else:
                self._log.error(f"[{host}] {action} failed: {error}")
        return succeeded

    def connect(
        self,
        control_timeout: float,
        physical_access: bool,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> bool:
        """Log in and take control of all robots. On failure, disconnect all robots."""

        def connect_one(robot: DeskClient) -> bool:
            robot.login()
            return robot.take_control(control_timeout, physical_access, cancelled)

        if len(self._run("connect", connect_one)) == len(self.robots):
            return True
        self.disconnect(relock=False)
        return False

    def run_self_test(
        self, duration: float, cancelled: Callable[[], bool] = lambda: False
    ) -> bool:
        """Start the self-test on all robots and wait 'duration' seconds for the end."""
        started = []

        def start_one(robot: DeskClient) -> None:
            if robot.start_self_test():
                started.append(robot.host)
            else:
                self._log.info(f"[{robot.host}] Desk does not start a self-test now (not due).")

        if len(self._run("start self-test", start_one)) != len(self.robots):
            return False
        if not started:
            return True
        self._log.info(f"Self-test runs on {', '.join(started)}. Waiting {duration:.0f} s.")
        # Desk has no request for the end of the self-test.
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            if cancelled():
                return False
            time.sleep(POLL_PERIOD)
        return True

    def unlock(self, activate_fci: bool) -> bool:
        """Unlock the brakes (and activate the FCI). On failure, lock the robots again."""

        def unlock_one(robot: DeskClient) -> None:
            robot.unlock_brakes()
            if activate_fci:
                robot.activate_fci()

        unlocked = self._run("unlock", unlock_one)
        if len(unlocked) == len(self.robots):
            return True
        self._log.error("Unlock failed on a robot. Locking the other robots again.")
        self._run("lock", DeskClient.lock_brakes, unlocked)
        return False

    def lock(self) -> bool:
        return len(self._run("lock", DeskClient.lock_brakes)) == len(self.robots)

    def disconnect(self, relock: bool) -> bool:
        """Lock (if 'relock') the robots under control, release control and log out."""
        logged_in = [host for host, robot in self.robots.items() if robot.logged_in]
        if not logged_in:
            return True
        ok = True
        if relock:
            controlled = [host for host in logged_in if self._has_control(host)]
            ok = len(self._run("lock", DeskClient.lock_brakes, controlled)) == len(controlled)
        return len(self._run("logout", DeskClient.logout, logged_in)) == len(logged_in) and ok

    def _has_control(self, host: str) -> bool:
        try:
            return self.robots[host].has_control()
        except DeskError:
            return False

    def check_desk(self) -> list[str]:
        """Return the hosts where Desk does not answer."""
        return [host for host, robot in self.robots.items() if not robot.answers()]
