"""Gazebo Harmonic depo dünyası + Yektemak robotu + lift controller'ları.

Örnek:
  ros2 launch yektemak_gazebo sim.launch.py
  ros2 launch yektemak_gazebo sim.launch.py gui:=false   # başsız (headless)
"""

import os
import sys

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction, RegisterEventHandler
from launch.event_handlers import OnProcessExit
from launch.substitutions import Command, LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gazebo_guard import check_no_running_gazebo  # noqa: E402
from gz_common import gz_sensor_bridge, gz_spawn_node, gz_world_actions, world_name  # noqa: E402,E501


def setup(context):
    gui = LaunchConfiguration("gui").perform(context).lower() in ("true", "1")
    world = LaunchConfiguration("world").perform(context)
    x, y, yaw = (LaunchConfiguration(k).perform(context) for k in ("x", "y", "yaw"))

    robot_description = ParameterValue(
        Command(["xacro ",
                 PathJoinSubstitution([FindPackageShare("yektemak_description"), "urdf",
                                       "yektemak_robot.urdf.xacro"]),
                 " use_sim:=true"]),
        value_type=str,
    )
    robot_state_publisher = Node(
        package="robot_state_publisher", executable="robot_state_publisher", output="screen",
        parameters=[{"robot_description": robot_description, "use_sim_time": True}],
    )
    spawn_robot = gz_spawn_node("robot_description", "yektemak_robot", x, y, yaw,
                                world=world_name(world))

    # controller_manager/spawner yerine yektemak_tasks/controller_starter (bkz. o dosya)
    start_controllers = RegisterEventHandler(OnProcessExit(
        target_action=spawn_robot,
        on_exit=[Node(package="yektemak_tasks", executable="controller_starter", output="screen",
                      parameters=[{"controller_manager": "/controller_manager",
                                   "controllers": ["joint_state_broadcaster"]}])],
    ))
    return (gz_world_actions(world, gui)
            + [robot_state_publisher, spawn_robot, gz_sensor_bridge(""), start_controllers])


def generate_launch_description():
    sim_share = get_package_share_directory("yektemak_gazebo")
    return LaunchDescription([
        DeclareLaunchArgument("gui", default_value="true", description="Gazebo arayüzü açılsın mı"),
        DeclareLaunchArgument("world", default_value=os.path.join(sim_share, "worlds", "warehouse.world"),
                              description="Gazebo dünya dosyası"),
        DeclareLaunchArgument("x", default_value="0.0"),
        DeclareLaunchArgument("y", default_value="0.0"),
        DeclareLaunchArgument("yaw", default_value="0.0"),
        OpaqueFunction(function=check_no_running_gazebo),
        OpaqueFunction(function=setup),
    ])
