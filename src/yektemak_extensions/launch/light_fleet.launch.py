import os

import yaml

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from yektemak_fleet.launch_helpers import fleet_actions
from yektemak_tasks.robot_profile import load_profile, payload_kg


ROBOTS = [f"robot{i}" for i in range(1, 11)]
HOMES = ["CH_1", "CH_2", "CH_3", "CH_1", "CH_2", "CH_3", "CH_1", "CH_2", "CH_3", "CH_1"]
HOME_XY = [0.0, 10.0, 0.0, 13.0, 0.0, 16.0]
PROFILE = load_profile("port_large")


def fleet(context):
    share = get_package_share_directory("yektemak_fleet")
    lc = lambda n: LaunchConfiguration(n).perform(context)  # noqa: E731
    cfg = yaml.safe_load(open(os.path.join(share, "config", "port_fleet.yaml")))["fleet_manager"]["ros__parameters"]
    settings = {k: v for k, v in cfg.items() if k != "use_sim_time"}
    settings.update({
        "stations_file": os.path.join(share, "config", "port_large_stations.yaml"), "homes": HOMES,
        "db_path": os.path.expanduser(lc("db_path")), "fresh_db": lc("fresh_db").lower() == "true",
        "mode": lc("mode"), "api_port": int(lc("api_port")),
        "resume_dispatch_on_restore": lc("resume_dispatch_on_restore").lower() == "true",
        "events_file": lc("events_file"),
        # port_large istasyon duzeni -> ayni profilin kapasitesi ve olculeri
        "payload_kg": payload_kg(PROFILE) or 0.0, "profile": "port_large",
        "dims": {"robot_length": PROFILE["body"]["length"], "robot_width": PROFILE["body"]["width"],
                 "load_length": PROFILE["load"]["length"], "load_width": PROFILE["load"]["width"]},
        "erp_locations_file": os.path.join(share, "config", "port_erp_locations.yaml"),
    })
    return fleet_actions(settings, ROBOTS, expected_world_model="", use_sim_time=False)


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("db_path", default_value="~/.local/share/yektemak/fleet_light.db"),
        DeclareLaunchArgument("fresh_db", default_value="false"),
        DeclareLaunchArgument("mode", default_value="manual", description="manual | auto | erp"),
        DeclareLaunchArgument("api_port", default_value="8091"),
        DeclareLaunchArgument("resume_dispatch_on_restore", default_value="false"),
        DeclareLaunchArgument("events_file", default_value="",
                              description="Webhook/MQTT ayarlari (bos: ~/.config/yektemak/webhooks.yaml)"),
        OpaqueFunction(function=fleet),
        Node(package="yektemak_extensions", executable="light_fleet", name="light_fleet",
             output="screen", parameters=[{"robots": ROBOTS, "homes": HOME_XY}]),
        Node(package="yektemak_extensions", executable="fleet_metrics", name="fleet_metrics",
             output="screen"),
        Node(package="yektemak_extensions", executable="pallet_perception", name="pallet_perception",
             output="screen"),
        Node(package="yektemak_extensions", executable="fleet_api", name="fleet_api",
             output="screen", parameters=[{"port": 8090}]),
    ])
