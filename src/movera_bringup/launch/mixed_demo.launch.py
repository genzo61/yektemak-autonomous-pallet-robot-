"""KARMA SAHA DEMOSU: kapali depo + acik avlu, tek robot, hibrit konumlama.

  pkill -9 -f 'gz sim'
  ros2 launch movera_bringup mixed_demo.launch.py gui:=false

Robot depodan paleti alir (RTK yok, LiDAR + harita), kapidan cikar (gecis bolgesi:
RTK FLOAT, ikisi birden), acik avluda birakir (RTK FIX / konteyner golgesinde FLOAT)
ve depoya geri doner. Iki gorev: IN_1 -> OUT_1, IN_2 -> OUT_2.

  localization:=hybrid  (varsayilan) AMCL + RTK -> hakem -> tek EKF
  localization:=amcl    karsilastirma: sadece LiDAR + harita
  localization:=gnss    karsilastirma: sadece RTK (+ IMU + odometri)
  odom:=drift           (varsayilan) tekerlek odometrisi kayar (gercekci);
                        truth = eski davranis, odometri gercek konum
  mission:=false        sadece navigasyon (RViz / elle hedef)
  log_dir:=...          konum hatasi CSV'si buraya (varsayilan ~/.ros/movera_mixed)

Izlemek icin:
  ros2 topic echo /robot1/localization/status     # kaynak, bolge, RTK modu, sapma
  ros2 topic echo /robot1/localization/error      # gercek konuma gore hata (sim)
  ros2 topic echo /robot1/mission/status
Grafik:  python3 tools/plot_localization.py <log_dir>/localization_<zaman>.csv
"""

import os
import time

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction,
                            SetEnvironmentVariable, TimerAction)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

import yaml

NS = "robot1"


def include(pkg, name, args):
    return IncludeLaunchDescription(
        PythonLaunchDescriptionSource(PathJoinSubstitution([FindPackageShare(pkg), "launch", name])),
        launch_arguments=args.items())


def setup(context):
    arg = lambda n: LaunchConfiguration(n).perform(context)  # noqa: E731
    gui, loc, odom = arg("gui"), arg("localization"), arg("odom")
    nav = get_package_share_directory("movera_navigation")
    world = os.path.join(get_package_share_directory("movera_gazebo"), "worlds", "mixed.world")
    stations = os.path.join(get_package_share_directory("movera_fleet_bridge"), "config",
                            "mixed_stations.yaml")
    mission = os.path.join(get_package_share_directory("movera_tasks"), "config", "mixed_mission.yaml")
    hx, hy, hyaw = yaml.safe_load(open(stations))["home"]
    pose = {"x": str(hx), "y": str(hy), "yaw": str(hyaw)}
    log_dir = os.path.expanduser(arg("log_dir"))
    csv = os.path.join(log_dir, f"localization_{loc}_{time.strftime('%Y%m%d_%H%M%S')}.csv")
    actions = [
        include("movera_gazebo", "factory.launch.py", {"gui": gui, "world": world}),
        TimerAction(period=5.0, actions=[include(
            "movera_gazebo", "spawn_robot.launch.py",
            {"ns": NS, "color": "Blue", "lidar_layout": "front_rear", "profile": "small",
             "odom_source": odom, **pose})]),
        TimerAction(period=20.0, actions=[include(
            "movera_navigation", "robot_navigation.launch.py",
            {"ns": NS, **pose, "localization": loc, "lidar_layout": "front_rear", "profile": "small",
             "odom_source": odom, "monitor_csv": csv if loc == "hybrid" else "",
             "map": os.path.join(nav, "maps", "mixed.yaml"), "stations_file": stations})]),
    ]
    if loc != "hybrid" and odom == "drift":
        # Karsilastirma kosulari da ayni olcumu alsin
        actions.append(TimerAction(period=20.0, actions=[Node(
            package="movera_localization", executable="localization_monitor",
            name="localization_monitor", namespace=NS, output="screen",
            parameters=[{"use_sim_time": True, "base_frame": f"{NS}/base_footprint", "csv": csv}])]))
    if arg("mission").lower() == "true":
        remap = [("amcl_pose", "localization/pose")] if loc == "hybrid" else []
        localizer = "map_server" if loc == "gnss" else "amcl"
        actions.append(TimerAction(period=40.0, actions=[Node(
            package="movera_tasks", executable="mission_manager", name="mission_manager",
            namespace=NS, output="screen", parameters=[mission, {"localizer": localizer}],
            remappings=remap)]))
    if arg("rviz").lower() == "true":
        actions.append(Node(package="rviz2", executable="rviz2", output="screen",
                            arguments=["-d", os.path.join(nav, "rviz", "movera_fleet.rviz")],
                            parameters=[{"use_sim_time": True}]))
    return actions


def rmw_env(context):
    """port_demo ile ayni DDS ayari: CycloneDDS, tek makine (loopback + unicast), genis
    participant araligi (Nav2 + hakem + RTK tek robotta bile varsayilan 0..9'u asiyor)."""
    rmw = LaunchConfiguration("rmw").perform(context)
    actions = [SetEnvironmentVariable("RMW_IMPLEMENTATION", f"rmw_{rmw}_cpp")]
    if rmw == "cyclonedds":
        actions.append(SetEnvironmentVariable(
            "CYCLONEDDS_URI",
            "<CycloneDDS><Domain>"
            "<General><Interfaces><NetworkInterface address=\"127.0.0.1\"/></Interfaces>"
            "<AllowMulticast>false</AllowMulticast></General>"
            "<Discovery><ParticipantIndex>auto</ParticipantIndex>"
            "<MaxAutoParticipantIndex>120</MaxAutoParticipantIndex>"
            "<Peers><Peer address=\"localhost\"/></Peers></Discovery>"
            "</Domain></CycloneDDS>"))
    return actions


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("gui", default_value="false"),
        DeclareLaunchArgument("rviz", default_value="false"),
        DeclareLaunchArgument("localization", default_value="hybrid", description="hybrid | amcl | gnss"),
        DeclareLaunchArgument("odom", default_value="drift", description="drift | truth"),
        DeclareLaunchArgument("mission", default_value="true"),
        DeclareLaunchArgument("log_dir", default_value="~/.ros/movera_mixed"),
        DeclareLaunchArgument("rmw", default_value="cyclonedds", description="cyclonedds | fastrtps"),
        SetEnvironmentVariable("OPENBLAS_NUM_THREADS", "1"),
        SetEnvironmentVariable("OMP_NUM_THREADS", "1"),
        OpaqueFunction(function=rmw_env),
        OpaqueFunction(function=setup),
    ])
