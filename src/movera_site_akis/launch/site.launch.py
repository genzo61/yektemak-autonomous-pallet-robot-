"""AKIS SAHASI: MOVERA Cart (mecanum, 2 capraz LiDAR) + 56 x 36 m kapali fabrika.

  surum:=v3 (varsayilan) V3 fabrikasi: 2 otomatik kapi, 3 yuruyen isci, 2 forklift, 3 servis araci,
            konveyor ve kollar (V3 gz eklentisi libmovera_v3.so). Kapilar arabaya acilir, isci/forklift/
            servis araci ona yol verir. Filo duraklari CH_CART, YUK1..3_A/B (koridor yuk noktalari),
            SEVK_1..4; ayarlar config/akis_v3_*.yaml, harita maps/akis_v3_truth.yaml, panel 'akis_v3'.
  surum:=v2 onceki Akis: 3 servis araci (akis_traffic dugumu), RAF_1..6 / SEVK_1..4 duraklari.

  1) mode:=mapping     slam_toolbox harita cikarir. Varsayilan survey:=false: robotu klavyeyle
                       sen surersin (ayri terminal, asagida). survey:=true: rota otomatik surulur.
  2) mode:=navigation  kayitli harita uzerinde AMCL + Nav2 (MPPI, holonomik), mission:=true ise
                       config/akis_route.yaml nav_goals noktalari sirayla gezilir.

  ros2 launch movera_site_akis site.launch.py mode:=mapping
  (2. terminal) ros2 run teleop_twist_keyboard teleop_twist_keyboard
  (3. terminal, haritayi kaydet; isim istedigin gibi)
      ros2 run nav2_map_server map_saver_cli -f ~/movera_akis/akis_slam --ros-args -p use_sim_time:=true
  ros2 launch movera_site_akis site.launch.py mode:=navigation map:=$HOME/movera_akis/akis_slam.yaml

  3) mode:=fleet       harita uzerinde filo: MOVERA Cart (cart1) sehpa tasir; siparisler filo
                       backend'inden (REST API v2 127.0.0.1:8091) ve web panelinden (:8080) gelir.
                       Duzen surumun fleet ayarinda (v3: akis_v3_fleet.yaml, v2: akis_fleet.yaml);
                       panel surumun haritasini (akis_v3 / akis) gosterir.

  ros2 launch movera_site_akis site.launch.py mode:=fleet orders:=false   # siparisleri panelden sen ver
  orders:=true (varsayilan): order_client ornek siparisleri verir, sonuc out_dir/fleet_result.yaml,
  son satir FLEET_DEMO_DONE. API anahtari out_dir/api_key.

  traffic:=true  (varsayilan) hareketli dunya: v3 worlds/akis_v3.sdf, v2 worlds/akis.sdf.
  traffic:=false ayni yerlesim hareketli araclar olmadan (v3: akis_v3_sakin.sdf, kapilar acik;
                 v2: sakin.sdf). Temiz SLAM haritasi icin onerilir: hareketli araclar iz birakir.
  map:= (navigation, fleet) varsayilan maps/akis_v3_truth.yaml (v2: akis_truth.yaml), dunyanin
        geometrisinden uretilmis harita.
  gui:=false (varsayilan) basliksiz Gazebo. gui:=true: Gazebo penceresi 12 s sonra ayri acilir
             (kapatirsan simulasyon surer; yeniden acmak icin: gz sim -g). rviz:=true izleme gorunumu.

'map' cercevesi = robotun basladigi poz (home, dunyada 3.5, 4.5, 0). SLAM haritasi da, hazir harita da
bu cercevededir; rota/gorev noktalari dunya cercevesinde yazilir, nav_mission cevirir.
"""

import math
import os

from ament_index_python.packages import get_package_prefix, get_package_share_directory
from launch import LaunchDescription
from launch.actions import (AppendEnvironmentVariable, DeclareLaunchArgument, ExecuteProcess, IncludeLaunchDescription,
                            OpaqueFunction, SetEnvironmentVariable, TimerAction)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

import json
import yaml

CART = "cart1"
# fleet_bridge dogru dunyanin acik oldugunu 'gz model --list'te bu modeli arayarak dogrular
CHECK_MODEL = "Hucre_montaj"

# surum -> gz dunya adi (sehpalar bu dunyaya eklenir), dunyalar (trafikli, trafiksiz), ayar ve harita
SURUMLER = {
    "v3": {"world_name": "movera_v3", "worlds": ("akis_v3.sdf", "akis_v3_sakin.sdf"),
           "route": "akis_v3_route.yaml", "fleet": "akis_v3_fleet.yaml", "map": "akis_v3_truth.yaml",
           "nav": "akis_v3_nav.yaml"},
    "v2": {"world_name": "movera_akis", "worlds": ("akis.sdf", "sakin.sdf"),
           "route": "akis_route.yaml", "fleet": "akis_fleet.yaml", "map": "akis_truth.yaml"},
}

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


def stand_spawns(stands, world_name):
    sdf = os.path.join(get_package_share_directory("movera_gazebo"), "models", "movera_cart_stand", "model.sdf")
    return [ExecuteProcess(cmd=["ros2", "run", "ros_gz_sim", "create", "-world", world_name, "-file", sdf,
                                "-name", name, "-x", str(x), "-y", str(y), "-z", "0.005",
                                "-Y", str(math.radians(yaw))], output="log")
            for name, (x, y, yaw) in stands.items()]


def fleet(arg, site, route, out_dir, sv):
    """Akis filosu: MOVERA Cart (cart1) + filo backend'i + kopru (+ ornek siparisler).

    Duzen dunya cercevesinde yazilir, burada 'map' cercevesine (orijin = route home) cevrilir."""
    from movera_fleet_bridge.launch_helpers import demo_api_key, fleet_actions
    from movera_mapping.route import map_origin, stations_to_frame
    from movera_tasks.robot_profile import CART_PROFILE, cart_agent_params, cart_dims
    with open(os.path.join(site, "config", sv["fleet"])) as f:
        cfg = yaml.safe_load(f)
    with open(os.path.join(get_package_share_directory("movera_description"), "config", "cart",
                           "movera_cart.yaml")) as f:
        cart = yaml.safe_load(f)
    if cfg.get("frame", "world") != "world":
        raise RuntimeError(f"{sv['fleet']}: frame: world bekleniyor")
    robots = cfg["robots"]
    if list(robots) != [CART] or robots[CART]["kind"] != "movera_cart":
        raise RuntimeError(f"akis filosu tek MOVERA Cart ({CART}) destekler")
    origin = map_origin(route)
    stations = stations_to_frame(cfg["stations"], origin)
    layout = {k: v for k, v in cfg.items() if k != "home"}
    layout.update(frame="map", map_origin_world=[float(v) for v in origin], stations=stations)
    layout_file = os.path.join(out_dir, "fleet_layout.yaml")
    with open(layout_file, "w") as f:
        f.write(f"# site.launch.py mode:=fleet uretti: {sv['fleet']}, istasyonlar 'map' cercevesinde\n"
                "# (orijin = route home). stands dunya cercevesinde kalir (Gazebo).\n")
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
                     "rtk_required": False, "localizer": "amcl",
                     "battery_start": float(arg("battery_start")), "charge_feedback": arg("charge_feedback")}],
        # araba namespace'siz calisir; sadece filo konulari /<ad>/agent/... altina baglanir
        remappings=[("odom", "odometry/filtered"), ("cmd_vel", "cmd_vel_dock"),
                    *[(f"agent/{t}", f"/{CART}/agent/{t}") for t in ("task", "cancel", "estop", "restart", "hold")]])
    actions = [TimerAction(period=9.0, actions=stand_spawns(cfg.get("stands") or {}, sv["world_name"])),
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
    surum = arg("surum").lower()
    if surum not in SURUMLER:
        raise RuntimeError(f"surum: {' | '.join(SURUMLER)}, gelen: {surum}")
    sv = SURUMLER[surum]
    traffic = arg("traffic").lower() == "true"
    mapping = get_package_share_directory("movera_mapping")
    site = get_package_share_directory("movera_site_akis")
    world = os.path.join(site, "worlds", sv["worlds"][0 if traffic else 1])
    route_file = os.path.join(site, "config", sv["route"])
    with open(route_file) as f:
        route = yaml.safe_load(f)
    hx, hy, hyaw = route["home"]
    out_dir = os.path.expanduser(arg("out_dir"))
    os.makedirs(out_dir, exist_ok=True)
    sim = {"use_sim_time": True}

    actions = []
    if surum == "v3":
        # V3 fabrika eklentisi (libmovera_v3.so) bu paketin lib/ klasorunde
        actions.append(AppendEnvironmentVariable(
            "GZ_SIM_SYSTEM_PLUGIN_PATH", os.path.join(get_package_prefix("movera_site_akis"), "lib")))
    actions += [
        # Sunucu her zaman basliksiz; pencere (gui:=true) ayri surec. Birlikte acilinca yavas (yazilim
        # render) pencere sahne yuklenirken eklenen robotu / sehpalari kaciriyordu. Ayri acilan pencere
        # tum sahneyi bastan ister; kapatilinca da simulasyon durmaz.
        include("movera_gazebo", "factory.launch.py", {"gui": "false", "world": world, "clock_hz": arg("clock_hz")}),
        TimerAction(period=5.0, actions=[include(
            "movera_gazebo", "spawn_cart.launch.py", {"x": str(hx), "y": str(hy), "yaw": str(hyaw)})]),
        TimerAction(period=12.0, actions=[Node(
            package="movera_mapping", executable="trajectory_logger", name="trajectory_logger",
            output="screen", parameters=[{**sim, "csv": os.path.join(out_dir, f"trajectory_{mode}.csv")}])]),
    ]
    if arg("gui").lower() in ("true", "1"):
        # robot 5. s'de, sehpalar (fleet) 9. s'de eklenir
        actions.append(TimerAction(period=12.0, actions=[ExecuteProcess(
            cmd=["gz", "sim", "-g", "-v", "2"], name="gz_gui", output="log")]))
    if traffic and surum == "v2":
        # V3'te hareketli araclari dunyadaki eklenti surer; ROS trafik dugumu yalniz V2'de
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
    elif mode in ("navigation", "fleet"):
        map_yaml = os.path.expanduser(arg("map")) or os.path.join(site, "maps", sv["map"])
        if not os.path.isfile(map_yaml):
            raise RuntimeError(f"mode:={mode} harita bulunamadi: {map_yaml}")
        nav = {"map": map_yaml}
        if sv.get("nav"):
            nav["params_extra"] = os.path.join(site, "config", sv["nav"])
        if mode == "fleet":
            # arabanin acil durdurmasi ve yeniden baslatma izni filodan gelir
            nav["estop_topic"] = f"/{CART}/agent/estop"
            nav["restart_topic"] = f"/{CART}/agent/restart"
        actions.append(TimerAction(period=12.0, actions=[include(
            "movera_navigation", "cart_navigation.launch.py", nav)]))
        if mode == "fleet":
            actions += fleet(arg, site, route, out_dir, sv)
        elif arg("mission").lower() == "true":
            actions.append(TimerAction(period=30.0, actions=[Node(
                package="movera_mapping", executable="nav_mission", name="nav_mission", output="screen",
                parameters=[{**sim, "route_file": route_file,
                             "result_file": os.path.join(out_dir, "nav_result.yaml")}])]))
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
        DeclareLaunchArgument("surum", default_value="v3",
                              description="v3: kapili, isci/forkliftli V3 fabrikasi | v2: onceki Akis"),
        DeclareLaunchArgument("traffic", default_value="true",
                              description="true: hareketli dunya, false: ayni yerlesim trafiksiz"),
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
                              description="navigation/fleet: harita yaml (bos: surumun hazir haritasi)"),
        DeclareLaunchArgument("mission", default_value="true", description="navigation: gorev noktalarini gez"),
        DeclareLaunchArgument("orders", default_value="true", description="fleet: ornek siparisleri API'den ver"),
        DeclareLaunchArgument("battery_start", default_value="100", description="fleet: baslangic pili (%, simule)"),
        DeclareLaunchArgument("charge_feedback", default_value="simulated",
                              description="fleet: simulated | hardware (charger/feedback olcumu gerekir)"),
        DeclareLaunchArgument("api_port", default_value="8091", description="fleet: filo REST API portu"),
        DeclareLaunchArgument("rmw", default_value="cyclonedds", description="cyclonedds | fastrtps"),
        SetEnvironmentVariable("OPENBLAS_NUM_THREADS", "1"),
        SetEnvironmentVariable("OMP_NUM_THREADS", "1"),
        OpaqueFunction(function=rmw_env),
        OpaqueFunction(function=setup),
    ])
