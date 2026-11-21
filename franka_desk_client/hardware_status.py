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

"""Conversion of the Desk status to control_msgs/GenericHardwareState."""

import json

from control_msgs.msg import GenericHardwareState as State
from diagnostic_msgs.msg import KeyValue

MANUFACTURER = "Franka Robotics"

# Desk name of a recoverable safety error -> error domain
RECOVERABLE_ERROR_DOMAIN = {
    "safeInputErrorX31": State.EMERGENCY_STOP_HW,
    "safeInputErrorX32": State.PROTECTIVE_STOP_HW,
    "safeInputErrorX33": State.PROTECTIVE_STOP_HW,
    "safeInputErrorX4": State.PROTECTIVE_STOP_HW,
    "guidingEnablingDevice": State.PROTECTIVE_STOP_HW,
    "td2Timeout": State.SAFETY_STOP,
}

# safetyControllerStatus -> operational mode
OPERATIONAL_MODE = {
    "Work": State.MODE_AUTO,
    "TestAndJog": State.MODE_JOG_MANUAL,
    "Teach": State.MODE_ADMITTANCE,
    "Assist": State.MODE_ADMITTANCE,
    "MonitoredStop": State.MODE_MONITORED_STOP,
    "Recovery": State.MODE_MAINTENANCE,
    "SelfTest": State.MODE_MAINTENANCE,
}

POWER_STATE = {"On": State.POWER_ON, "Off": State.POWER_OFF}

HEALTH_NAMES = {
    State.HEALTH_UNKNOWN: "UNKNOWN",
    State.HEALTH_OK: "OK",
    State.HEALTH_DEGRADED: "DEGRADED",
    State.HEALTH_WARNING: "WARNING",
    State.HEALTH_ERROR: "ERROR",
    State.HEALTH_FATAL: "FATAL",
}


def _active(flags: dict) -> list[str]:
    """Names of the flags that are true (a list flag is true when one element is true)."""
    return [name for name, value in flags.items() if value is True or (isinstance(value, list) and any(value))]


def unreachable_state(host: str, error: str) -> State:
    """State of a robot whose Desk does not answer."""
    return State(
        health_status=State.HEALTH_UNKNOWN,
        connectivity_status=State.CONNECT_DOWN,
        manufacturer=MANUFACTURER,
        state_details=[KeyValue(key="host", value=host), KeyValue(key="error", value=error)],
    )


def robot_state(host: str, status: dict) -> State:
    """Convert DeskStatus.read() to GenericHardwareState."""
    system = status["system"]
    nameplate = status["nameplate"]
    safety = system.get("safety") or {}
    derived = system.get("derived") or {}
    token = system.get("controlToken") or {}
    controller_status = safety.get("safetyControllerStatus") or ""

    recoverable_errors = _active(safety.get("recoverableErrors") or {})
    status_reasons = _active(safety.get("safetyControllerStatusReason") or {})
    joint_limit = any((safety.get("demandedRecoveries") or {}).get("jointLimitViolation") or [])
    robot_errors = (system.get("robot") or {}).get("robotErrors") or []
    warnings = _active(safety.get("activeWarnings") or {})
    self_test = (derived.get("td2Tests") or {}).get("status") or ""
    arm_connected = nameplate.get("status") == "Connected"

    domains = [RECOVERABLE_ERROR_DOMAIN.get(name, State.ERROR_HW) for name in recoverable_errors]
    if status_reasons:
        domains.append(State.ERROR_HW)
    if joint_limit:
        domains.append(State.ERROR_OVER_TRAVEL)
    if robot_errors:
        domains.append(State.ERROR_SW)
    if controller_status == "SafetyError":
        domains.append(State.SAFETY_STOP)

    if "nonRecoverableSafetyError" in status_reasons:
        health = State.HEALTH_FATAL
    elif domains or not arm_connected:
        health = State.HEALTH_ERROR
    elif warnings or self_test != "OK":
        health = State.HEALTH_WARNING
    else:
        health = State.HEALTH_OK

    active_token = token.get("activeToken") or {}
    details = {
        "host": host,
        "robot_serial": nameplate.get("robotSerial", ""),
        "safety_controller_status": controller_status,
        "operating_mode": derived.get("operatingMode") or "",
        "brakes": ",".join(safety.get("brakeState") or []),
        "sto_state": safety.get("stoState") or "",
        "self_test_status": self_test,
        "time_to_self_test_s": str(safety.get("timeToTd2", "")),
        "control_owner": active_token.get("ownedBy") or "",
        "fci_active": str(bool(token.get("fciActive"))).lower(),
        "safety_errors": ",".join(recoverable_errors + status_reasons),
        "warnings": ",".join(warnings),
        "robot_errors": json.dumps(robot_errors) if robot_errors else "",
        "startup": (system.get("startup") or {}).get("tag", ""),
    }
    return State(
        health_status=health,
        error_domain=list(dict.fromkeys(domains)),
        operational_mode=OPERATIONAL_MODE.get(controller_status, State.MODE_UNKNOWN),
        power_state=POWER_STATE.get((safety.get("powerState") or {}).get("robot"), State.POWER_UNKNOWN),
        connectivity_status=State.CONNECT_UP if arm_connected else State.CONNECT_FAILURE,
        manufacturer=MANUFACTURER,
        model=nameplate.get("robotLabel", ""),
        state_details=[KeyValue(key=key, value=value) for key, value in details.items()],
    )


def summary(state: State) -> str:
    """One line for the log: health and errors."""
    details = {kv.key: kv.value for kv in state.state_details}
    text = HEALTH_NAMES.get(state.health_status, "?")
    for key in ("safety_controller_status", "safety_errors", "warnings", "robot_errors", "error"):
        if details.get(key):
            text += f", {key}: {details[key]}"
    return text
