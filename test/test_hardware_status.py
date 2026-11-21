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

"""Tests of the conversion of the Desk status to GenericHardwareState (needs control_msgs)."""

import json
from pathlib import Path

import pytest

State = pytest.importorskip("control_msgs.msg").GenericHardwareState

from franka_desk_client.desk_status import DeskStatus  # noqa: E402
from franka_desk_client.hardware_status import (  # noqa: E402
    robot_state,
    summary,
    unreachable_state,
)

DATA = Path(__file__).with_name("data")


def details(state):
    return {kv.key: kv.value for kv in state.state_details}


def test_fsoe_connection_error_of_real_robot():
    """Status of an FR3 (BRx5-8, 2026-11-21) in Recovery after an FSoE connection error."""
    status = json.loads((DATA / "fsoe_connection_error.json").read_text())
    state = robot_state("10.42.0.203", status)
    assert state.health_status == State.HEALTH_ERROR
    assert list(state.error_domain) == [State.ERROR_HW]
    assert state.operational_mode == State.MODE_MAINTENANCE
    assert state.power_state == State.POWER_ON
    assert state.connectivity_status == State.CONNECT_UP
    assert state.model == "Franka Research 3 Arm"
    assert details(state)["safety_errors"] == "fsoeConnectionError"
    assert details(state)["brakes"] == ",".join(["Locked"] * 7)
    assert details(state)["fci_active"] == "true"
    assert summary(state) == "ERROR, safety_controller_status: Recovery, safety_errors: fsoeConnectionError"


def test_unreachable():
    state = unreachable_state("10.0.0.1", "timeout")
    assert state.connectivity_status == State.CONNECT_DOWN
    assert state.health_status == State.HEALTH_UNKNOWN


def test_mock_desk_without_login(desk):
    ok = robot_state("mock", DeskStatus(desk()).read())
    assert ok.health_status == State.HEALTH_OK
    assert details(ok)["safety_controller_status"] == "Idle"
    error = robot_state("mock", DeskStatus(desk("--safety-error", "safeInputErrorX31")).read())
    assert error.health_status == State.HEALTH_ERROR
    assert list(error.error_domain) == [State.EMERGENCY_STOP_HW]
