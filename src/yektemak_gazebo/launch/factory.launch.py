"""Fabrika dunyasi (bos, robotsuz). Robotlar spawn_robot.launch.py ile eklenir.

  ros2 launch yektemak_gazebo factory.launch.py gui:=true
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
    return gz_world_actions(LaunchConfiguration("world").perform(context), gui)


def generate_launch_description():
    sim = get_package_share_directory("yektemak_gazebo")
    return LaunchDescription([
        OpaqueFunction(function=check_no_running_gazebo),
        DeclareLaunchArgument("gui", default_value="true"),
        DeclareLaunchArgument("world", default_value=os.path.join(sim, "worlds", "factory.world")),
        OpaqueFunction(function=setup),
    ])
