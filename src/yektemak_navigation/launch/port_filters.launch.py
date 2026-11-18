"""Liman costmap filtreleri: keepout + hiz bolgeleri (tum filo icin TEK set).

  ros2 launch yektemak_navigation port_filters.launch.py speed_mask:=.../port_large_speed.yaml

Maskeler tools/generate_port.py ile uretilir. Konular mutlak (tum robotlarin
costmap'leri ayni maskeyi dinler):
  /costmap_filter_info_keepout + /keepout_filter_mask   (KeepoutFilter)
  /costmap_filter_info_speed   + /speed_filter_mask     (SpeedFilter, yuzde)
Hiz filtresi her robotta /robotX/speed_limit_zone'a yayinlar; robot_agent bunu
yuk ve RTK sinirlariyla birlestirip (en kucugu) Nav2'ye iletir.
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    maps = os.path.join(get_package_share_directory("yektemak_navigation"), "maps")
    keepout, speed = LaunchConfiguration("keepout_mask"), LaunchConfiguration("speed_mask")
    common = {"use_sim_time": True}
    nodes = [
        Node(package="nav2_map_server", executable="map_server", name="keepout_mask_server",
             output="log", parameters=[common, {"yaml_filename": keepout,
                                                "topic_name": "/keepout_filter_mask"}]),
        Node(package="nav2_map_server", executable="costmap_filter_info_server",
             name="keepout_filter_info_server", output="log",
             parameters=[common, {"type": 0, "filter_info_topic": "/costmap_filter_info_keepout",
                                  "mask_topic": "/keepout_filter_mask", "base": 0.0, "multiplier": 1.0}]),
        Node(package="nav2_map_server", executable="map_server", name="speed_mask_server",
             output="log", parameters=[common, {"yaml_filename": speed,
                                                "topic_name": "/speed_filter_mask"}]),
        Node(package="nav2_map_server", executable="costmap_filter_info_server",
             name="speed_filter_info_server", output="log",
             # type 1 = yuzde: limit = 100 - maske degeri
             parameters=[common, {"type": 1, "filter_info_topic": "/costmap_filter_info_speed",
                                  "mask_topic": "/speed_filter_mask", "base": 100.0, "multiplier": -1.0}]),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager",
             name="lifecycle_manager_filters", output="log",
             parameters=[common, {"autostart": True, "bond_timeout": 30.0,
                                  "node_names": ["keepout_mask_server", "keepout_filter_info_server",
                                                 "speed_mask_server", "speed_filter_info_server"]}]),
    ]
    return LaunchDescription([
        DeclareLaunchArgument("keepout_mask", default_value=os.path.join(maps, "port_keepout.yaml")),
        DeclareLaunchArgument("speed_mask", default_value=os.path.join(maps, "port_large_speed.yaml")),
        *nodes,
    ])
