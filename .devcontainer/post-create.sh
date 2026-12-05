#!/usr/bin/env bash
# Konteyner olusunca bir kez: ROS bagimliliklari (rosdep), backend, web ve mobil bagimliliklari.
set -euo pipefail
sudo apt-get update
rosdep update --rosdistro jazzy
rosdep install --from-paths src --ignore-src --rosdistro jazzy -y --skip-keys "joint_state_publisher_gui rviz2"
(cd fleet && uv sync --frozen)
(cd web && npm ci)
(cd mobile && npm ci)
command -v pre-commit >/dev/null || uv tool install pre-commit
pre-commit install
echo "Hazir: colcon build --symlink-install && source install/setup.bash"
