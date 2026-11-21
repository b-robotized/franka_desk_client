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

"""Fixtures: mock Desks (test/mock_desk.py) with a self-signed certificate."""

import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from franka_desk_client.desk_client import DeskClient

MOCK = Path(__file__).with_name("mock_desk.py")


@pytest.fixture(scope="session")
def certificate(tmp_path_factory):
    folder = tmp_path_factory.mktemp("cert")
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1"]
        + ["-subj", "/CN=mock", "-keyout", folder / "key.pem", "-out", folder / "cert.pem"],
        check=True,
        capture_output=True,
    )
    return folder / "cert.pem", folder / "key.pem"


@pytest.fixture
def desk(certificate):
    """Start mock Desks; return a function that starts one and returns its host."""
    processes = []

    def start(*options):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        cert, key = certificate
        processes.append(
            subprocess.Popen(
                [sys.executable, MOCK, "127.0.0.1", str(port), cert, key, *options],
                stdout=subprocess.DEVNULL,
            )
        )
        host = f"127.0.0.1:{port}"
        client = DeskClient(host, "admin", "secret")
        for _ in range(50):
            if client.answers():
                return host
            time.sleep(0.1)
        raise RuntimeError("mock Desk does not start")

    yield start
    for process in processes:
        process.kill()
