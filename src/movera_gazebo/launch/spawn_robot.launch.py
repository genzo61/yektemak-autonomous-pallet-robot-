"""Tek bir robotu namespace ile Gazebo Harmonic'e ekler (Gazebo zaten calisiyor olmali).

  ros2 launch movera_gazebo spawn_robot.launch.py ns:=robot1 x:=0.5 y:=1.5 color:=Blue

Frame'ler ns/ oneki alir (robot1/odom, robot1/base_footprint ...) ve hepsi ortak
/tf agacinda yayinlanir; boylece tek RViz / tek panel iki robotu birden gorur.
"""

import os
import sys

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction, RegisterEventHandler
from launch.event_handlers import OnProcessExit
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare
from launch_ros.parameter_descriptions import ParameterValue
from launch.substitutions import Command, PathJoinSubstitution

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gz_common import gz_sensor_bridge, gz_spawn_node  # noqa: E402


def setup(context):
    ns = LaunchConfiguration("ns").perform(context)
    color = LaunchConfiguration("color").perform(context)
    layout = LaunchConfiguration("lidar_layout").perform(context)
    x, y, yaw = (LaunchConfiguration(k).perform(context) for k in ("x", "y", "yaw"))
    profile = LaunchConfiguration("profile").perform(context)
    drive_topic = LaunchConfiguration("drive_topic").perform(context)
    camera = LaunchConfiguration("camera").perform(context)
    odom_source = LaunchConfiguration("odom_source").perform(context)

    description = ParameterValue(
        Command(["xacro ",
                 PathJoinSubstitution([FindPackageShare("movera_description"), "urdf",
                                       "movera_robot.urdf.xacro"]),
                 f" use_sim:=true ns:={ns} body_color:={color} lidar_layout:={layout}"
                 f" profile:={profile} drive_topic:={drive_topic} camera:={camera}"
                 f" odom_source:={odom_source}"]),
        value_type=str)

    rsp = Node(
        package="robot_state_publisher", executable="robot_state_publisher",
        namespace=ns, output="screen",
        parameters=[{"robot_description": description, "use_sim_time": True,
                     "frame_prefix": f"{ns}/"}],
    )
    spawn = gz_spawn_node(f"/{ns}/robot_description", ns, x, y, yaw)
    bridge = gz_sensor_bridge(ns, layout, camera.lower() in ("true", "1"))

    # controller_manager/spawner yerine: yogun CPU altinda "zaten yuklu" hatasiyla
    # olmeden controller'lari aktif edene kadar ugrasan kendi baslaticimiz
    starter = Node(package="movera_tasks", executable="controller_starter", output="screen",
                   name=f"{ns}_controller_starter",
                   parameters=[{"controller_manager": f"/{ns}/controller_manager",
                                "controllers": ["joint_state_broadcaster"]}])
    controllers = RegisterEventHandler(OnProcessExit(target_action=spawn, on_exit=[starter]))
    actions = [rsp, spawn, bridge, controllers]
    if odom_source == "drift":
        # Eklenti gercek konumu ground_truth/odom'a yazar; odom + odom TF buradan (kayan)
        actions.append(Node(package="movera_localization", executable="wheel_odom_sim",
                            name="wheel_odom_sim", namespace=ns, output="screen",
                            parameters=[{"use_sim_time": True, "odom_frame": f"{ns}/odom",
                                         "base_frame": f"{ns}/base_footprint",
                                         "seed": sum(ord(c) for c in ns)}]))
    return actions


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("ns", default_value="robot1"),
        DeclareLaunchArgument("color", default_value="Blue"),
        DeclareLaunchArgument("lidar_layout", default_value="front_rear", description="front_rear | corners"),
        DeclareLaunchArgument("profile", default_value="small", description="small | port_large"),
        DeclareLaunchArgument("drive_topic", default_value="cmd_vel",
                              description="surus eklentisinin dinledigi konu (ardupilot: sitl_cmd_vel)"),
        DeclareLaunchArgument("camera", default_value="false", description="palet kamerasi (Faz 5)"),
        DeclareLaunchArgument("odom_source", default_value="truth",
                              description="truth | drift (kayan odometri, localization:=hybrid)"),
        DeclareLaunchArgument("x", default_value="0.0"),
        DeclareLaunchArgument("y", default_value="0.0"),
        DeclareLaunchArgument("yaw", default_value="0.0"),
        OpaqueFunction(function=setup),
    ])
