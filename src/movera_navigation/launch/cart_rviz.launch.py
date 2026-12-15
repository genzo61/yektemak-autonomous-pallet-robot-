"""MOVERA Cart izleme gorunumu: RViz (rviz/movera_cart.rviz) + robotun ustunde durum yazisi.

Sahalarin site.launch.py'si rviz:=true ile bunu acar. Tek basina, calisan bir simulasyona ya da
gercek robota baglanmak icin de kullanilir:
  ros2 launch movera_navigation cart_rviz.launch.py use_sim_time:=false
Gorunum tools/generate_cart_rviz.py ile uretilir.
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    rviz_cfg = os.path.join(get_package_share_directory("movera_navigation"), "rviz", "movera_cart.rviz")
    sim = {"use_sim_time": ParameterValue(LaunchConfiguration("use_sim_time"), value_type=bool)}
    return LaunchDescription([
        DeclareLaunchArgument("use_sim_time", default_value="true"),
        Node(package="movera_tasks", executable="status_marker", name="status_marker", output="log",
             parameters=[sim]),
        Node(package="rviz2", executable="rviz2", name="rviz2", output="log",
             arguments=["-d", rviz_cfg], parameters=[sim]),
    ])
