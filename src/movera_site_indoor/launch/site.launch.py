"""KAPALI ALAN SLAM DEMOSU: MOVERA Cart (mecanum, 2 capraz LiDAR) + 36 x 22 m depo.

Gercek sahadaki akisin aynisi:
  1) mode:=mapping     robot rotayi surer (elle surus yerine), slam_toolbox haritayi cikarir,
                       bitince poz grafi + harita diske yazilir.
  2) map_report        harita temizlenir, gercek haritaya gore kalite olculur.
  3) mode:=navigation  kayitli harita uzerinde AMCL + Nav2 (MPPI, holonomik) gorevleri.

  ros2 launch movera_site_indoor site.launch.py mode:=mapping out_dir:=/tmp/slam1
  ros2 run movera_mapping map_report --slam /tmp/slam1/slam_map.yaml ... --clean /tmp/slam1/slam_map_clean.yaml
  ros2 launch movera_site_indoor site.launch.py mode:=navigation map:=/tmp/slam1/slam_map_nav.yaml

  gui:=false  (varsayilan) basliksiz Gazebo
  survey:=false  rotayi surme (RViz / teleop ile elle surmek icin)
  record:=true   mapping: sensor + TF + gercek konum bag'i (out_dir/bag), SLAM ayarlarini ayni
                 veriyle tekrar tekrar denemek icin (ros2 bag play --clock)
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, ExecuteProcess, IncludeLaunchDescription,
                            OpaqueFunction, SetEnvironmentVariable, TimerAction)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

import yaml


def include(pkg, name, args):
    return IncludeLaunchDescription(
        PythonLaunchDescriptionSource(PathJoinSubstitution([FindPackageShare(pkg), "launch", name])),
        launch_arguments=args.items())


# SLAM'i bag'den tekrar kosmak ve ayni metrikleri almak icin gereken her sey
BAG_TOPICS = ["/clock", "/scan", "/tf", "/tf_static", "/imu/data", "/wheel/odom",
              "/odometry/filtered", "/ground_truth/odom"]


def setup(context):
    arg = lambda n: LaunchConfiguration(n).perform(context)  # noqa: E731
    mode = arg("mode")
    mapping = get_package_share_directory("movera_mapping")
    site = get_package_share_directory("movera_site_indoor")
    world = os.path.join(site, "worlds", "indoor_warehouse.world")
    route_file = os.path.join(site, "config", "indoor_warehouse_route.yaml")
    with open(route_file) as f:
        route = yaml.safe_load(f)
    hx, hy, hyaw = route["home"]
    out_dir = os.path.expanduser(arg("out_dir"))
    os.makedirs(out_dir, exist_ok=True)
    sim = {"use_sim_time": True}

    actions = [
        include("movera_gazebo", "factory.launch.py", {"gui": arg("gui"), "world": world}),
        TimerAction(period=5.0, actions=[include(
            "movera_gazebo", "spawn_cart.launch.py", {"x": str(hx), "y": str(hy), "yaw": str(hyaw)})]),
        TimerAction(period=12.0, actions=[Node(
            package="movera_mapping", executable="trajectory_logger", name="trajectory_logger",
            output="screen", parameters=[{**sim, "csv": os.path.join(out_dir, f"trajectory_{mode}.csv")}])]),
    ]
    if mode == "mapping":
        # slam_toolbox 2.8+ lifecycle dugumu: resmi launch configure + activate eder
        actions.append(TimerAction(period=12.0, actions=[include(
            "slam_toolbox", "online_async_launch.py",
            {"slam_params_file": os.path.join(mapping, "config", "slam_toolbox_cart.yaml"),
             "use_sim_time": "true", "autostart": "true"})]))
        if arg("record").lower() == "true":
            bag = os.path.join(out_dir, "bag")
            actions.append(TimerAction(period=11.0, actions=[ExecuteProcess(
                cmd=["ros2", "bag", "record", "-o", bag, "--use-sim-time", *BAG_TOPICS], output="log")]))
        if arg("survey").lower() == "true":
            actions.append(TimerAction(period=15.0, actions=[Node(
                package="movera_mapping", executable="survey_driver", name="survey_driver", output="screen",
                parameters=[{**sim, "route_file": route_file, "output_dir": out_dir,
                             "map_name": "slam_map", "speed": float(arg("speed"))}])]))
    elif mode == "navigation":
        actions.append(TimerAction(period=12.0, actions=[include(
            "movera_navigation", "cart_navigation.launch.py", {"map": os.path.expanduser(arg("map"))})]))
        if arg("mission").lower() == "true":
            actions.append(TimerAction(period=30.0, actions=[Node(
                package="movera_mapping", executable="nav_mission", name="nav_mission", output="screen",
                parameters=[{**sim, "route_file": route_file,
                             "result_file": os.path.join(out_dir, "nav_result.yaml")}])]))
    else:
        raise RuntimeError(f"mode: mapping | navigation, gelen: {mode}")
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
        DeclareLaunchArgument("mode", default_value="mapping", description="mapping | navigation"),
        DeclareLaunchArgument("gui", default_value="false"),
        DeclareLaunchArgument("rviz", default_value="false", description="izleme gorunumu (movera_cart.rviz)"),
        DeclareLaunchArgument("survey", default_value="true", description="mapping: rotayi otomatik sur"),
        DeclareLaunchArgument("record", default_value="false", description="mapping: bag kaydet (out_dir/bag)"),
        DeclareLaunchArgument("speed", default_value="0.6", description="mapping: rota hizi (m/s)"),
        DeclareLaunchArgument("out_dir", default_value="~/.ros/movera_indoor_slam"),
        DeclareLaunchArgument("map", default_value="~/.ros/movera_indoor_slam/slam_map_clean.yaml",
                              description="navigation: kayitli (temizlenmis) SLAM haritasi"),
        DeclareLaunchArgument("mission", default_value="true", description="navigation: gorev noktalarini gez"),
        DeclareLaunchArgument("rmw", default_value="cyclonedds", description="cyclonedds | fastrtps"),
        SetEnvironmentVariable("OPENBLAS_NUM_THREADS", "1"),
        SetEnvironmentVariable("OMP_NUM_THREADS", "1"),
        OpaqueFunction(function=rmw_env),
        OpaqueFunction(function=setup),
    ])
