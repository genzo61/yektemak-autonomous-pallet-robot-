"""KAPALI ALAN SLAM DEMOSU: MOVERA Cart (mecanum, 2 capraz LiDAR) + 36 x 22 m depo.

Gercek sahadaki akisin aynisi:
  1) mode:=mapping     robot rotayi surer (elle surus yerine), slam_toolbox haritayi cikarir,
                       bitince poz grafi + harita diske yazilir.
  2) map_report        harita temizlenir, gercek haritaya gore kalite olculur.
  3) mode:=navigation  kayitli harita uzerinde AMCL + Nav2 (MPPI, holonomik) gorevleri.

  ros2 launch movera_site_indoor site.launch.py mode:=mapping out_dir:=/tmp/slam1
  ros2 run movera_mapping map_report --slam /tmp/slam1/slam_map.yaml ... --clean /tmp/slam1/slam_map_clean.yaml
  ros2 launch movera_site_indoor site.launch.py mode:=navigation map:=/tmp/slam1/slam_map_nav.yaml

  4) mode:=fleet      SLAM haritasi uzerinde filo: MOVERA Cart (cart1) sehpa tasir, siparisler filo
                       backend'inden (REST API v2 127.0.0.1:8091) ve web panelinden (:8080) gelir.
                       Duzen config/indoor_warehouse_fleet.yaml (dunya cercevesi); istasyonlar SLAM
                       'map' cercevesine (home) cevrilip out_dir/fleet_layout.yaml olarak filoya verilir.

  ros2 launch movera_site_indoor site.launch.py mode:=fleet map:=/tmp/slam1/slam_map_nav.yaml \
      out_dir:=/tmp/fleet1 orders:=false          # siparisleri panelden / API'den sen ver
  orders:=true (varsayilan): order_client ornek siparisleri verir, sonuc out_dir/fleet_result.yaml,
  son satir FLEET_DEMO_DONE. API anahtari out_dir/api_key.

  gui:=false  (varsayilan) basliksiz Gazebo
  survey:=false  rotayi surme (RViz / teleop ile elle surmek icin)
  record:=true   mapping: sensor + TF + gercek konum bag'i (out_dir/bag), SLAM ayarlarini ayni
                 veriyle tekrar tekrar denemek icin (ros2 bag play --clock)
"""

import math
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


CART = "cart1"
WORLD_MODEL = "movera_indoor_warehouse"
CHECK_MODEL = "warehouse_building"      # filo koprusu dunyayi bu modelle dogrular


def stand_spawns(stands):
    sdf = os.path.join(get_package_share_directory("movera_gazebo"), "models", "movera_cart_stand", "model.sdf")
    return [ExecuteProcess(cmd=["ros2", "run", "ros_gz_sim", "create", "-world", WORLD_MODEL, "-file", sdf,
                                "-name", name, "-x", str(x), "-y", str(y), "-z", "0.005",
                                "-Y", str(math.radians(yaw))], output="log")
            for name, (x, y, yaw) in stands.items()]


def fleet(arg, site, route, out_dir, map_yaml):
    """Kapali depo filosu: MOVERA Cart (cart1) + filo backend'i + kopru (+ ornek siparisler).

    Navigasyon SLAM haritasinda; 'map' = robotun harita cikarmaya basladigi poz (route home).
    Saha duzeni dunya cercevesinde yazilir, burada 'map' cercevesine cevrilir."""
    from movera_fleet_bridge.launch_helpers import demo_api_key, fleet_actions
    from movera_mapping.route import map_origin, stations_to_frame
    from movera_tasks.robot_profile import CART_PROFILE, cart_agent_params, cart_dims
    with open(os.path.join(site, "config", "indoor_warehouse_fleet.yaml")) as f:
        cfg = yaml.safe_load(f)
    with open(os.path.join(get_package_share_directory("movera_description"), "config", "cart",
                           "movera_cart.yaml")) as f:
        cart = yaml.safe_load(f)
    if cfg.get("frame", "world") != "world":
        raise RuntimeError("indoor_warehouse_fleet.yaml: frame: world bekleniyor")
    robots = cfg["robots"]
    if list(robots) != [CART] or robots[CART]["kind"] != "movera_cart":
        raise RuntimeError(f"kapali depo filosu tek MOVERA Cart ({CART}) destekler")
    origin = map_origin(route)
    stations = stations_to_frame(cfg["stations"], origin)
    layout = {k: v for k, v in cfg.items() if k != "home"}
    layout.update(frame="map", map_origin_world=[float(v) for v in origin], stations=stations)
    layout_file = os.path.join(out_dir, "fleet_layout.yaml")
    with open(layout_file, "w") as f:
        f.write("# site.launch.py mode:=fleet uretti: indoor_warehouse_fleet.yaml, istasyonlar SLAM 'map'\n"
                "# cercevesinde (orijin = route home). stands dunya cercevesinde kalir (Gazebo).\n")
        yaml.safe_dump(layout, f, sort_keys=False)
    h = stations[robots[CART]["home"]]
    home = [float(h["x"]), float(h["y"]), float(h["yaw"])]
    sim = {"use_sim_time": True}
    keys_file, key_file = demo_api_key(out_dir)
    settings = {
        "stations_file": layout_file, "homes": [robots[CART]["home"]],
        "load_types": {CART: list(robots[CART]["load_types"])},
        "robot_payload_kg": {CART: float(cart.get("payload_kg") or 0.0)},
        "robot_dims": {CART: cart_dims(cart)}, "robot_profiles": {CART: CART_PROFILE},
        "wait_points": cfg.get("wait_points") or {}, "mode": "manual", "fresh_db": True,
        "db_path": os.path.join(out_dir, "fleet.db"), "api_keys_file": keys_file,
        "api_port": int(arg("api_port")), "insights": False,
        "events_file": os.path.join(out_dir, "webhooks.yaml"),
    }
    agent = Node(
        package="movera_tasks", executable="robot_agent", name="robot_agent", output="screen",
        parameters=[{**sim, **cart_agent_params(cart), "robot_name": CART, "home": home,
                     "rtk_required": False, "localizer": "amcl"}],
        # araba namespace'siz calisir; sadece filo konulari /<ad>/agent/... altina baglanir
        remappings=[("odom", "odometry/filtered"), ("cmd_vel", "cmd_vel_dock"),
                    *[(f"agent/{t}", f"/{CART}/agent/{t}") for t in ("task", "cancel", "estop", "restart", "hold")]])
    actions = [TimerAction(period=9.0, actions=stand_spawns(cfg.get("stands") or {})),
               *fleet_actions(settings, [CART], CHECK_MODEL),
               TimerAction(period=40.0, actions=[agent])]
    if arg("orders").lower() == "true":
        actions.append(TimerAction(period=45.0, actions=[Node(
            package="movera_fleet_bridge", executable="order_client", name="order_client", output="screen",
            arguments=["--url", f"http://127.0.0.1:{arg('api_port')}", "--key-file", key_file,
                       "--orders", layout_file, "--out", os.path.join(out_dir, "fleet_result.yaml")])]))
    return actions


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
        include("movera_gazebo", "factory.launch.py", {"gui": arg("gui"), "world": world, "clock_hz": arg("clock_hz")}),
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
    elif mode == "fleet":
        map_yaml = os.path.expanduser(arg("map"))
        if not os.path.isfile(map_yaml):
            raise RuntimeError(
                f"mode:=fleet SLAM haritasi ister, bulunamadi: {map_yaml}. Once mode:=mapping ve map_report "
                "(--nav ... slam_map_nav.yaml) calistirin, sonra map:=<slam_map_nav.yaml> verin.")
        actions.append(TimerAction(period=12.0, actions=[include(
            "movera_navigation", "cart_navigation.launch.py",
            # arabanin acil durdurmasi ve yeniden baslatma izni filodan gelir
            {"map": map_yaml, "estop_topic": f"/{CART}/agent/estop",
             "restart_topic": f"/{CART}/agent/restart"})]))
        actions += fleet(arg, site, route, out_dir, map_yaml)
    else:
        raise RuntimeError(f"mode: mapping | navigation | fleet, gelen: {mode}")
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
        DeclareLaunchArgument("mode", default_value="mapping", description="mapping | navigation | fleet"),
        DeclareLaunchArgument("gui", default_value="false"),
        DeclareLaunchArgument("clock_hz", default_value="100",
                              description="ROS /clock hizi (Hz); 0: gz her fizik adiminda (500 Hz)"),
        DeclareLaunchArgument("rviz", default_value="false", description="izleme gorunumu (movera_cart.rviz)"),
        DeclareLaunchArgument("survey", default_value="true", description="mapping: rotayi otomatik sur"),
        DeclareLaunchArgument("record", default_value="false", description="mapping: bag kaydet (out_dir/bag)"),
        DeclareLaunchArgument("speed", default_value="0.6", description="mapping: rota hizi (m/s)"),
        DeclareLaunchArgument("out_dir", default_value="~/.ros/movera_indoor_slam"),
        DeclareLaunchArgument("map", default_value="~/.ros/movera_indoor_slam/slam_map_clean.yaml",
                              description="navigation: kayitli (temizlenmis) SLAM haritasi"),
        DeclareLaunchArgument("mission", default_value="true", description="navigation: gorev noktalarini gez"),
        DeclareLaunchArgument("orders", default_value="true", description="fleet: ornek siparisleri API'den ver"),
        DeclareLaunchArgument("api_port", default_value="8091", description="fleet: filo REST API portu"),
        DeclareLaunchArgument("rmw", default_value="cyclonedds", description="cyclonedds | fastrtps"),
        SetEnvironmentVariable("OPENBLAS_NUM_THREADS", "1"),
        SetEnvironmentVariable("OMP_NUM_THREADS", "1"),
        OpaqueFunction(function=rmw_env),
        OpaqueFunction(function=setup),
    ])
