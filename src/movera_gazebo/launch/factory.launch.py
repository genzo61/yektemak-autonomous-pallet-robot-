"""Fabrika dunyasi (bos, robotsuz). Robotlar spawn_robot.launch.py ile eklenir.

  ros2 launch movera_gazebo factory.launch.py gui:=true
"""

import os
import sys

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gazebo_guard import check_no_running_gazebo  # noqa: E402
from gz_common import gz_world_actions  # noqa: E402


def setup(context):
    gui = LaunchConfiguration("gui").perform(context).lower() in ("true", "1")
    clock_hz = float(LaunchConfiguration("clock_hz").perform(context) or 0)
    return gz_world_actions(LaunchConfiguration("world").perform(context), gui, clock_hz)


def generate_launch_description():
    sim = get_package_share_directory("movera_gazebo")
    return LaunchDescription([
        OpaqueFunction(function=check_no_running_gazebo),
        DeclareLaunchArgument("gui", default_value="true"),
        DeclareLaunchArgument("world", default_value=os.path.join(sim, "worlds", "factory.world")),
        DeclareLaunchArgument("clock_hz", default_value="0",
                              description="ROS /clock hizi (Hz); 0: gz her fizik adiminda yayinlar"),
        OpaqueFunction(function=setup),
    ])
