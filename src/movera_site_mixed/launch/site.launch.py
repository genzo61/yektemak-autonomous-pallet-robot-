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

Karma filo (mode:=fleet): ayni sahada eski palet robotu (robot1, namespace /robot1, cerceveler
robot1/...) ve MOVERA Cart (cart1, namespace'siz). Ikisi de hibrit konumlama ve robot_agent ile
filo backend'ine (fleet/, REST API v2 127.0.0.1:8091) baglanir; filo siparisi alma istasyonunun
yuk tipine (pallet | stand) gore uygun robota atar. Duzen: config/mixed_site_fleet.yaml.
  ros2 launch movera_site_mixed site.launch.py mode:=fleet                # + ornek siparisler
  ros2 launch movera_site_mixed site.launch.py mode:=fleet orders:=false  # siparisleri API'den sen ver
Siparis istemcisi (order_client) API anahtarini out_dir/api_key'den okur; sonuc
out_dir/fleet_result.yaml, son satir FLEET_DEMO_DONE.
"""

import hashlib
import math
import os
import secrets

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
    return [include("movera_gazebo", "factory.launch.py", {"gui": arg("gui"), "world": world, "clock_hz": arg("clock_hz")}),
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
    spawns = stand_spawns(t, world_name)
    params = {"use_sim_time": True, **cart_agent_params(cart),
              "home": [float(v) for v in t["home"]],
              "station_names": list(t["stations"]),
              **{f"stations.{k}": [float(v) for v in p] for k, p in t["stations"].items()},
              "tasks": list(t["tasks"]),
              "localizer": "amcl" if localization == "amcl" else "robot_localization",
              "result_file": os.path.join(out_dir, "tasks_result.yaml")}
    manager = Node(package="movera_tasks", executable="mission_manager", name="mission_manager", output="screen",
                   remappings=[("odom", "odometry/filtered"), ("cmd_vel", "cmd_vel_dock")], parameters=[params])
    return [TimerAction(period=9.0, actions=spawns), TimerAction(period=30.0, actions=[manager])]


def stand_spawns(t, world_name):
    stand_sdf = os.path.join(get_package_share_directory("movera_gazebo"), "models", "movera_cart_stand",
                             "model.sdf")
    return [ExecuteProcess(cmd=["ros2", "run", "ros_gz_sim", "create", "-world", world_name, "-file", stand_sdf,
                                "-name", name, "-x", str(x), "-y", str(y), "-z", "0.005",
                                "-Y", str(math.radians(yaw))], output="log")
            for name, (x, y, yaw) in t.get("stands", {}).items()]


def demo_api_key(out_dir):
    """Tek kullanimlik demo anahtari: ozeti api_keys.yaml'a (filo), kendisi api_key'e (istemci)."""
    key = secrets.token_urlsafe(24)
    keys_file, key_file = os.path.join(out_dir, "api_keys.yaml"), os.path.join(out_dir, "api_key")
    for path, text in ((keys_file, yaml.safe_dump({"keys": [{"name": "demo-erp", "role": "operator",
                                                              "sha256": hashlib.sha256(key.encode()).hexdigest()}]})),
                       (key_file, key + "\n")):
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(text)
    return keys_file, key_file


def fleet(arg, site, stations, map_yaml, out_dir, world_name):
    """Karma filo: robot1 (palet, eski robot) + cart1 (sehpa, MOVERA Cart) + filo backend'i + kopru."""
    from movera_fleet_bridge.launch_helpers import fleet_actions
    from movera_tasks.robot_profile import (CART_PROFILE, agent_params, cart_agent_params, cart_dims,
                                            derive, load_profile, payload_kg, profile_dims, swept_radius)
    fleet_file = os.path.join(site, "config", f"{NAME}_fleet.yaml")
    with open(fleet_file) as f:
        cfg = yaml.safe_load(f)
    with open(os.path.join(site, "config", f"{NAME}_tasks.yaml")) as f:
        tasks_cfg = yaml.safe_load(f)
    with open(os.path.join(get_package_share_directory("movera_description"), "config", "cart",
                           "movera_cart.yaml")) as f:
        cart = yaml.safe_load(f)
    st = cfg["stations"]
    robots = cfg["robots"]
    pallet_sdf = os.path.join(get_package_share_directory("movera_gazebo"), "models", "movera_pallet", "model.sdf")
    spawns = stand_spawns(tasks_cfg, world_name) + [
        ExecuteProcess(cmd=["ros2", "run", "ros_gz_sim", "create", "-world", world_name, "-file", pallet_sdf,
                            "-name", pid, "-x", str(st[s]["x"]), "-y", str(st[s]["y"]), "-z", "0.0",
                            "-Y", str(st[s]["yaw"])], output="log")
        for s, pid in cfg["initial_pallets"].items() if st[s].get("load", "pallet") == "pallet"]
    actions = [TimerAction(period=9.0, actions=spawns)]
    sim = {"use_sim_time": True}
    loc = arg("localization")
    capacities, dims, profiles, agents = {}, {}, {}, []
    for name, r in robots.items():
        h = st[r["home"]]
        home = [float(h["x"]), float(h["y"]), float(h["yaw"])]
        common = {"robot_name": name, "home": home, "rtk_required": loc == "gnss"}
        if r["kind"] == "movera_cart":
            capacities[name] = float(cart.get("payload_kg") or 0.0)
            dims[name], profiles[name] = cart_dims(cart), CART_PROFILE
            # Araba namespace'siz calisir; sadece filo konulari /<ad>/agent/... altina baglanir
            agents.append(Node(
                package="movera_tasks", executable="robot_agent", name="robot_agent", output="screen",
                parameters=[{**sim, **cart_agent_params(cart), **common,
                             "localizer": "amcl" if loc == "amcl" else "robot_localization"}],
                remappings=[("odom", "odometry/filtered"), ("cmd_vel", "cmd_vel_dock"),
                            *([] if loc == "amcl" else [("amcl_pose", "localization/pose")]),
                            *[(f"agent/{t}", f"/{name}/agent/{t}") for t in ("task", "cancel", "estop", "restart", "hold")]]))
            continue
        prof = load_profile(r.get("profile", "small"))
        capacities[name] = payload_kg(prof) or 0.0
        dims[name], profiles[name] = profile_dims(prof), prof["name"]
        fp = derive(prof, "front_rear")
        if arg("zones") == "true":
            # yasak bolge palet robotu icin de gecerli: kendi maskesi, kendi (bos / yuklu) payiyla
            actions.append(TimerAction(period=20.0, actions=[Node(
                package="movera_mapping", executable="zone_server", name="zone_server", namespace=name,
                output="screen",
                parameters=[{**sim, "zones_file": os.path.join(site, "config", f"{NAME}_zones.yaml"),
                             "base_frame": f"{name}/base_footprint",
                             "mask_topic": f"/{name}/keepout_filter_mask",
                             "keepout_margin": swept_radius(fp["footprint_empty"]),
                             "keepout_margin_loaded": swept_radius(fp["footprint_loaded"]),
                             # hiz bolgeleri bu robotta uygulanmaz (eski davranis): cikis dinlenmiyor
                             "speed_in_topic": "zones/speed_in", "speed_out_topic": "zones/speed_out"}])]))
        pose = {"x": str(home[0]), "y": str(home[1]), "yaw": str(home[2])}
        actions += [
            TimerAction(period=6.0, actions=[include(
                "movera_gazebo", "spawn_robot.launch.py",
                {"ns": name, "color": r.get("color", "Blue"), "lidar_layout": "front_rear",
                 "profile": prof["name"], "odom_source": "drift", **pose})]),
            TimerAction(period=20.0, actions=[include(
                "movera_navigation", "robot_navigation.launch.py",
                {"ns": name, **pose, "localization": loc, "lidar_layout": "front_rear", "profile": prof["name"],
                 "odom_source": "drift", "map": map_yaml, "stations_file": stations,
                 "keepout_info_topic": f"/{name}/keepout_filter_info" if arg("zones") == "true" else "",
                 "monitor_csv": os.path.join(out_dir, f"localization_{name}.csv") if loc == "hybrid" else ""})]),
        ]
        agents.append(Node(
            package="movera_tasks", executable="robot_agent", name="robot_agent", namespace=name, output="screen",
            parameters=[{**sim, **agent_params(prof, "front_rear")},
                        os.path.join(get_package_share_directory("movera_fleet_bridge"), "config", "agent.yaml"),
                        {**common, "localizer": "map_server" if loc == "gnss" else "amcl"}],
            remappings=[("amcl_pose", "localization/pose")] if loc == "hybrid" else []))
    keys_file, key_file = demo_api_key(out_dir)
    settings = {
        "stations_file": fleet_file, "homes": [robots[n]["home"] for n in robots],
        "load_types": {n: list(r["load_types"]) for n, r in robots.items()},
        "robot_payload_kg": {n: c for n, c in capacities.items() if c > 0},
        "robot_dims": dims, "robot_profiles": profiles,
        "wait_points": cfg.get("wait_points", {}), "mode": "manual", "fresh_db": True,
        "db_path": os.path.join(out_dir, "fleet.db"), "api_keys_file": keys_file,
        "api_port": int(arg("api_port")), "insights": False,
        "events_file": os.path.join(out_dir, "webhooks.yaml"),
    }
    actions += fleet_actions(settings, list(robots), "mixed_building")
    actions.append(TimerAction(period=40.0, actions=agents))
    if arg("orders").lower() == "true":
        actions.append(TimerAction(period=45.0, actions=[Node(
            package="movera_fleet_bridge", executable="order_client", name="order_client", output="screen",
            arguments=["--url", f"http://127.0.0.1:{arg('api_port')}", "--key-file", key_file,
                       "--orders", fleet_file, "--out", os.path.join(out_dir, "fleet_result.yaml")])]))
    return actions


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
    if arg("mode") not in ("navigation", "tasks", "fleet"):
        raise RuntimeError(f"mode: navigation | mapping | tasks | fleet, gelen: {arg('mode')}")
    nav_args = {"map": map_yaml, "localization": localization, **pose,
                "stations_file": stations,
                "zones_file": os.path.join(site, "config", f"{NAME}_zones.yaml") if arg("zones") == "true" else "",
                "monitor_csv": os.path.join(out_dir, f"localization_{localization}.csv")}
    if arg("mode") == "fleet":
        # arabanin acil durdurmasi ve yeniden baslatma izni filodan gelir
        with open(os.path.join(site, "config", f"{NAME}_fleet.yaml")) as f:
            fleet_robots = yaml.safe_load(f)["robots"]
        cart = next(n for n, r in fleet_robots.items() if r["kind"] == "movera_cart")
        nav_args["estop_topic"] = f"/{cart}/agent/estop"
        nav_args["restart_topic"] = f"/{cart}/agent/restart"
    actions = [
        *robot(arg, world, pose),
        TimerAction(period=12.0, actions=[Node(
            package="movera_mapping", executable="trajectory_logger", name="trajectory_logger",
            output="screen",
            parameters=[{**sim, "csv": os.path.join(out_dir, f"trajectory_{localization}.csv")}])]),
        TimerAction(period=12.0, actions=[include("movera_navigation", "cart_navigation.launch.py", nav_args)]),
    ]
    if arg("mode") == "fleet":
        actions += fleet(arg, site, stations, map_yaml, out_dir, "movera_mixed_site")
    elif arg("mode") == "tasks":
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
        DeclareLaunchArgument("mode", default_value="navigation", description="navigation | mapping | tasks | fleet"),
        DeclareLaunchArgument("zones", default_value="true",
                              description="saha bolgeleri (config/mixed_site_zones.yaml): yasak + hiz bolgeleri"),
        DeclareLaunchArgument("localization", default_value="hybrid", description="hybrid | amcl | gnss"),
        DeclareLaunchArgument("survey", default_value="true", description="mapping: rotayi otomatik sur"),
        DeclareLaunchArgument("record", default_value="false", description="mapping: bag kaydet (out_dir/bag)"),
        DeclareLaunchArgument("speed", default_value="0.6", description="mapping: rota hizi (m/s)"),
        DeclareLaunchArgument("gui", default_value="false"),
        DeclareLaunchArgument("clock_hz", default_value="100",
                              description="ROS /clock hizi (Hz); 0: gz her fizik adiminda (500 Hz)"),
        DeclareLaunchArgument("rviz", default_value="false", description="izleme gorunumu (movera_cart.rviz)"),
        DeclareLaunchArgument("map", default_value="", description="bos = sahanin uretilmis haritasi"),
        DeclareLaunchArgument("mission", default_value="true", description="gorev noktalarini gez"),
        DeclareLaunchArgument("out_dir", default_value="~/.ros/movera_mixed_site"),
        DeclareLaunchArgument("orders", default_value="true", description="fleet: ornek siparisleri API'den ver"),
        DeclareLaunchArgument("api_port", default_value="8091", description="fleet: filo REST API portu"),
        DeclareLaunchArgument("rmw", default_value="cyclonedds", description="cyclonedds | fastrtps"),
        SetEnvironmentVariable("OPENBLAS_NUM_THREADS", "1"),
        SetEnvironmentVariable("OMP_NUM_THREADS", "1"),
        OpaqueFunction(function=rmw_env),
        OpaqueFunction(function=setup),
    ])
