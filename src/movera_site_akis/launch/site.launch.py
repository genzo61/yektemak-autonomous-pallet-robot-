"""AKIS SAHASI: MOVERA Cart (mecanum, 2 capraz LiDAR) + 56 x 36 m kapali fabrika, 3 servis araci.

  1) mode:=mapping     slam_toolbox harita cikarir. Varsayilan survey:=false: robotu klavyeyle
                       sen surersin (ayri terminal, asagida). survey:=true: rota otomatik surulur.
  2) mode:=navigation  kayitli harita uzerinde AMCL + Nav2 (MPPI, holonomik), mission:=true ise
                       config/akis_route.yaml nav_goals noktalari sirayla gezilir.

  ros2 launch movera_site_akis site.launch.py mode:=mapping
  (2. terminal) ros2 run teleop_twist_keyboard teleop_twist_keyboard
  (3. terminal, haritayi kaydet; isim istedigin gibi)
      ros2 run nav2_map_server map_saver_cli -f ~/movera_akis/akis_slam --ros-args -p use_sim_time:=true
  ros2 launch movera_site_akis site.launch.py mode:=navigation map:=$HOME/movera_akis/akis_slam.yaml

  traffic:=true  (varsayilan) worlds/akis.sdf, servis araclari gidip gelir (robota yol verirler).
  traffic:=false worlds/sakin.sdf, ayni yerlesim hareketli araclar olmadan (temiz SLAM haritasi icin
                 onerilir: hareketli araclar haritada iz birakir).
  map:= (navigation) varsayilan maps/akis_truth.yaml, dunyanin geometrisinden uretilmis harita.
  gui:=false (varsayilan) basliksiz Gazebo, rviz:=true izleme gorunumu.

'map' cercevesi = robotun basladigi poz (home, dunyada 3.5, 4.5, 0). SLAM haritasi da, hazir harita da
bu cercevededir; rota/gorev noktalari dunya cercevesinde yazilir, nav_mission cevirir.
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

import json
import yaml

# SLAM'i bag'den tekrar kosmak icin gereken konular
BAG_TOPICS = ["/clock", "/scan", "/tf", "/tf_static", "/imu/data", "/wheel/odom",
              "/odometry/filtered", "/ground_truth/odom"]


def include(pkg, name, args):
    return IncludeLaunchDescription(
        PythonLaunchDescriptionSource(PathJoinSubstitution([FindPackageShare(pkg), "launch", name])),
        launch_arguments=args.items())


def traffic_actions(site):
    """Servis araclarinin eklem hedeflerini (gz Double) ROS'a baglar ve trafik dugumunu baslatir."""
    lanes_file = os.path.join(site, "config", "akis_traffic.json")
    with open(lanes_file, encoding="utf-8") as f:
        lanes = json.load(f)
    return [
        Node(package="ros_gz_bridge", executable="parameter_bridge", name="akis_traffic_bridge",
             output="log", arguments=[t["topic"] + "@std_msgs/msg/Float64]gz.msgs.Double" for t in lanes]),
        Node(package="movera_site_akis", executable="akis_traffic", name="akis_traffic", output="screen",
             parameters=[{"use_sim_time": True, "lanes_file": lanes_file, "robot": True}]),
    ]


def setup(context):
    arg = lambda n: LaunchConfiguration(n).perform(context)  # noqa: E731
    mode = arg("mode")
    traffic = arg("traffic").lower() == "true"
    mapping = get_package_share_directory("movera_mapping")
    site = get_package_share_directory("movera_site_akis")
    world = os.path.join(site, "worlds", "akis.sdf" if traffic else "sakin.sdf")
    route_file = os.path.join(site, "config", "akis_route.yaml")
    with open(route_file) as f:
        route = yaml.safe_load(f)
    hx, hy, hyaw = route["home"]
    out_dir = os.path.expanduser(arg("out_dir"))
    os.makedirs(out_dir, exist_ok=True)
    sim = {"use_sim_time": True}

    actions = [
        include("movera_gazebo", "factory.launch.py", {"gui": arg("gui"), "world": world, "clock_hz": arg("clock_hz")}),
        TimerAction(period=5.0, actions=[include(
            "movera_gazebo", "spawn_cart.launch.py", {"x": str(hx), "y": str(hy), "yaw": str(hyaw)})]),
        TimerAction(period=12.0, actions=[Node(
            package="movera_mapping", executable="trajectory_logger", name="trajectory_logger",
            output="screen", parameters=[{**sim, "csv": os.path.join(out_dir, f"trajectory_{mode}.csv")}])]),
    ]
    if traffic:
        actions.append(TimerAction(period=6.0, actions=traffic_actions(site)))
    if mode == "mapping":
        # slam_toolbox 2.8+ lifecycle dugumu: resmi launch configure + activate eder
        actions.append(TimerAction(period=12.0, actions=[include(
            "slam_toolbox", "online_async_launch.py",
            {"slam_params_file": os.path.join(mapping, "config", "slam_toolbox_cart.yaml"),
             "use_sim_time": "true", "autostart": "true"})]))
        if arg("record").lower() == "true":
            actions.append(TimerAction(period=11.0, actions=[ExecuteProcess(
                cmd=["ros2", "bag", "record", "-o", os.path.join(out_dir, "bag"), "--use-sim-time",
                     *BAG_TOPICS], output="log")]))
        if arg("survey").lower() == "true":
            actions.append(TimerAction(period=15.0, actions=[Node(
                package="movera_mapping", executable="survey_driver", name="survey_driver", output="screen",
                parameters=[{**sim, "route_file": route_file, "output_dir": out_dir,
                             "map_name": "akis_slam", "speed": float(arg("speed"))}])]))
    elif mode == "navigation":
        map_yaml = os.path.expanduser(arg("map")) or os.path.join(site, "maps", "akis_truth.yaml")
        if not os.path.isfile(map_yaml):
            raise RuntimeError(f"mode:=navigation harita bulunamadi: {map_yaml}")
        actions.append(TimerAction(period=12.0, actions=[include(
            "movera_navigation", "cart_navigation.launch.py", {"map": map_yaml})]))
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
        DeclareLaunchArgument("traffic", default_value="true",
                              description="true: akis.sdf + servis araclari, false: sakin.sdf (trafiksiz)"),
        DeclareLaunchArgument("gui", default_value="false"),
        DeclareLaunchArgument("clock_hz", default_value="100",
                              description="ROS /clock hizi (Hz); 0: gz her fizik adiminda (500 Hz)"),
        DeclareLaunchArgument("rviz", default_value="false", description="izleme gorunumu (movera_cart.rviz)"),
        DeclareLaunchArgument("survey", default_value="false",
                              description="mapping: rotayi otomatik sur (false: teleop ile elle)"),
        DeclareLaunchArgument("record", default_value="false", description="mapping: bag kaydet (out_dir/bag)"),
        DeclareLaunchArgument("speed", default_value="0.6", description="mapping survey: rota hizi (m/s)"),
        DeclareLaunchArgument("out_dir", default_value="~/.ros/movera_akis"),
        DeclareLaunchArgument("map", default_value="",
                              description="navigation: harita yaml (bos: maps/akis_truth.yaml)"),
        DeclareLaunchArgument("mission", default_value="true", description="navigation: gorev noktalarini gez"),
        DeclareLaunchArgument("rmw", default_value="cyclonedds", description="cyclonedds | fastrtps"),
        SetEnvironmentVariable("OPENBLAS_NUM_THREADS", "1"),
        SetEnvironmentVariable("OMP_NUM_THREADS", "1"),
        OpaqueFunction(function=rmw_env),
        OpaqueFunction(function=setup),
    ])
