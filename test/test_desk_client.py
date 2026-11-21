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

"""Tests of DeskClient and RobotGroup against test/mock_desk.py (no ROS)."""

import time

import pytest

from franka_desk_client.desk_client import DeskClient, DeskError
from franka_desk_client.robot_group import RobotGroup


def test_free_control(desk):
    client = DeskClient(desk(), "admin", "secret")
    client.login()
    assert client.take_control(timeout=0, physical_access=False)
    assert client.start_self_test()
    client.unlock_brakes()
    client.activate_fci()
    client.lock_brakes()
    client.logout()
    assert not client.logged_in


def test_wrong_password(desk):
    client = DeskClient(desk(), "admin", "wrong")
    with pytest.raises(DeskError):
        client.login()


def test_owner_confirms_after_renewed_requests(desk):
    host = desk("--owner", "frankaSafety", "--confirm-at", "2.5", "--request-timeout", "2")
    client = DeskClient(host, "admin", "secret", control_request_period=1.0)
    client.login()
    assert client.take_control(timeout=10, physical_access=True)
    assert client.has_control()


def test_owner_does_not_confirm(desk):
    host = desk("--owner", "frankaSafety", "--request-timeout", "2")
    client = DeskClient(host, "admin", "secret", control_request_period=1.0)
    client.login()
    start = time.monotonic()
    assert not client.take_control(timeout=3, physical_access=True)
    assert time.monotonic() - start < 6
    assert client.active_token()["ownedBy"] == "frankaSafety"
    client.logout()


def test_cancelled_wait(desk):
    client = DeskClient(desk("--owner", "frankaSafety"), "admin", "secret")
    client.login()
    assert not client.take_control(timeout=60, physical_access=True, cancelled=lambda: True)


def test_group_unlock_failure_locks_other_robots(desk):
    hosts = [desk(), desk("--fail-unlock")]
    group = RobotGroup([DeskClient(host, "admin", "secret") for host in hosts])
    assert group.connect(control_timeout=0, physical_access=False)
    assert group.run_self_test(duration=0)
    assert not group.unlock(activate_fci=True)
    assert group.disconnect(relock=True)
    assert not any(robot.logged_in for robot in group.robots.values())


def test_group_connect_failure_disconnects_all(desk):
    hosts = [desk(), desk("--owner", "someone")]
    group = RobotGroup([DeskClient(host, "admin", "secret") for host in hosts])
    assert not group.connect(control_timeout=0, physical_access=False)
    assert not any(robot.logged_in for robot in group.robots.values())
