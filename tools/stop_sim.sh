#!/usr/bin/env bash
# Simulasyonu ve TUM ROS/Gazebo sureclerini kapatir. Kullanim:  bash tools/stop_sim.sh
# Sadece 'ros2 launch'i oldurmek yetmez: Python dugumleri arkada kalabiliyor; yeni simulasyonda
# ayni isimli ikinci dugumler olur, eski saatle TF yayinlar ("jump back in time"), harita gelmez.
pkill -INT -f "ros2 launch" 2>/dev/null
for _ in $(seq 1 10); do
  pgrep -f "ros2 launch" >/dev/null || break
  sleep 1
done
pkill -9 -f "ros2 launch" 2>/dev/null
pkill -9 -f "gz sim" 2>/dev/null
pkill -9 -f "/opt/ros/jazzy/lib/" 2>/dev/null
_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
pkill -9 -f "$_ROOT/install/" 2>/dev/null
ros2 daemon stop >/dev/null 2>&1
sleep 1
LEFT=$(pgrep -af "gz sim|/opt/ros/jazzy/lib/|$_ROOT/install/" | grep -v pgrep)
if [[ -n "$LEFT" ]]; then
  echo "Hala calisan surecler var:"
  echo "$LEFT"
else
  echo "Temiz: ROS / Gazebo sureci kalmadi."
fi
