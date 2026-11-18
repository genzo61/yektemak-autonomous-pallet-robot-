"""Filo yonetimi: filo yoneticisi + her robot icin ajan + rosbridge + operator paneli.

Simulasyon (fleet_sim.launch.py) calisiyor olmali. Hepsi bir arada icin:
  ros2 launch yektemak_bringup fleet_demo.launch.py
"""

import os

import yaml
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from yektemak_tasks.robot_profile import agent_params, load_profile, port_world_name


def setup(context):
    share = get_package_share_directory("yektemak_fleet")
    scenario = LaunchConfiguration("scenario").perform(context)
    prefix = "port_" if scenario == "port" else ""
    profile_name = LaunchConfiguration("profile").perform(context)
    # Liman istasyon duzeni profile gore uretilir (generate_port.py)
    sname = f"{port_world_name(profile_name)}_stations.yaml" if scenario == "port" else "stations.yaml"
    stations_file = os.path.join(share, "config", sname)
    stations = yaml.safe_load(open(stations_file))["stations"]
    fleet_cfg = os.path.join(share, "config", f"{prefix}fleet.yaml")
    params = yaml.safe_load(open(fleet_cfg))["fleet_manager"]["ros__parameters"]
    auto = LaunchConfiguration("auto").perform(context).lower() == "true"
    n = int(LaunchConfiguration("robots").perform(context) or 0)
    profile = load_profile(profile_name)
    layout = "corners" if scenario == "port" else "front_rear"
    # Profil -> ajan parametreleri; senaryo yaml'i sonra gelir ve ezebilir
    robot_params = agent_params(profile, layout)
    dims = {"robot_length": profile["body"]["length"], "robot_width": profile["body"]["width"],
            "load_length": profile["load"]["length"], "load_width": profile["load"]["width"],
            "profile": profile["name"]}
    if n > 0:
        params["robots"], params["homes"] = params["robots"][:n], params["homes"][:n]

    nodes = [Node(package="yektemak_fleet", executable="fleet_manager", name="fleet_manager",
                  output="screen",
                  parameters=[fleet_cfg, dims, {"stations_file": stations_file, "auto_start": auto,
                                          "robots": params["robots"], "homes": params["homes"]}])]
    for robot, home in zip(params["robots"], params["homes"]):
        h = stations[home]
        nodes.append(Node(
            package="yektemak_tasks", executable="robot_agent", name="robot_agent",
            namespace=robot, output="screen",
            parameters=[robot_params, os.path.join(share, "config", f"{prefix}agent.yaml"),
                        {"robot_name": robot, "home": [h["x"], h["y"], h["yaw"]]}]))
    nodes.append(Node(package="rosbridge_server", executable="rosbridge_websocket",
                      name="rosbridge_websocket", output="screen",
                      parameters=[{"port": 9090, "use_sim_time": True}]))
    nodes.append(Node(package="yektemak_fleet", executable="dashboard_server",
                      name="dashboard_server", output="screen", parameters=[{"port": 8080}]))
    return nodes


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("scenario", default_value="factory", description="factory | port"),
        DeclareLaunchArgument("profile", default_value="small", description="small | port_large"),
        DeclareLaunchArgument("robots", default_value="0", description="0 = config dosyasindaki tum robotlar"),
        DeclareLaunchArgument("auto", default_value="false",
                              description="Otomatik uretim modu acilista acik mi"),
        OpaqueFunction(function=setup),
    ])
