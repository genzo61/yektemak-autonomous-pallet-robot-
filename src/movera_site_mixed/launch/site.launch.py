"""KARMA SAHA DEMOSU: MOVERA Cart (mecanum, 2 capraz LiDAR) + kapali depo + acik avlu.

Robot depodan (RTK yok, LiDAR + harita) kapidan (RTK FLOAT, ikisi birden) avluya (RTK FIX)
cikar ve geri doner. Konum kaynagi hakem tarafindan bolgeye, RTK moduna ve tutarliliga gore
kesintisiz degistirilir; tek map -> odom'u harita cercevesindeki EKF yayinlar.

  ros2 launch movera_site_mixed site.launch.py                         # hybrid (varsayilan)
  ros2 launch movera_site_mixed site.launch.py localization:=amcl      # karsilastirma: sadece LiDAR
  ros2 launch movera_site_mixed site.launch.py localization:=gnss      # karsilastirma: sadece RTK

  gui:=false   (varsayilan) basliksiz Gazebo
  mission:=false   gorev noktalarini gezme (RViz / teleop ile elle)
  out_dir      sonuc: nav_result_<mod>.yaml, trajectory_<mod>.csv, localization_<mod>.csv

Harita iki yoldan gelir:
  1) map bos (varsayilan): dunya geometrisinden uretilmis, GNSS datumuna bagli harita
     (src/movera_site_mixed/tools/generate_mixed_site.py).
  2) SLAM + georef (gercek sahadaki akis):
       ros2 launch movera_site_mixed site.launch.py mode:=mapping out_dir:=$HOME/mixed_slam
           robot rotayi surer, slam_toolbox haritayi cikarir; RTK FIX olan her anda
           (SLAM pozu, RTK konumu) cifti gnss_pairs.csv'ye yazilir
       ros2 run movera_mapping georef --slam $HOME/mixed_slam/slam_map.yaml \
           --pairs $HOME/mixed_slam/gnss_pairs.csv --out $HOME/mixed_slam/slam_map_geo.yaml --clean
           harita GNSS cercevesine dondurulur
       ros2 launch movera_site_mixed site.launch.py map:=$HOME/mixed_slam/slam_map_geo.yaml

Yuk tasima (mode:=tasks): config/mixed_site_tasks.yaml'daki sehpalar sahaya konur, gorev
yoneticisi (movera_tasks mission_manager, load_type=stand) her gorevde sehpanin onune gider,
LiDAR ile olcer, altina girer, kaldirir, tasir, birakir ve cikar. Sonuc: out_dir/tasks_result.yaml
  ros2 launch movera_site_mixed site.launch.py mode:=tasks
"""

import math
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, ExecuteProcess, IncludeLaunchDescription, OpaqueFunction,
                            SetEnvironmentVariable, TimerAction)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

import yaml

NAME = "mixed_site"

# SLAM'i bag'den tekrar kosmak icin (kapali alan sahasindaki liste + RTK)
BAG_TOPICS = ["/clock", "/scan", "/tf", "/tf_static", "/imu/data", "/wheel/odom",
              "/odometry/filtered", "/ground_truth/odom", "/gnss/fix", "/gnss/quality"]


def include(pkg, name, args):
    return IncludeLaunchDescription(
        PythonLaunchDescriptionSource(PathJoinSubstitution([FindPackageShare(pkg), "launch", name])),
        launch_arguments=args.items())


def robot(arg, world, pose):
    return [include("movera_gazebo", "factory.launch.py", {"gui": arg("gui"), "world": world}),
            TimerAction(period=5.0, actions=[include("movera_gazebo", "spawn_cart.launch.py", pose)])]


def mapping(arg, route_file, stations, out_dir):
    """slam_toolbox + rota surucusu + RTK simulatoru + (SLAM pozu, RTK) cift kaydi."""
    sim = {"use_sim_time": True}
    slam_cfg = os.path.join(get_package_share_directory("movera_mapping"), "config", "slam_toolbox_cart.yaml")
    actions = [
        TimerAction(period=12.0, actions=[
            include("slam_toolbox", "online_async_launch.py",
                    {"slam_params_file": slam_cfg, "use_sim_time": "true", "autostart": "true"}),
            Node(package="movera_mapping", executable="trajectory_logger", name="trajectory_logger",
                 output="screen", parameters=[{**sim, "csv": os.path.join(out_dir, "trajectory_mapping.csv")}]),
            # harita cikarirken de robot RTK tasir: SLAM onu kullanmaz, sadece georef icin kaydedilir
            Node(package="movera_gnss", executable="rtk_simulator", name="rtk_simulator", output="screen",
                 parameters=[sim, {"stations_file": stations, "frame_id": "base_footprint", "seed": 7}],
                 remappings=[("odom", "ground_truth/odom")]),
            Node(package="movera_mapping", executable="georef_logger", name="georef_logger", output="screen",
                 parameters=[sim, {"stations_file": stations, "csv": os.path.join(out_dir, "gnss_pairs.csv")}]),
        ]),
    ]
    if arg("record").lower() == "true":
        actions.append(TimerAction(period=11.0, actions=[ExecuteProcess(
            cmd=["ros2", "bag", "record", "-o", os.path.join(out_dir, "bag"), "--use-sim-time", *BAG_TOPICS],
            output="log")]))
    if arg("survey").lower() == "true":
        actions.append(TimerAction(period=15.0, actions=[Node(
            package="movera_mapping", executable="survey_driver", name="survey_driver", output="screen",
            parameters=[{**sim, "route_file": route_file, "output_dir": out_dir,
                         "map_name": "slam_map", "speed": float(arg("speed"))}])]))
    return actions


def tasks(arg, site, cfg_file, localization, out_dir, world_name):
    """Sehpalari koy + gorev yoneticisi (sehpa modu)."""
    from movera_tasks.robot_profile import cart_agent_params
    with open(cfg_file) as f:
        t = yaml.safe_load(f)
    with open(os.path.join(get_package_share_directory("movera_description"), "config", "cart",
                           "movera_cart.yaml")) as f:
        cart = yaml.safe_load(f)
    stand_sdf = os.path.join(get_package_share_directory("movera_gazebo"), "models", "movera_cart_stand",
                             "model.sdf")
    spawns = [ExecuteProcess(cmd=["ros2", "run", "ros_gz_sim", "create", "-world", world_name, "-file", stand_sdf,
                                  "-name", name, "-x", str(x), "-y", str(y), "-z", "0.005",
                                  "-Y", str(math.radians(yaw))], output="log")
              for name, (x, y, yaw) in t.get("stands", {}).items()]
    params = {"use_sim_time": True, **cart_agent_params(cart),
              "home": [float(v) for v in t["home"]],
              "station_names": list(t["stations"]),
              **{f"stations.{k}": [float(v) for v in p] for k, p in t["stations"].items()},
              "tasks": list(t["tasks"]),
              "localizer": "amcl" if localization == "amcl" else "robot_localization",
              "result_file": os.path.join(out_dir, "tasks_result.yaml")}
    manager = Node(package="movera_tasks", executable="mission_manager", name="mission_manager", output="screen",
                   remappings=[("odom", "odometry/filtered")], parameters=[params])
    return [TimerAction(period=9.0, actions=spawns), TimerAction(period=30.0, actions=[manager])]


def setup(context):
    arg = lambda n: LaunchConfiguration(n).perform(context)  # noqa: E731
    localization = arg("localization")
    site = get_package_share_directory("movera_site_mixed")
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

    if arg("mode") == "mapping":
        return [*robot(arg, world, pose), *mapping(arg, route_file, stations, out_dir)]
    if arg("mode") not in ("navigation", "tasks"):
        raise RuntimeError(f"mode: navigation | mapping | tasks, gelen: {arg('mode')}")
    nav_args = {"map": map_yaml, "localization": localization, **pose,
                "stations_file": stations,
                "monitor_csv": os.path.join(out_dir, f"localization_{localization}.csv")}
    actions = [
        *robot(arg, world, pose),
        TimerAction(period=12.0, actions=[Node(
            package="movera_mapping", executable="trajectory_logger", name="trajectory_logger",
            output="screen",
            parameters=[{**sim, "csv": os.path.join(out_dir, f"trajectory_{localization}.csv")}])]),
        TimerAction(period=12.0, actions=[include("movera_navigation", "cart_navigation.launch.py", nav_args)]),
    ]
    if arg("mode") == "tasks":
        actions += tasks(arg, site, os.path.join(site, "config", f"{NAME}_tasks.yaml"), localization, out_dir,
                         "movera_mixed_site")
    elif arg("mission").lower() == "true":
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
        DeclareLaunchArgument("mode", default_value="navigation", description="navigation | mapping | tasks"),
        DeclareLaunchArgument("localization", default_value="hybrid", description="hybrid | amcl | gnss"),
        DeclareLaunchArgument("survey", default_value="true", description="mapping: rotayi otomatik sur"),
        DeclareLaunchArgument("record", default_value="false", description="mapping: bag kaydet (out_dir/bag)"),
        DeclareLaunchArgument("speed", default_value="0.6", description="mapping: rota hizi (m/s)"),
        DeclareLaunchArgument("gui", default_value="false"),
        DeclareLaunchArgument("rviz", default_value="false", description="izleme gorunumu (movera_cart.rviz)"),
        DeclareLaunchArgument("map", default_value="", description="bos = sahanin uretilmis haritasi"),
        DeclareLaunchArgument("mission", default_value="true", description="gorev noktalarini gez"),
        DeclareLaunchArgument("out_dir", default_value="~/.ros/movera_mixed_site"),
        DeclareLaunchArgument("rmw", default_value="cyclonedds", description="cyclonedds | fastrtps"),
        SetEnvironmentVariable("OPENBLAS_NUM_THREADS", "1"),
        SetEnvironmentVariable("OMP_NUM_THREADS", "1"),
        OpaqueFunction(function=rmw_env),
        OpaqueFunction(function=setup),
    ])
