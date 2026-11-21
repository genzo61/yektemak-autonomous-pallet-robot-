import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from yektemak_tasks.robot_profile import load_profile, payload_kg


ROBOTS = [f"robot{i}" for i in range(1, 11)]
HOMES = ["CH_1", "CH_2", "CH_3", "CH_1", "CH_2", "CH_3", "CH_1", "CH_2", "CH_3", "CH_1"]
HOME_XY = [0.0, 10.0, 0.0, 13.0, 0.0, 16.0]
PROFILE = load_profile("port_large")


def generate_launch_description():
    fleet = get_package_share_directory("yektemak_fleet")
    stations = os.path.join(fleet, "config", "port_large_stations.yaml")
    cfg = os.path.join(fleet, "config", "port_fleet.yaml")
    lc = LaunchConfiguration
    return LaunchDescription([
        DeclareLaunchArgument("db_path", default_value="~/.local/share/yektemak/fleet_light.db"),
        DeclareLaunchArgument("fresh_db", default_value="false"),
        DeclareLaunchArgument("mode", default_value="manual", description="manual | auto | erp"),
        DeclareLaunchArgument("api_port", default_value="8091"),
        DeclareLaunchArgument("resume_dispatch_on_restore", default_value="false"),
        DeclareLaunchArgument("events_file", default_value="",
                              description="Webhook/MQTT ayarlari (bos: ~/.config/yektemak/webhooks.yaml)"),
        Node(package="yektemak_fleet", executable="fleet_manager", name="fleet_manager",
             output="screen", parameters=[cfg, {"use_sim_time": False, "stations_file": stations,
                                                 "robots": ROBOTS, "homes": HOMES,
                                                 "expected_world_model": "",
                                                 "db_path": lc("db_path"), "fresh_db": lc("fresh_db"),
                                                 "mode": lc("mode"), "api_port": lc("api_port"),
                                                 "resume_dispatch_on_restore": lc("resume_dispatch_on_restore"),
                                                 "events_file": lc("events_file"),
                                                 # port_large istasyon duzeni -> ayni profilin kapasitesi ve olculeri
                                                 "payload_kg": payload_kg(PROFILE) or 0.0, "profile": "port_large",
                                                 "robot_length": PROFILE["body"]["length"],
                                                 "robot_width": PROFILE["body"]["width"],
                                                 "load_length": PROFILE["load"]["length"],
                                                 "load_width": PROFILE["load"]["width"],
                                                 "erp_locations_file": os.path.join(
                                                     fleet, "config", "port_erp_locations.yaml")}]),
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
