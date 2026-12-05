#!/usr/bin/env bash
# Saglikli: Gazebo sunucusu ve filo koprusu sureci calisiyor.
pgrep -f "gz sim" >/dev/null || pgrep -f "gzserver" >/dev/null || exit 1
pgrep -f "fleet_bridge" >/dev/null || exit 1
