# syntax=docker/dockerfile:1
# Movera ROS 2 Jazzy calisma alani: Gazebo Harmonic simulasyonu (basliksiz) + Nav2 + robot ajanlari + filo koprusu.
# Baglam: src/ (ROS paketleri; depodan bagimsiz derlenebilir).
#   docker build -f src/docker/Dockerfile -t movera-ros src/
ARG ROS_IMAGE=ros:jazzy-ros-base-noble

# ---- ortak taban: rosdep ile paketlerin calisma bagimliliklari
FROM ${ROS_IMAGE} AS base
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
ENV DEBIAN_FRONTEND=noninteractive
WORKDIR /ws
COPY . /tmp/src
# Sadece package.xml dosyalari bagimlilik cozumune girer (kaynak degisince bu katman bozulmaz diye
# once kopyalanir, sonra silinir).
RUN apt-get update \
 && apt-get install -y --no-install-recommends ros-jazzy-rmw-cyclonedds-cpp procps \
 && rosdep update --rosdistro jazzy \
 && rosdep install --from-paths /tmp/src --ignore-src --rosdistro jazzy -y \
      --dependency-types exec --skip-keys "joint_state_publisher_gui rviz2" \
 && rm -rf /var/lib/apt/lists/* /tmp/src

# ---- derleme
FROM base AS build
COPY . /ws/src
RUN apt-get update \
 && rosdep install --from-paths /ws/src --ignore-src --rosdistro jazzy -y --skip-keys "joint_state_publisher_gui rviz2" \
 && apt-get install -y --no-install-recommends python3-colcon-common-extensions \
 && rm -rf /var/lib/apt/lists/*
RUN source /opt/ros/jazzy/setup.bash \
 && colcon build --merge-install --event-handlers console_direct- \
      --cmake-args -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF

# ---- calisma imaji (root olmayan)
FROM base AS runtime
LABEL org.opencontainers.image.title="movera-ros" \
      org.opencontainers.image.description="Movera ROS 2 Jazzy: basliksiz Gazebo simulasyonu, Nav2, robot ajanlari, filo koprusu" \
      org.opencontainers.image.licenses="Apache-2.0"
RUN groupadd --system --gid 10001 movera \
 && useradd --system --uid 10001 --gid movera --home-dir /home/movera --create-home movera
COPY --from=build /ws/install /ws/install
COPY --chmod=0755 docker/entrypoint.sh /usr/local/bin/movera-ros
COPY --chmod=0755 docker/healthcheck.sh /usr/local/bin/movera-ros-health
ENV RMW_IMPLEMENTATION=rmw_cyclonedds_cpp \
    GZ_VERSION=harmonic \
    OPENBLAS_NUM_THREADS=1 \
    OMP_NUM_THREADS=1 \
    LIBGL_ALWAYS_SOFTWARE=1 \
    QT_QPA_PLATFORM=offscreen \
    GZ_SIM_RESOURCE_PATH=/ws/install/share/movera_gazebo/models:/ws/install/share \
    GZ_SIM_SYSTEM_PLUGIN_PATH=/ws/install/lib \
    FLEET_URL=ws://fleet:8091 \
    FLEET_START_DELAY=50 \
    MOVERA_AUTO=false
USER movera
WORKDIR /home/movera
HEALTHCHECK --interval=30s --timeout=10s --start-period=180s --retries=3 CMD ["movera-ros-health"]
ENTRYPOINT ["movera-ros"]
