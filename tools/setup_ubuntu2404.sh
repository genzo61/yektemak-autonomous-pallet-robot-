#!/usr/bin/env bash
# Ubuntu 24.04 (Noble) icin tam kurulum: ROS 2 Jazzy + Gazebo Harmonic + proje bagimliliklari.
# Kullanim:  sudo bash tools/setup_ubuntu2404.sh
# NVIDIA surucusu kuruluysa dokunulmaz; yoksa onerilen surucu kurulur (yeniden baslatma gerekir).
# WSL2'de surucu adimi atlanir: GPU surucusu Windows'tan gelir, Ubuntu icine kurulmamali
# (bkz. docs/WSL_SETUP.md).
set -euo pipefail

if [[ $EUID -ne 0 ]]; then echo "sudo ile calistir: sudo bash $0"; exit 1; fi
. /etc/os-release
if [[ "$VERSION_CODENAME" != "noble" ]]; then echo "Bu script Ubuntu 24.04 (noble) icin. Bulunan: $VERSION_CODENAME"; exit 1; fi
TARGET_USER="${SUDO_USER:-$USER}"
IS_WSL=0
grep -qi microsoft /proc/version 2>/dev/null && IS_WSL=1

echo "==> Temel araclar"
apt-get update
apt-get install -y software-properties-common curl gnupg lsb-release locales \
  build-essential git python3-pip mesa-utils
add-apt-repository -y universe
locale-gen en_US.UTF-8 tr_TR.UTF-8

echo "==> Grafik surucusu"
if [[ $IS_WSL == 1 ]]; then
  echo "WSL2: Linux GPU surucusu kurulmaz (Windows NVIDIA surucusu kullanilir)."
  /usr/lib/wsl/lib/nvidia-smi --query-gpu=name,driver_version --format=csv,noheader 2>/dev/null \
    || echo "UYARI: GPU gorunmuyor; Windows'ta NVIDIA surucusunu guncelleyin."
elif command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null 2>&1; then
  echo "NVIDIA surucusu zaten calisiyor: $(nvidia-smi --query-gpu=name,driver_version --format=csv,noheader)"
elif lspci | grep -qi nvidia; then
  apt-get install -y ubuntu-drivers-common
  ubuntu-drivers install
  NEED_REBOOT=1
fi
[[ $IS_WSL == 1 ]] || apt-get install -y nvidia-prime 2>/dev/null || true

echo "==> ROS 2 apt deposu"
if ! dpkg -s ros2-apt-source >/dev/null 2>&1; then
  V=$(curl -s https://api.github.com/repos/ros-infrastructure/ros-apt-source/releases/latest | grep -F tag_name | awk -F\" '{print $4}')
  curl -L -o /tmp/ros2-apt-source.deb \
    "https://github.com/ros-infrastructure/ros-apt-source/releases/download/${V}/ros2-apt-source_${V}.$(. /etc/os-release && echo ${UBUNTU_CODENAME:-${VERSION_CODENAME}})_all.deb"
  apt-get install -y /tmp/ros2-apt-source.deb
fi
apt-get update
apt-get upgrade -y

echo "==> ROS 2 Jazzy + Gazebo Harmonic + proje paketleri"
apt-get install -y \
  ros-jazzy-desktop ros-dev-tools ros-jazzy-rmw-cyclonedds-cpp \
  ros-jazzy-ros-gz ros-jazzy-gz-ros2-control \
  ros-jazzy-ros2-control ros-jazzy-ros2-controllers \
  ros-jazzy-navigation2 ros-jazzy-nav2-bringup \
  ros-jazzy-slam-toolbox ros-jazzy-robot-localization \
  ros-jazzy-rosbridge-suite ros-jazzy-laser-filters \
  ros-jazzy-xacro ros-jazzy-joint-state-publisher ros-jazzy-joint-state-publisher-gui \
  ros-jazzy-teleop-twist-keyboard ros-jazzy-geographic-msgs \
  ros-jazzy-mavros ros-jazzy-mavros-extras \
  python3-numpy python3-scipy python3-yaml python3-pytest python3-websockets \
  python3-paho-mqtt python3-pil python3-colcon-common-extensions \
  nodejs npm

echo "==> MAVROS GeographicLib veri setleri"
/opt/ros/jazzy/lib/mavros/install_geographiclib_datasets.sh || echo "UYARI: geographiclib indirilemedi (sadece SITL icin gerekli)"

echo "==> rosdep"
[[ -f /etc/ros/rosdep/sources.list.d/20-default.list ]] || rosdep init
sudo -u "$TARGET_USER" rosdep update

echo "==> uv (filo backend'i fleet/ icin)"
sudo -u "$TARGET_USER" bash -c 'command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh'

echo
echo "Kurulum bitti."
echo "Simdi (sudo OLMADAN):  source tools/env_jazzy.sh && colcon build --symlink-install"
[[ "${NEED_REBOOT:-0}" == 1 ]] && echo "NVIDIA surucusu yeni kuruldu: bilgisayari YENIDEN BASLAT."
