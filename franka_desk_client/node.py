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
Lifecycle node that controls one or more Franka robots through Desk.

- configure: log in, take control, run the self-test
- activate: unlock the brakes, activate the FCI
- deactivate: lock the brakes
- cleanup: release control, log out
- shutdown / stop signal: lock the brakes (relock_on_exit), release control, log out

In all states, a thread reads the robot status from Desk (read only, no login)
and publishes it on ~/hardware_status (control_msgs/HardwareStatus).

Every 23 h the node renews the session and runs the self-test again: Desk
gives control to 'frankaSafety' when the self-test is older than 24 h.
"""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import rclpy
from control_msgs.msg import GenericHardwareState, HardwareDeviceStatus, HardwareStatus
from rclpy.executors import ExternalShutdownException
from rclpy.lifecycle import Node, State, TransitionCallbackReturn

from franka_desk_client.desk_client import DeskClient, DeskError
from franka_desk_client.desk_status import DeskStatus
from franka_desk_client.hardware_status import robot_state, summary, unreachable_state
from franka_desk_client.parameters import franka_desk_client
from franka_desk_client.robot_group import RobotGroup

SESSION_RENEW_PERIOD = 23 * 3600.0  # s

SUCCESS = TransitionCallbackReturn.SUCCESS
FAILURE = TransitionCallbackReturn.FAILURE


class FrankaDeskClientNode(Node):
    def __init__(self):
        super().__init__("franka_desk_client")
        self._param_listener = franka_desk_client.ParamListener(self)
        self._params = self._param_listener.get_params()
        self._group = RobotGroup(
            [
                DeskClient(host, "", "", logger=self.get_logger())
                for host in self._params.hostnames
            ],
            logger=self.get_logger(),
        )
        self._active = False
        self._renew_timer = None
        self.get_logger().info(f"Robots: {', '.join(self._params.hostnames)}")

        self._status_pub = self.create_publisher(HardwareStatus, "~/hardware_status", 10)
        self._status_readers = [DeskStatus(host) for host in self._params.hostnames]
        self._status_summary = {}
        self._status_stop = threading.Event()
        self._status_thread = threading.Thread(target=self._publish_status, daemon=True)
        self._status_thread.start()

    def _read_state(self, reader: DeskStatus):
        try:
            return robot_state(reader.host, reader.read())
        except DeskError as e:
            return unreachable_state(reader.host, str(e))

    def _status_message(self, pool: ThreadPoolExecutor) -> HardwareStatus:
        msg = HardwareStatus(hardware_id=self.get_name())
        msg.header.stamp = self.get_clock().now().to_msg()
        for reader, state in zip(
            self._status_readers, pool.map(self._read_state, self._status_readers)
        ):
            device = HardwareDeviceStatus(device_id=reader.host, hardware_status=[state])
            device.header.stamp = msg.header.stamp
            msg.hardware_device_states.append(device)
            self._log_change(reader.host, state)
        return msg

    def _publish_status(self) -> None:
        """Read the status of all robots and publish it every 'status_period' seconds."""
        period = self._params.status_period
        with ThreadPoolExecutor(max_workers=len(self._status_readers)) as pool:
            while not self._status_stop.is_set():
                start = time.monotonic()
                try:
                    msg = self._status_message(pool)
                    if not self._status_stop.is_set():
                        self._status_pub.publish(msg)
                except Exception as e:
                    # A stop signal invalidates the context.
                    if not rclpy.ok():
                        break
                    self.get_logger().error(f"Status: {e!r}", throttle_duration_sec=60.0)
                self._status_stop.wait(max(0.0, period - (time.monotonic() - start)))

    def _log_change(self, host: str, state: GenericHardwareState) -> None:
        text = summary(state)
        if self._status_summary.get(host) != text:
            self._status_summary[host] = text
            if state.health_status == GenericHardwareState.HEALTH_OK:
                self.get_logger().info(f"[{host}] Status: {text}")
            else:
                self.get_logger().warning(f"[{host}] Status: {text}")

    def stop_status(self) -> None:
        self._status_stop.set()
        self._status_thread.join(timeout=5.0)

    @staticmethod
    def _cancelled() -> bool:
        return not rclpy.ok()

    def _connect(self) -> bool:
        p = self._params
        timeout = p.control_timeout if p.wait_for_control else 0
        if not self._group.connect(timeout, p.request_physical_access, self._cancelled):
            return False
        if not self._group.run_self_test(p.self_test_duration, self._cancelled):
            self._group.disconnect(relock=False)
            return False
        return True

    def on_configure(self, state: State) -> TransitionCallbackReturn:
        self._params = self._param_listener.get_params()
        if not self._params.password.strip():
            self.get_logger().error("Parameter 'password' is empty.")
            return FAILURE
        for robot in self._group.robots.values():
            robot.set_credentials(self._params.username, self._params.password)
        if not self._connect():
            return FAILURE
        self._renew_timer = self.create_timer(SESSION_RENEW_PERIOD, self._renew_session)
        return SUCCESS

    def on_activate(self, state: State) -> TransitionCallbackReturn:
        if not self._group.unlock(self._params.activate_fci):
            return FAILURE
        self._active = True
        return SUCCESS

    def on_deactivate(self, state: State) -> TransitionCallbackReturn:
        if not self._group.lock():
            return FAILURE
        self._active = False
        return SUCCESS

    def on_cleanup(self, state: State) -> TransitionCallbackReturn:
        self._stop_renew_timer()
        return SUCCESS if self._group.disconnect(relock=False) else FAILURE

    def on_shutdown(self, state: State) -> TransitionCallbackReturn:
        self._stop_renew_timer()
        relock = self._active or self._params.relock_on_exit
        self._active = False
        return SUCCESS if self._group.disconnect(relock=relock) else FAILURE

    def release_on_exit(self) -> None:
        """Lock (relock_on_exit), release control and log out when the process stops."""
        # The ROS logger cannot publish to /rosout after the shutdown.
        logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")
        log = logging.getLogger(self.get_name())
        self._group.set_logger(log)
        log.info("Stopping: lock, release control, log out.")
        self._group.disconnect(relock=self._params.relock_on_exit)

    def _stop_renew_timer(self) -> None:
        if self._renew_timer is not None:
            self.destroy_timer(self._renew_timer)
            self._renew_timer = None

    def _renew_session(self) -> None:
        """Log in again and run the self-test before 24 h; restore the unlocked state."""
        self.get_logger().info("Renewing the Desk sessions and the self-test.")
        if self._active and not self._group.lock():
            self.get_logger().error("Renew: lock failed.")
            return
        self._group.disconnect(relock=False)
        if not self._connect():
            self.get_logger().error("Renew failed: no control. Run configure again.")
            return
        if self._active and not self._group.unlock(self._params.activate_fci):
            self.get_logger().error("Renew: unlock failed.")
            self._active = False


def main(args=None):
    rclpy.init(args=args)
    node = FrankaDeskClientNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    except Exception:
        # A stop signal during a long callback invalidates the context.
        if rclpy.ok():
            raise
    finally:
        node.stop_status()
        node.release_on_exit()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
