#!/usr/bin/env bash
# Konteyner olusunca bir kez: ROS bagimliliklari (rosdep) ve backend bagimliliklari.
# Web paneli ve mobil uygulama ayri repolarda (Fleet_Manegment_Web, Fleet_Manegment_Mobile).
set -euo pipefail
sudo apt-get update
rosdep update --rosdistro jazzy
rosdep install --from-paths src --ignore-src --rosdistro jazzy -y --skip-keys "joint_state_publisher_gui rviz2"
(cd fleet && uv sync --frozen)
command -v pre-commit >/dev/null || uv tool install pre-commit
pre-commit install
echo "Hazir: colcon build --symlink-install && source install/setup.bash"
