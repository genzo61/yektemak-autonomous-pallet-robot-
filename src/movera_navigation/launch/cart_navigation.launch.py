"""MOVERA Cart icin Nav2: harita + konumlama + MPPI (Omni).

  ros2 launch movera_navigation cart_navigation.launch.py map:=/yol/slam_map_nav.yaml
  ros2 launch movera_navigation cart_navigation.launch.py map:=... localization:=hybrid \
      stations_file:=.../stations.yaml x:=3.5 y:=0 yaw:=0

Robot ve sensor zinciri (yerel EKF: odom -> base_footprint, birlesik /scan) ayri baslatilir:
movera_gazebo/spawn_cart.launch.py. Parametreler: nav2_bringup varsayilanlari +
config/cart_nav2_overrides.yaml. Hiz zinciri: controller/behavior -> cmd_vel_nav ->
velocity_smoother -> cmd_vel_smoothed -> collision_monitor -> cmd_vel (safety:=true, varsayilan).
safety:=false ile monitor calismaz, smoother dogrudan cmd_vel'e yazar (onceki davranis).

Hareket komutu secici (cmd_mux:=true, varsayilan): Nav2'nin son cikisi cmd_vel yerine
cmd_vel_auto'ya gider; command_mux (movera_tasks) acil durdurma, manuel mod (cmd_vel_teleop),
gorev katmaninin goreli manevralari (cmd_vel_dock) ve konum kilidine gore tek cmd_vel uretir.
Gorev katmani dugumleri cmd_vel -> cmd_vel_dock remap'iyle baslatilmalidir. cmd_mux:=false
onceki zincir.

Konum bekcisi (guard:=true, varsayilan; amcl ve hybrid): localization_guard taramayi haritayla
karsilastirir; konum kaybolursa command_mux Nav2 komutlarini keser, bekci robot durunca yeniden
konumlar (AMCL initialpose, hibritte ekf_global/set_pose). Acilista konum dogrulanana kadar
otonom hareket yok. pose_file: son saglam poz (gercek robotta kapanip acilma icin).

Saha bolgeleri (zones:=true, varsayilan, cmd_mux ile): zone_server (movera_mapping) zones_file'daki
yasak bolgeleri Nav2 KeepoutFilter maskesine (iki maliyet haritasi) yazar, robotun bulundugu hiz
bolgesine gore hiz sinirini gorev istegiyle birlestirir. stuck_monitor: Nav2 suruyor ama robot
ilerlemiyorsa (LiDAR'in goremedigi engel) yolun yonune gecici bir yasak daire koydurur.
Hiz zinciri: gorev (speed_limit) -> zone_server -> [hibritte hakem] -> controller_server.

Konumlama (map -> odom):
  localization:=amcl    (varsayilan) LiDAR + harita, AMCL TF'i yayinlar. Kapali alan.
  localization:=hybrid  AMCL (TF yayinlamaz) + RTK; movera_localization hakemi ikisini bolgeye,
                        RTK moduna ve tutarliliga gore suzer, harita cercevesindeki EKF
                        (ekf_global) tek map -> odom'u yayinlar. Konum guveni dusunce hiz kisilir.
  localization:=gnss    Sadece RTK + teker + IMU (ekf_global). Acik alan.
hybrid ve gnss icin stations_file (datum, gnss_zones, localization_zones) gerekir ve 'map'
cercevesi dunya / GNSS datum cercevesidir. x, y, yaw robotun bu cercevedeki baslangic pozudur.
Harita cercevesindeki EKF ciktisi /odometry/global (yerel EKF /odometry/filtered ile karismasin).
"""

import os
import tempfile

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

import yaml

GLOBAL = "odometry/global"


def ekf_global_params(x, y, yaw, localization):
    """map cercevesindeki EKF: teker hizlari + IMU yonu + (hakemden suzulmus) AMCL / RTK konumu."""
    p = {
        "frequency": 20.0, "two_d_mode": True, "publish_tf": True, "print_diagnostics": False,
        "map_frame": "map", "odom_frame": "odom", "base_link_frame": "base_footprint",
        "world_frame": "map", "transform_timeout": 0.1,
        # mecanum: vx, vy, vyaw
        "odom0": "/wheel/odom",
        "odom0_config": [False, False, False, False, False, False,
                         True, True, False, False, False, True, False, False, False],
        "imu0": "/imu/data",
        "imu0_config": [False, False, False, False, False, True,
                        False, False, False, False, False, True, False, False, False],
        "imu0_remove_gravitational_acceleration": True,
        "initial_state": [x, y, 0.0, 0.0, 0.0, yaw, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    }
    xy = [True, True, False, False, False, False, False, False, False, False, False, False, False, False, False]
    if localization == "hybrid":
        p.update({
            "pose0": "/localization/lidar_pose",
            "pose0_config": [True, True, False, False, False, True,
                             False, False, False, False, False, False, False, False, False],
            "pose0_differential": False,
            "odom1": "/localization/gnss_odom", "odom1_config": xy,
            # hakem zaten kapi uyguluyor; EKF'nin Mahalanobis esigi son emniyet
            "pose0_rejection_threshold": 8.0, "odom1_rejection_threshold": 8.0,
        })
    else:
        p.update({"odom1": "/odometry/gps", "odom1_config": xy})
    return p


def localization_nodes(localization, x, y, yaw, stations_file, speed_in="speed_limit"):
    """RTK simulatoru + navsat_transform + ekf_global (+ hakem)."""
    sim = {"use_sim_time": True}
    datum = yaml.safe_load(open(stations_file))["datum"]
    navsat = {
        "frequency": 10.0, "delay": 1.0, "magnetic_declination_radians": 0.0, "yaw_offset": 0.0,
        "zero_altitude": True, "broadcast_cartesian_transform": False, "publish_filtered_gps": False,
        "use_odometry_yaw": False, "wait_for_datum": True,
        "datum": [float(datum["lat"]), float(datum["lon"]), 0.0],
    }
    nodes = [
        # RTK modeli gercek konumu olcer (teker odometrisi kayar)
        Node(package="movera_gnss", executable="rtk_simulator", name="rtk_simulator", output="screen",
             parameters=[sim, {"stations_file": stations_file, "frame_id": "base_footprint", "seed": 7}],
             remappings=[("odom", "ground_truth/odom")]),
        Node(package="robot_localization", executable="navsat_transform_node", name="navsat_transform",
             output="screen", parameters=[sim, navsat],
             remappings=[("imu", "imu/data"), ("gps/fix", "gnss/fix"), ("odometry/filtered", GLOBAL)]),
        Node(package="robot_localization", executable="ekf_node", name="ekf_global", output="screen",
             parameters=[sim, ekf_global_params(x, y, yaw, localization)],
             # set_pose yerel EKF ile ayni adi paylasmasin (bekci sadece haritadakini sifirlar)
             remappings=[("odometry/filtered", GLOBAL), ("set_pose", "ekf_global/set_pose")]),
    ]
    if localization == "hybrid":
        nodes.append(Node(package="movera_localization", executable="localization_arbiter",
                          name="localization_arbiter", output="screen",
                          parameters=[sim, {"stations_file": stations_file}],
                          remappings=[("odometry/filtered", GLOBAL), ("speed_limit", speed_in)]))
    return nodes


def monitor_node(monitor_csv):
    """Gercek konuma gore konum hatasi (her modda): CSV + /localization/error."""
    return Node(package="movera_localization", executable="localization_monitor",
                name="localization_monitor", output="screen",
                parameters=[{"use_sim_time": True, "base_frame": "base_footprint", "csv": monitor_csv}],
                remappings=[("odom", "wheel/odom")])


def guard_node(localization, pose_file):
    """Konum bekcisi: tarama-harita eslesmesi, kayipta durdurma ve yeniden konumlama."""
    return Node(package="movera_localization", executable="localization_guard", name="localization_guard",
                output="screen",
                parameters=[{"use_sim_time": True, "base_frame": "base_footprint", "pose_file": pose_file,
                             "set_pose_topic": "ekf_global/set_pose" if localization == "hybrid" else ""}],
                remappings=[("odom", "odometry/filtered")])


def cart_config():
    with open(os.path.join(get_package_share_directory("movera_description"), "config", "cart",
                           "movera_cart.yaml")) as f:
        return yaml.safe_load(f)


def mux_node(require_localization, estop_topic, restart_topic):
    """Tek cmd_vel: acil durdurma > manuel (teleop) > gorev manevrasi (dock) > Nav2 (auto)."""
    drive = cart_config()["drive"]
    return Node(package="movera_tasks", executable="command_mux", name="command_mux", output="screen",
                parameters=[{"use_sim_time": True, "require_localization": require_localization,
                             "estop_topic": estop_topic, "restart_topic": restart_topic,
                             "max_linear_x": float(drive["max_vx"]), "max_linear_y": float(drive["max_vy"]),
                             "max_angular": float(drive["max_wz"])}])


def keepout_params_file():
    """Iki maliyet haritasina KeepoutFilter ekleyen gecici parametre dosyasi."""
    def filt():     # her harita icin ayri sozluk: yaml takma ad (alias) uretmesin, rcl okuyamiyor
        return {"filters": ["keepout_filter"],
                "keepout_filter": {"plugin": "nav2_costmap_2d::KeepoutFilter", "enabled": True,
                                   "filter_info_topic": "/keepout_filter_info"}}
    data = {c: {c: {"ros__parameters": filt()}} for c in ("local_costmap", "global_costmap")}
    f = tempfile.NamedTemporaryFile("w", prefix="movera_keepout_", suffix=".yaml", delete=False)
    yaml.safe_dump(data, f)
    f.close()
    return f.name


def zone_nodes(zones_file, speed_out):
    from movera_tasks.robot_profile import cart_agent_params, swept_radius
    sim = {"use_sim_time": True}
    cart = cart_agent_params(cart_config())
    return [
        Node(package="movera_mapping", executable="zone_server", name="zone_server", output="screen",
             parameters=[sim, {"zones_file": zones_file, "speed_in_topic": "speed_limit",
                               "speed_out_topic": speed_out,
                               "keepout_margin": swept_radius(cart["footprint_empty"]),
                               "keepout_margin_loaded": swept_radius(cart["footprint_loaded"])}]),
        Node(package="movera_tasks", executable="stuck_monitor", name="stuck_monitor", output="screen",
             parameters=[sim]),
    ]


def setup(context):
    arg = lambda n: LaunchConfiguration(n).perform(context)  # noqa: E731
    map_yaml = os.path.expanduser(arg("map"))
    localization = arg("localization")
    if localization not in ("amcl", "hybrid", "gnss"):
        raise RuntimeError(f"localization: amcl | hybrid | gnss, gelen: {localization}")
    x, y, yaw = float(arg("x")), float(arg("y")), float(arg("yaw"))
    base = os.path.join(get_package_share_directory("nav2_bringup"), "params", "nav2_params.yaml")
    over = os.path.join(get_package_share_directory("movera_navigation"), "config", "cart_nav2_overrides.yaml")
    params = [base, over, {"use_sim_time": True}]
    extra_file = os.path.expanduser(arg("params_extra"))
    if extra_file:
        if not os.path.isfile(extra_file):
            raise RuntimeError(f"params_extra bulunamadi: {extra_file}")
        params.append(extra_file)      # saha ozel Nav2 ayarlari, ortak ayarlarin ustune
    to_nav = [("cmd_vel", "cmd_vel_nav")]
    nav_nodes = ["controller_server", "planner_server", "behavior_server", "bt_navigator", "velocity_smoother"]
    safety = arg("safety").lower() == "true"
    use_mux = arg("cmd_mux").lower() == "true"
    use_guard = use_mux and arg("guard").lower() == "true" and localization in ("amcl", "hybrid")
    out = "cmd_vel_auto" if use_mux else "cmd_vel"     # Nav2 zincirinin son cikisi
    use_zones = use_mux and arg("zones").lower() == "true"
    if use_zones:
        params.append(keepout_params_file())
    if safety:
        nav_nodes.append("collision_monitor")

    def node(pkg, exe, name, remap=(), extra=None):
        return Node(package=pkg, executable=exe, name=name, output="screen",
                    parameters=params + ([extra] if extra else []), remappings=list(remap))

    amcl = {"initial_pose": {"x": x, "y": y, "z": 0.0, "yaw": yaw}}
    controller = {}
    if localization == "hybrid":
        amcl["tf_broadcast"] = False                       # map -> odom'u ekf_global yayinlar
        controller["speed_limit_topic"] = "speed_limit_effective"   # hakem: konum guveni -> hiz
    elif use_zones:
        controller["speed_limit_topic"] = "speed_limit_effective"   # zone_server: gorev + bolge
    actions = [node("nav2_map_server", "map_server", "map_server", extra={"yaml_filename": map_yaml})]
    loc_nodes = ["map_server"]
    if localization in ("amcl", "hybrid"):
        actions.append(node("nav2_amcl", "amcl", "amcl", extra=amcl))
        loc_nodes.append("amcl")
    if localization in ("hybrid", "gnss"):
        if not arg("stations_file"):
            raise RuntimeError(f"localization:={localization} icin stations_file gerekli")
        actions += localization_nodes(localization, x, y, yaw, arg("stations_file"),
                                      speed_in="speed_limit_zoned" if use_zones else "speed_limit")
    if arg("monitor_csv"):
        actions.append(monitor_node(os.path.expanduser(arg("monitor_csv"))))
    actions += [
        node("nav2_controller", "controller_server", "controller_server", to_nav, extra=controller or None),
        node("nav2_planner", "planner_server", "planner_server"),
        node("nav2_behaviors", "behavior_server", "behavior_server", to_nav),
        node("nav2_bt_navigator", "bt_navigator", "bt_navigator"),
        node("nav2_velocity_smoother", "velocity_smoother", "velocity_smoother",
             [("cmd_vel", "cmd_vel_nav")] + ([] if safety else [("cmd_vel_smoothed", out)])),
        *([node("nav2_collision_monitor", "collision_monitor", "collision_monitor",
                [] if out == "cmd_vel" else [("cmd_vel", out)])] if safety else []),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="lifecycle_manager_localization",
             output="screen", parameters=[{"use_sim_time": True, "autostart": True, "node_names": loc_nodes}]),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="lifecycle_manager_navigation",
             output="screen", parameters=[{"use_sim_time": True, "autostart": True, "node_names": nav_nodes}]),
    ]
    if use_mux:
        actions.append(mux_node(use_guard, arg("estop_topic"), arg("restart_topic")))
    if use_guard:
        actions.append(guard_node(localization, os.path.expanduser(arg("pose_file"))))
    if use_zones:
        actions += zone_nodes(os.path.expanduser(arg("zones_file")),
                              "speed_limit_zoned" if localization == "hybrid" else "speed_limit_effective")
    return actions


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("map", description="harita yaml"),
        DeclareLaunchArgument("params_extra", default_value="",
                              description="saha ozel Nav2 parametre yaml'i (bos = yok), ortak ayarlarin ustune"),
        DeclareLaunchArgument("localization", default_value="amcl", description="amcl | hybrid | gnss"),
        DeclareLaunchArgument("x", default_value="0.0", description="baslangic pozu, map cercevesinde"),
        DeclareLaunchArgument("y", default_value="0.0"),
        DeclareLaunchArgument("yaw", default_value="0.0"),
        DeclareLaunchArgument("stations_file", default_value="",
                              description="hybrid/gnss: datum, gnss_zones, localization_zones"),
        DeclareLaunchArgument("safety", default_value="true",
                              description="collision_monitor: smoother ile cmd_vel arasinda son guvenlik kontrolu"),
        DeclareLaunchArgument("monitor_csv", default_value="",
                              description="konum hatasi CSV, gercek konuma gore (bos = izleyici calismaz)"),
        DeclareLaunchArgument("cmd_mux", default_value="true",
                              description="hareket komutu secici (estop / manuel / dock / Nav2 -> cmd_vel)"),
        DeclareLaunchArgument("guard", default_value="true",
                              description="konum bekcisi (amcl, hybrid): kayipta dur + yeniden konumla"),
        DeclareLaunchArgument("estop_topic", default_value="estop", description="acil durdurma (Bool, latched)"),
        DeclareLaunchArgument("restart_topic", default_value="motion_restart",
                              description="acil durdurma sonrasi yeniden baslatma izni (Empty)"),
        DeclareLaunchArgument("pose_file", default_value="", description="son saglam poz dosyasi (bos = yok)"),
        DeclareLaunchArgument("zones", default_value="true",
                              description="bolge sunucusu (yasak bolge, hiz bolgesi) + takilma izleyici"),
        DeclareLaunchArgument("zones_file", default_value="", description="saha bolgeleri yaml (bos = bolge yok)"),
        OpaqueFunction(function=setup),
    ])
