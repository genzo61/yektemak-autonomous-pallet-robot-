#!/bin/bash
# SLAM'i kayitli bag ile tekrar kosar: ayni veride farkli slam_toolbox ayarlarini karsilastirmak icin.
#
#   ros2 launch movera_bringup indoor_slam.launch.py mode:=mapping record:=true out_dir:=/tmp/s
#   python3 tools/bag_strip_map_tf.py /tmp/s/bag /tmp/s/bag_nomap
#   tools/slam_replay.sh /tmp/s/bag_nomap my_slam.yaml /tmp/r1 [hiz]
#   ros2 run movera_mapping map_report --slam /tmp/r1/slam_map.yaml --csv /tmp/r1/trajectory_mapping.csv ...
#
# Iki tekrari paralel kosmak icin farkli ROS_DOMAIN_ID ver. slam_toolbox sync modda calisir (tarama atlanmaz).
set -e
BAG=$1; PARAMS=$2; OUT=$3; RATE=${4:-1.0}
[ -n "$OUT" ] || { echo "kullanim: $0 <bag> <slam_params.yaml> <cikis_dizini> [hiz]"; exit 1; }
mkdir -p "$OUT"
ros2 launch slam_toolbox online_sync_launch.py slam_params_file:="$PARAMS" use_sim_time:=true autostart:=true \
  > "$OUT/slam.log" 2>&1 &
SLAM=$!
ros2 run movera_mapping trajectory_logger --ros-args -p use_sim_time:=true -p csv:="$OUT/trajectory_mapping.csv" \
  > "$OUT/logger.log" 2>&1 &
LOGGER=$!
sleep 4
ros2 bag play "$BAG" --clock 100 -r "$RATE" --disable-keyboard-controls > "$OUT/play.log" 2>&1
sleep 3
ros2 service call /slam_toolbox/serialize_map slam_toolbox/srv/SerializePoseGraph "{filename: '$OUT/slam_map'}" \
  > /dev/null 2>&1
ros2 run nav2_map_server map_saver_cli -f "$OUT/slam_map" --occ 0.65 --free 0.196 --ros-args -p use_sim_time:=true \
  > "$OUT/saver.log" 2>&1
# betik etkilesimsiz: arka plan isleri SIGINT'i yok sayar, TERM gonder
kill -TERM $SLAM $LOGGER 2>/dev/null || true
for _ in $(seq 20); do kill -0 $SLAM $LOGGER 2>/dev/null || break; sleep 0.5; done
kill -KILL $SLAM $LOGGER 2>/dev/null || true
echo "REPLAY_DONE $OUT"
