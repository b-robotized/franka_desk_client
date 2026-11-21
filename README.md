# franka_desk_client

Client for the REST API of Franka Desk and a ROS 2 lifecycle node. The node
takes control of one or more Franka FR3 robots, runs the safety self-test,
unlocks the brakes and activates the FCI.

- ROS 2 Jazzy, Python (`rclpy`, `requests`)
- FR3 only
- License: Apache-2.0, see [LICENSE](LICENSE)

Franka does not document the Desk API. [docs/desk_api.md](docs/desk_api.md)
lists the requests that this package uses and how Desk answers.

## Lifecycle node

```bash
ros2 run franka_desk_client franka_desk_client_node --ros-args --params-file <file>
ros2 launch franka_desk_client franka_desk_client.launch.xml params_file:=<file>
```

The node starts in `unconfigured` and does not access the robots. The
lifecycle transitions come only from outside, for example:

```bash
ros2 lifecycle set /franka_desk_client configure   # log in, take control, self-test (about 2 min)
ros2 lifecycle set /franka_desk_client activate    # unlock the brakes, activate the FCI
ros2 lifecycle set /franka_desk_client deactivate  # lock the brakes
ros2 lifecycle set /franka_desk_client cleanup     # release control, log out
```

| Transition | Action on all robots |
|---|---|
| configure | Log in, take control, run the self-test |
| activate | Unlock the brakes, activate the FCI |
| deactivate | Lock the brakes |
| cleanup | Release control, log out |
| shutdown, stop signal (SIGINT, SIGTERM) | Lock the brakes (`relock_on_exit`), release control, log out |

All robots share the parameters and one lifecycle state. Each transition runs
on all robots in parallel. When it fails on one robot, the node returns the
other robots to the previous state (for example, it locks them again when the
unlock of one robot fails).

Every 23 h the node logs in again and runs the self-test. It restores the
unlocked state after that.

### Control and the 24 h self-test

Only one owner has control of a robot. When the self-test is older than 24 h,
the owner is `frankaSafety`. Then only a request with physical access takes
control: set `request_physical_access: true` and press the confirm button
(blue circle) on the Pilot within `control_timeout`. Desk cancels a request
after about 20 s, so the node sends it again every 20 s.

When a Desk user has control, the user confirms the request in Desk.

### Parameters

See [config/franka_desk_client.yaml](config/franka_desk_client.yaml) and
[franka_desk_client/parameters.yaml](franka_desk_client/parameters.yaml).

| Parameter | Default | Description |
|---|---|---|
| `hostnames` | `["localhost"]` | Desk address of each robot. On the FR3, Desk also answers on the FCI address. |
| `username`, `password` | `admin`, `""` | Desk login. Configure fails when the password is empty. |
| `wait_for_control` | `true` | Wait `control_timeout` s for the confirmation when another owner has control. |
| `request_physical_access` | `false` | Confirm with the button on the Pilot. Necessary after 24 h without self-test. |
| `control_timeout` | `20` | Time in seconds to wait for the confirmation. |
| `self_test_duration` | `120` | Time in seconds to wait for the end of the self-test. Desk does not report it. |
| `activate_fci` | `true` | Activate the FCI after the unlock. |
| `relock_on_exit` | `true` | Lock the brakes when the node stops. |

## Python client

```python
from franka_desk_client.desk_client import DeskClient

robot = DeskClient("172.16.0.2", "admin", "<password>")
robot.login()
if robot.take_control(timeout=60, physical_access=True):
    robot.start_self_test()
    ...
    robot.unlock_brakes()
    robot.activate_fci()
robot.logout()
```

`RobotGroup` (`franka_desk_client/robot_group.py`) runs the same actions on
several robots in parallel, with the rollback described above.

## Tests

`test/mock_desk.py` is a mock of the Desk API for tests without a robot. It can
simulate another owner (`--owner frankaSafety`), a button press
(`--confirm-at <s>`) and a failed unlock (`--fail-unlock`).

```bash
python3 -m pytest test/                      # client and group, no ROS
./test/node_test.sh 2                        # lifecycle node, 2 mock robots
./test/node_test.sh 1 --owner frankaSafety --confirm-at 5
./test/node_test.sh 2 --fail-unlock
```

## License

Copyright 2026 b»robotized group. Licensed under the Apache License, Version 2.0:
see [LICENSE](LICENSE) and [NOTICE](NOTICE).
