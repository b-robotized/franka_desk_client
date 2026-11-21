#!/usr/bin/env bash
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

# Test the lifecycle node with mock Desks (test/mock_desk.py), without robots.
#
# Usage (workspace with franka_desk_client built and sourced):
#   ./test/node_test.sh [number of robots] [mock options for the last robot]
#   ./test/node_test.sh 2 --fail-unlock
#   ./test/node_test.sh 1 --owner frankaSafety --confirm-at 5
#
# The script sends configure and activate, then stops the node with SIGTERM.
# Expected: all robots unlocked, then locked and logged out.
set -u
# Local DDS, no Zenoh router needed. With rmw_zenoh_cpp, SIGTERM to the node
# also reaches this script.
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
ROBOTS=${1:-1}
shift || true
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
TMP=$(mktemp -d)
trap 'kill $(jobs -p) 2> /dev/null; rm -rf "$TMP"' EXIT
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$TMP/key.pem" -out "$TMP/cert.pem" \
    -days 1 -subj /CN=mock 2> /dev/null

HOSTNAMES=""
for ((i = 1; i <= ROBOTS; i++)); do
    OPTIONS=()
    if ((i == ROBOTS)); then OPTIONS=("$@"); fi
    python3 "$DIR/mock_desk.py" "127.0.0.$((i + 1))" 8443 "$TMP/cert.pem" "$TMP/key.pem" \
        "${OPTIONS[@]}" > "$TMP/desk$i.log" 2>&1 &
    HOSTNAMES="$HOSTNAMES${HOSTNAMES:+, }\"127.0.0.$((i + 1)):8443\""
done
sleep 1

cat > "$TMP/params.yaml" << YAML
/**:
  ros__parameters:
    hostnames: [$HOSTNAMES]
    username: "admin"
    password: "secret"
    request_physical_access: true
    control_timeout: 30
    self_test_duration: 1
YAML

ros2 run franka_desk_client franka_desk_client_node --ros-args --params-file "$TMP/params.yaml" \
    > "$TMP/node.log" 2>&1 &
NODE=$!
sleep 3
ros2 lifecycle set /franka_desk_client configure
ros2 lifecycle set /franka_desk_client activate
ros2 lifecycle get /franka_desk_client
echo "=== status"
timeout 10 ros2 topic echo --once /franka_desk_client/hardware_status \
    | grep -E "device_id|health_status|error_domain"
# 'ros2 run' starts the node as a child process.
pkill -TERM -P "$NODE"
wait $NODE

echo "=== node"
sed 's/^\[[A-Z]*\] \[[0-9.]*\] \[franka_desk_client\]: //' "$TMP/node.log"
for ((i = 1; i <= ROBOTS; i++)); do
    echo "=== desk $i"
    cat "$TMP/desk$i.log"
done
