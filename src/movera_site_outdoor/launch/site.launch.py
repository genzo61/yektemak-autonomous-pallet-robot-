"""ACIK ALAN DEMOSU: MOVERA Cart (mecanum, 2 capraz LiDAR) + 50 x 34 m citli konteyner sahasi.

Cati yok: konum RTK-GNSS + teker + IMU (harita cercevesindeki EKF, ekf_global), AMCL calismaz.
LiDAR burada konum icin degil, engel icin (Nav2 yerel / genel maliyet haritasi). Konteyner
yiginlarinin dibinde ve sundurma altinda RTK FLOAT'a duser; hata localization_<mod>.csv'de.

  ros2 launch movera_site_outdoor site.launch.py                        # gnss (varsayilan)
  ros2 launch movera_site_outdoor site.launch.py localization:=hybrid   # karsilastirma: RTK + LiDAR

  gui:=false   (varsayilan) basliksiz Gazebo
  mission:=false   gorev noktalarini gezme (RViz / teleop ile elle)
  out_dir      sonuc: nav_result_<mod>.yaml, trajectory_<mod>.csv, localization_<mod>.csv

Harita dunya geometrisinden uretilir ve GNSS datumuna baglidir ('map' = dunya cercevesi):
src/movera_site_outdoor/tools/generate_outdoor_site.py.
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction,
                            SetEnvironmentVariable, TimerAction)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

import yaml

NAME = "outdoor_site"


def include(pkg, name, args):
    return IncludeLaunchDescription(
        PythonLaunchDescriptionSource(PathJoinSubstitution([FindPackageShare(pkg), "launch", name])),
        launch_arguments=args.items())


def setup(context):
    arg = lambda n: LaunchConfiguration(n).perform(context)  # noqa: E731
    localization = arg("localization")
    site = get_package_share_directory("movera_site_outdoor")
    world = os.path.join(site, "worlds", f"{NAME}.world")
    route_file = os.path.join(site, "config", f"{NAME}_route.yaml")
    stations = os.path.join(site, "config", f"{NAME}_stations.yaml")
    map_yaml = os.path.expanduser(arg("map")) or os.path.join(site, "maps", f"{NAME}.yaml")
    with open(route_file) as f:
        route = yaml.safe_load(f)
    hx, hy, hyaw = route["home"]
    out_dir = os.path.expanduser(arg("out_dir"))
    os.makedirs(out_dir, exist_ok=True)
    sim = {"use_sim_time": True}
    pose = {"x": str(hx), "y": str(hy), "yaw": str(hyaw)}

    nav_args = {"map": map_yaml, "localization": localization, **pose,
                "stations_file": stations,
                "monitor_csv": os.path.join(out_dir, f"localization_{localization}.csv")}
    actions = [
        include("movera_gazebo", "factory.launch.py", {"gui": arg("gui"), "world": world, "clock_hz": arg("clock_hz")}),
        TimerAction(period=5.0, actions=[include("movera_gazebo", "spawn_cart.launch.py", pose)]),
        TimerAction(period=12.0, actions=[Node(
            package="movera_mapping", executable="trajectory_logger", name="trajectory_logger",
            output="screen",
            parameters=[{**sim, "csv": os.path.join(out_dir, f"trajectory_{localization}.csv")}])]),
        TimerAction(period=12.0, actions=[include("movera_navigation", "cart_navigation.launch.py", nav_args)]),
    ]
    if arg("mission").lower() == "true":
        # amcl ilk pozu bekler; hybrid/gnss'te map -> odom'u ekf_global yayinlar
        localizer = "amcl" if localization == "amcl" else "robot_localization"
        actions.append(TimerAction(period=30.0, actions=[Node(
            package="movera_mapping", executable="nav_mission", name="nav_mission", output="screen",
            parameters=[{**sim, "route_file": route_file, "localizer": localizer,
                         "result_file": os.path.join(out_dir, f"nav_result_{localization}.yaml")}])]))
    if arg("rviz").lower() == "true":
        actions.append(include("movera_navigation", "cart_rviz.launch.py", {"use_sim_time": "true"}))
    return actions


def rmw_env(context):
    """CycloneDDS, tek makine (loopback + unicast), genis participant araligi."""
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
        DeclareLaunchArgument("localization", default_value="gnss", description="gnss | hybrid | amcl"),
        DeclareLaunchArgument("gui", default_value="false"),
        DeclareLaunchArgument("clock_hz", default_value="100",
                              description="ROS /clock hizi (Hz); 0: gz her fizik adiminda (500 Hz)"),
        DeclareLaunchArgument("rviz", default_value="false", description="izleme gorunumu (movera_cart.rviz)"),
        DeclareLaunchArgument("map", default_value="", description="bos = sahanin uretilmis haritasi"),
        DeclareLaunchArgument("mission", default_value="true", description="gorev noktalarini gez"),
        DeclareLaunchArgument("out_dir", default_value="~/.ros/movera_outdoor_site"),
        DeclareLaunchArgument("rmw", default_value="cyclonedds", description="cyclonedds | fastrtps"),
        SetEnvironmentVariable("OPENBLAS_NUM_THREADS", "1"),
        SetEnvironmentVariable("OMP_NUM_THREADS", "1"),
        OpaqueFunction(function=rmw_env),
        OpaqueFunction(function=setup),
    ])
