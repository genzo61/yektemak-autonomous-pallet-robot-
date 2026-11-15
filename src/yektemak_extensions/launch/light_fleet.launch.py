import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node


ROBOTS = [f"robot{i}" for i in range(1, 11)]
HOMES = ["CH_1", "CH_2", "CH_3", "CH_1", "CH_2", "CH_3", "CH_1", "CH_2", "CH_3", "CH_1"]
HOME_XY = [0.0, 10.0, 0.0, 13.0, 0.0, 16.0]


def generate_launch_description():
    fleet = get_package_share_directory("yektemak_fleet")
    stations = os.path.join(fleet, "config", "port_large_stations.yaml")
    cfg = os.path.join(fleet, "config", "port_fleet.yaml")
    return LaunchDescription([
        Node(package="yektemak_fleet", executable="fleet_manager", name="fleet_manager",
             output="screen", parameters=[cfg, {"use_sim_time": False, "stations_file": stations,
                                                 "robots": ROBOTS, "homes": HOMES,
                                                 "expected_world_model": ""}]),
        Node(package="yektemak_extensions", executable="light_fleet", name="light_fleet",
             output="screen", parameters=[{"robots": ROBOTS, "homes": HOME_XY}]),
        Node(package="yektemak_extensions", executable="fleet_metrics", name="fleet_metrics",
             output="screen"),
        Node(package="yektemak_extensions", executable="pallet_perception", name="pallet_perception",
             output="screen"),
        Node(package="yektemak_extensions", executable="fleet_api", name="fleet_api",
             output="screen", parameters=[{"port": 8090}]),
        Node(package="rosbridge_server", executable="rosbridge_websocket", name="rosbridge_websocket",
             output="screen", parameters=[{"port": 9090}]),
        Node(package="yektemak_fleet", executable="dashboard_server", name="dashboard_server",
             output="screen", parameters=[{"port": 8080}]),
    ])
