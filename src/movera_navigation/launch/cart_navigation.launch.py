"""MOVERA Cart icin Nav2: kayitli SLAM haritasi + AMCL (Omni) + MPPI (Omni).

  ros2 launch movera_navigation cart_navigation.launch.py map:=/yol/slam_map_clean.yaml

Robot ve sensor zinciri (EKF odom TF, birlesik /scan) movera_gazebo/spawn_cart.launch.py
ile ayri baslatilir. Parametreler: nav2_bringup varsayilanlari + config/cart_nav2_overrides.yaml.
Hiz zinciri: controller/behavior -> cmd_vel_nav -> velocity_smoother -> cmd_vel.
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def setup(context):
    map_yaml = os.path.expanduser(LaunchConfiguration("map").perform(context))
    base = os.path.join(get_package_share_directory("nav2_bringup"), "params", "nav2_params.yaml")
    over = os.path.join(get_package_share_directory("movera_navigation"), "config", "cart_nav2_overrides.yaml")
    params = [base, over, {"use_sim_time": True}]
    to_nav = [("cmd_vel", "cmd_vel_nav")]
    loc_nodes = ["map_server", "amcl"]
    nav_nodes = ["controller_server", "planner_server", "behavior_server", "bt_navigator", "velocity_smoother"]

    def node(pkg, exe, name, remap=(), extra=None):
        return Node(package=pkg, executable=exe, name=name, output="screen",
                    parameters=params + ([extra] if extra else []), remappings=list(remap))

    return [
        node("nav2_map_server", "map_server", "map_server", extra={"yaml_filename": map_yaml}),
        node("nav2_amcl", "amcl", "amcl"),
        node("nav2_controller", "controller_server", "controller_server", to_nav),
        node("nav2_planner", "planner_server", "planner_server"),
        node("nav2_behaviors", "behavior_server", "behavior_server", to_nav),
        node("nav2_bt_navigator", "bt_navigator", "bt_navigator"),
        node("nav2_velocity_smoother", "velocity_smoother", "velocity_smoother",
             [("cmd_vel", "cmd_vel_nav"), ("cmd_vel_smoothed", "cmd_vel")]),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="lifecycle_manager_localization",
             output="screen", parameters=[{"use_sim_time": True, "autostart": True, "node_names": loc_nodes}]),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="lifecycle_manager_navigation",
             output="screen", parameters=[{"use_sim_time": True, "autostart": True, "node_names": nav_nodes}]),
    ]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("map", description="kayitli harita yaml"),
        OpaqueFunction(function=setup),
    ])
