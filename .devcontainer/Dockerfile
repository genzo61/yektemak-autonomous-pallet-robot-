# Gelistirme ortami: ROS 2 Jazzy (Gazebo Harmonic, Nav2) + uv + Node 22 (feature). Simulasyon basliksiz
# calistirilir (gui:=false). Kullanici "ubuntu" (uid 1000, ros:jazzy imajinda hazir).
FROM ros:jazzy-ros-base-noble
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
ENV DEBIAN_FRONTEND=noninteractive
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /uvx /usr/local/bin/
RUN apt-get update && apt-get install -y --no-install-recommends \
      ros-jazzy-rmw-cyclonedds-cpp python3-colcon-common-extensions python3-pytest python3-websockets \
      git sudo procps \
 && echo "ubuntu ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/ubuntu \
 && rm -rf /var/lib/apt/lists/*
RUN echo "source /opt/ros/jazzy/setup.bash" >> /home/ubuntu/.bashrc \
 && echo '[ -f "$PWD/tools/env_jazzy.sh" ] && source "$PWD/tools/env_jazzy.sh"' >> /home/ubuntu/.bashrc
