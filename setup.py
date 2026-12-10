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

import os
import sys
from contextlib import redirect_stdout
from glob import glob

from setuptools import find_packages, setup

package_name = "franka_desk_client"

if len(sys.argv) >= 2 and sys.argv[1] != "clean":
    from generate_parameter_library_py.generate_python_module import run

    # Generate the parameter module into the package folder: setuptools then
    # installs it for every install layout (also --merge-install).
    # stdout goes to stderr: colcon reads the setup data from stdout.
    with redirect_stdout(sys.stderr):
        run(
            os.path.join(package_name, "parameters.py"),
            os.path.join(package_name, "parameters.yaml"),
            "",
        )

setup(
    name=package_name,
    version="0.2.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", glob("launch/*.launch.xml")),
        ("share/" + package_name + "/config", glob("config/*.yaml")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="Dr. Denis Štogl",
    maintainer_email="denis.stogl@b-robotized.com",
    description="Client for the Franka Desk REST API: control, self-test, brakes and FCI of FR3 robots.",
    license="Apache-2.0",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "franka_desk_client_node = franka_desk_client.node:main",
        ],
    },
)
