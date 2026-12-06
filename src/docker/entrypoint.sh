#!/usr/bin/env bash
# Basliksiz (gui:=false) simulasyon + Nav2, ardindan robot ajanlari ve filo koprusu.
# MOVERA_SCENARIO=port: liman demosu (MOVERA_ROBOTS robot); varsayilan factory. Filo backend'i ayri
# konteynerde calisir (external_fleet:=true); kopru FLEET_URL'ye MOVERA_BRIDGE_TOKEN ile baglanir.
set -euo pipefail
# ROS/colcon kurulum betikleri tanimsiz degisken okur: -u yalniz burada kapali
set +u
source /ws/install/setup.bash
set -u
: "${MOVERA_BRIDGE_TOKEN:?MOVERA_BRIDGE_TOKEN gerekli (filo backendi ile ayni)}"

if [[ $# -gt 0 ]]; then
  exec "$@"
fi

if [[ "${MOVERA_SCENARIO:-factory}" == "port" ]]; then
  # Liman demosu: sim + Nav2 + ajanlar + kopru tek launch'ta (zamanlayicilarla sirali)
  ros2 launch movera_bringup port_demo.launch.py gui:=false robots:="${MOVERA_ROBOTS:-3}" \
    auto:="${MOVERA_AUTO}" external_fleet:=true fleet_url:="${FLEET_URL}" \
    bridge_token:="${MOVERA_BRIDGE_TOKEN}" &
  sim=$!
  trap 'kill -TERM "$sim" 2>/dev/null; wait' TERM INT
  wait "$sim"
  exit $?
fi

ros2 launch movera_bringup fleet_sim.launch.py gui:=false rviz:=false &
sim=$!
trap 'kill -TERM "$sim" ${bridge:-} 2>/dev/null; wait' TERM INT

# Nav2 yiginlari ayaga kalksin (fleet_demo.launch.py ile ayni bekleme)
sleep "${FLEET_START_DELAY}"
ros2 launch movera_fleet_bridge fleet.launch.py external_fleet:=true \
  fleet_url:="${FLEET_URL}" bridge_token:="${MOVERA_BRIDGE_TOKEN}" auto:="${MOVERA_AUTO}" profile:=small &
bridge=$!

# Biri durursa konteyner durur (docker yeniden baslatir)
wait -n "$sim" "$bridge"
status=$?
kill -TERM "$sim" "$bridge" 2>/dev/null || true
wait || true
exit "$status"
