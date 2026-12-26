"""Tek bir robot icin (namespace'li) LiDAR filtresi + AMCL + Nav2.

  ros2 launch movera_navigation robot_navigation.launch.py ns:=robot1 x:=0.5 y:=1.5

Neden nav2_bringup kullanmiyoruz?
  nav2_bringup her robot icin /tf'yi /robotX/tf'ye yeniden adlandiriyor; yani
  her robotun ayri bir TF agaci oluyor. Biz tum robotlari TEK /tf agacinda,
  onekli frame'lerle (robot1/base_footprint, robot2/base_footprint) tutuyoruz.
  Boylece tek RViz ve tek operator paneli butun filoyu ayni haritada gorur.

Konum bulma iki sekilde olabilir:
  localization:=amcl   Kapali alan (fabrika). LiDAR + kayitli harita + AMCL.
  localization:=gnss   Acik alan (liman). RTK-GNSS + IMU + odometri ->
                       navsat_transform_node + ekf_node (robot_localization).
  localization:=ardupilot  Konumu Pixhawk EKF3 verir (movera_autopilot,
                       map -> odom TF). Burada sadece RTK kalite modeli calisir.
  localization:=hybrid Kapali + acik alan (karma saha). AMCL (TF yayinlamaz) ve RTK
                       ikisi birden calisir; movera_localization hakemi her olcumu
                       bolgeye, RTK moduna ve tutarliliga gore suzup tek EKF'ye verir
                       (map -> odom TF EKF'den). Konum guveni dusunce hiz kisilir.
                       Bkz. docs/HYBRID_LOCALIZATION.md
LiDAR duzeni:
  lidar_layout:=front_rear   On + arka LiDAR, laser_filters ile filtrelenir.
  lidar_layout:=corners      4 kose LiDAR, scan_merger ile tek taramada birlesir.

Tek robot icin yazilmis config/nav2_params.yaml burada sablon olarak okunur,
frame ve topic adlari robotun onekiyle yeniden yazilir ve gecici bir dosyaya
kaydedilir.

Robot profili (profile:=small | port_large) footprint'leri, LiDAR kutularini ve
hiz sinirlarini belirler. nav2_overrides:=... ile senaryoya ozel bir dosya
(ornek config/port_nav2_overrides.yaml) sablonun ustune derin birlestirilir.
"""

import copy
import math
import os
import tempfile

import yaml
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from movera_tasks.robot_profile import derive, load_profile, polygon

FRAME_KEYS = ("frame", "frame_id", "base_frame", "robot_base_frame", "global_frame",
              "odom_frame_id", "base_frame_id", "box_frame")
ROBOT_FRAMES = ("odom", "base_footprint", "base_link")

# Hibrit mod AMCL ayari. Sablondaki (Nav2 varsayilanina yakin) tarama modeli kayan
# odometriyle ~15 cm belirsiz kaliyordu (sigma_hit 0.2, z_rand 0.5). Gercek LiDAR + kayan
# teker odometrisinde daha sivri bir likelihood_field ve daha sik guncelleme. Fabrika/depo
# modlari sablondaki degerlerle aynen kalir.
HYBRID_AMCL = {
    "tf_broadcast": False,           # map -> odom'u EKF yayinlar
    "sigma_hit": 0.08, "z_hit": 0.9, "z_rand": 0.1,
    "laser_likelihood_max_dist": 1.0, "max_beams": 120,
    "alpha1": 0.15, "alpha2": 0.15, "alpha3": 0.15, "alpha4": 0.15,
    "update_min_d": 0.10, "update_min_a": 0.10,
}

NAV_NODES = ["controller_server", "smoother_server", "planner_server", "behavior_server",
             "bt_navigator", "waypoint_follower", "velocity_smoother"]


def prefix_frames(obj, ns):
    """Robot frame'lerini ve /scan topic'ini ns ile onekler (ozyinelemeli)."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if isinstance(v, str) and (k in FRAME_KEYS or k.endswith("_frame")) and v in ROBOT_FRAMES:
                out[k] = f"{ns}/{v}"
            elif k == "topic" and v in ("/scan", "/scan_rear"):
                out[k] = f"/{ns}{v}"
            else:
                out[k] = prefix_frames(v, ns)
        return out
    if isinstance(obj, list):
        return [prefix_frames(v, ns) for v in obj]
    return obj


def deep_merge(base, over):
    """over'daki anahtarlar base'i ezer (sozlukler ozyinelemeli birlesir)."""
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            deep_merge(base[k], v)
        else:
            base[k] = v
    return base


def replace_value(obj, old, new):
    if isinstance(obj, dict):
        return {k: replace_value(v, old, new) for k, v in obj.items()}
    if isinstance(obj, list):
        return [replace_value(v, old, new) for v in obj]
    return new if obj == old else obj


def apply_profile(params, profile, layout, scenario_tuned):
    """Profilden footprint, hiz ve (senaryo override'i varsa) inflation."""
    d = derive(profile, layout)
    lim = profile["limits"]
    fp = polygon(d["footprint_empty"])
    for cm in ("local_costmap", "global_costmap"):
        cp = params[cm][cm]["ros__parameters"]
        cp["footprint"] = fp
        if scenario_tuned:
            # Yuklu robotun ic yaricapi + pay: yuklu donerken de engelden uzak kalir
            ld = d["footprint_loaded"]
            cp["inflation_layer"]["inflation_radius"] = round(
                ld[1] + (0.35 if cm == "local_costmap" else 0.55), 2)
    rpp = params["controller_server"]["ros__parameters"]["FollowPath"]
    rpp["desired_linear_vel"] = lim["v_max"]
    rpp["rotate_to_heading_angular_vel"] = lim["spin_vel"]
    rpp["max_angular_accel"] = lim["w_dec"]
    vs = params["velocity_smoother"]["ros__parameters"]
    vs["max_velocity"] = [lim["v_max"], 0.0, lim["w_max"]]
    vs["min_velocity"] = [-lim["v_reverse"], 0.0, -lim["w_max"]]
    vs["max_accel"] = [lim["acc"], 0.0, lim["w_acc"]]
    vs["max_decel"] = [-lim["dec"], 0.0, -lim["w_dec"]]
    bs = params["behavior_server"]["ros__parameters"]
    bs["max_rotational_vel"] = lim["spin_vel"]
    bs["rotational_acc_lim"] = lim["w_dec"]
    return d


def collision_monitor_params(cm, profile, d, ns):
    """Profilden collision_monitor cokgenleri. Yavaslama bolgesi: yuklu izdusumun
    onunde, tam hizda ~0.8 s yol kadar. Durma: dinamik footprint (bos/yuklu)
    ile carpismaya time_before_collision kala (hiza gore kendiliginden uzar)."""
    p = copy.deepcopy(cm)["ros__parameters"]
    ld = d["footprint_loaded"]
    front = round(ld[0] + 0.8 * profile["limits"]["v_max"], 2)
    half = round(ld[1] + 0.15, 2)
    # Durma bolgesi kisa: bos govde onu + 0.30 m. Hazirlik noktasinda palet ucu
    # predock - ray_ucu mesafesinde (buyuk profil 1.55 m); daha uzun bir durma
    # cokgeni yerinde donmeyi bile engelliyordu (olculdu). Yuklu durumda durmayi
    # dinamik footprint'li FootprintApproach saglar.
    fe = d["footprint_empty"]
    stop_front = round(fe[0] + 0.30, 2)
    stop_half = round(fe[1] + 0.10, 2)
    p["base_frame_id"], p["odom_frame_id"] = f"{ns}/base_footprint", f"{ns}/odom"
    p["cmd_vel_in_topic"], p["cmd_vel_out_topic"] = "cmd_vel_smoothed", "cmd_vel"
    # Jazzy: cokgen noktalari footprint gibi metin "[[x, y], ...]"
    p["SlowdownZone"]["points"] = f"[[0.3, {half}], [{front}, {half}], [{front}, {-half}], [0.3, {-half}]]"
    p["StopZone"]["points"] = (f"[[0.3, {stop_half}], [{stop_front}, {stop_half}], "
                               f"[{stop_front}, {-stop_half}], [0.3, {-stop_half}]]")
    p["FootprintApproach"]["footprint_topic"] = f"/{ns}/local_costmap/published_footprint"
    p["scan"]["topic"] = f"/{ns}/scan"
    return {"ros__parameters": p}


def namespace_keys(params, ns):
    """'amcl:' -> '/robot1/amcl:', 'local_costmap: local_costmap:' -> '/robot1/local_costmap/local_costmap:'"""
    out = {}
    for k, v in params.items():
        if isinstance(v, dict) and "ros__parameters" in v:
            out[f"/{ns}/{k}"] = v
        elif isinstance(v, dict):
            for k2, v2 in v.items():
                out[f"/{ns}/{k}/{k2}"] = v2
    return out


def write_tmp(data, name):
    fd, path = tempfile.mkstemp(prefix=f"{name}_", suffix=".yaml")
    with os.fdopen(fd, "w") as f:
        yaml.safe_dump(data, f, sort_keys=False)
    return path


def setup(context):
    ns = LaunchConfiguration("ns").perform(context)
    x = float(LaunchConfiguration("x").perform(context))
    y = float(LaunchConfiguration("y").perform(context))
    yaw = float(LaunchConfiguration("yaw").perform(context))
    map_yaml = LaunchConfiguration("map").perform(context)
    template = LaunchConfiguration("nav2_params_file").perform(context)
    localization = LaunchConfiguration("localization").perform(context)
    layout = LaunchConfiguration("lidar_layout").perform(context)
    stations_file = LaunchConfiguration("stations_file").perform(context)
    overrides = LaunchConfiguration("nav2_overrides").perform(context)
    profile = load_profile(LaunchConfiguration("profile").perform(context))
    extensions = LaunchConfiguration("extensions").perform(context).lower() == "true"
    odom_source = LaunchConfiguration("odom_source").perform(context)
    monitor_csv = LaunchConfiguration("monitor_csv").perform(context)
    share = get_package_share_directory("movera_navigation")

    params = yaml.safe_load(open(template))
    cm_params = None
    if overrides:
        ov = yaml.safe_load(open(overrides))
        gfilters = ov.pop("global_costmap_filters", None)
        cm_params = ov.pop("collision_monitor", None)
        deep_merge(params, ov)
        if gfilters:
            gp = params["global_costmap"]["global_costmap"]["ros__parameters"]
            gp.update(copy.deepcopy(gfilters))
            gp["speed_filter"]["speed_limit_topic"] = f"/{ns}/speed_limit_zone"
            lp = params["local_costmap"]["local_costmap"]["ros__parameters"]
            lp["filters"] = ["keepout_filter"]
            lp["keepout_filter"] = copy.deepcopy(gfilters["keepout_filter"])
    keepout = LaunchConfiguration("keepout_info_topic").perform(context)
    if keepout:
        for cm in ("local_costmap", "global_costmap"):
            cp = params[cm][cm]["ros__parameters"]
            cp["filters"] = [*(cp.get("filters") or []), "keepout_filter"]
            cp["keepout_filter"] = {"plugin": "nav2_costmap_2d::KeepoutFilter", "enabled": True,
                                    "filter_info_topic": keepout}
    params.pop("map_saver", None)
    params = prefix_frames(params, ns)
    if extensions:
        params = replace_value(params, f"/{ns}/scan", f"/{ns}/scan_conditioned")
    p = params["amcl"]["ros__parameters"]
    p["initial_pose"] = {"x": x, "y": y, "z": 0.0, "yaw": yaw}
    params["map_server"]["ros__parameters"]["yaml_filename"] = map_yaml
    if layout == "corners":
        # 4 kose LiDAR tek /scan'de birlesiyor; arka LiDAR'li gozlem kaynagi yok.
        # Arka koseler de LiDAR tasidigi icin footprint arkada da uzar.
        for cm in ("local_costmap", "global_costmap"):
            cp = params[cm][cm]["ros__parameters"]
            cp["obstacle_layer"]["observation_sources"] = "scan"
            cp["obstacle_layer"].pop("scan_rear", None)
    derived = apply_profile(params, profile, layout, bool(overrides))
    if localization in ("gnss", "ardupilot"):
        params.pop("amcl", None)
    if localization == "hybrid":
        # map -> odom TF'ini EKF yayinlar; AMCL sadece olcum kaynagi (amcl_pose)
        params["amcl"]["ros__parameters"].update(HYBRID_AMCL)
        if layout == "front_rear":
            # AMCL on + arka taramayi 360 derece birlikte gorur: binadan cikarken on LiDAR
            # bos avluya bakar, arka LiDAR ise binanin duvarlarini gorur.
            params["amcl"]["ros__parameters"]["scan_topic"] = "amcl_scan/scan"
        # Hiz siniri: gorev (yuklu %60) ve konum guveni hakemde birlesir
        params["controller_server"]["ros__parameters"]["speed_limit_topic"] = "speed_limit_effective"
    nav_nodes = list(NAV_NODES)
    if cm_params is not None:
        params["collision_monitor"] = collision_monitor_params(cm_params, profile, derived, ns)
        if extensions:
            params["collision_monitor"]["ros__parameters"]["scan"]["topic"] = f"/{ns}/scan_conditioned"
        nav_nodes.append("collision_monitor")
    nav_file = write_tmp(namespace_keys(params, ns), f"nav2_{ns}")

    filt = yaml.safe_load(open(os.path.join(share, "config", "laser_filter.yaml")))
    lb = derived["load_box"]
    for node in filt.values():
        box = node["ros__parameters"]["filter1"]["params"]
        box["min_x"], box["max_x"], box["min_y"], box["max_y"] = lb
    filt = prefix_frames(copy.deepcopy(filt), ns)
    filt_file = write_tmp(namespace_keys(filt, ns), f"laser_filter_{ns}")

    common = {"use_sim_time": True}
    nodes = []
    if layout == "corners":
        nodes.append(Node(
            package="movera_tasks", executable="scan_merger", name="scan_merger", namespace=ns,
            output="screen", parameters=[common, {"base_frame": f"{ns}/base_footprint",
                                                  "self_box": derived["self_box"],
                                                  "pallet_box": derived["load_box"],
                                                  "range_max": float(profile["lidar"]["range_max"])}]))
    else:
        nodes += lidar_filter_nodes(ns, filt_file)
    if extensions:
        nodes += [
            Node(package="movera_extensions", executable="scan_conditioner",
                 name="scan_conditioner", namespace=ns, output="screen",
                 parameters=[common, {"input_topic": "scan", "output_topic": "scan_conditioned"}]),
            Node(package="movera_extensions", executable="lidar_odometry",
                 name="lidar_odometry", namespace=ns, output="screen",
                 parameters=[common, {"base_frame": f"{ns}/base_footprint"},
                             # Kose duzeninde tek ham LiDAR (tutarli zaman damgasi), govde+palet atilir
                             {"scan_topic": "scan_front_left_raw", "apply_weather": True, "step": 1,
                              "exclude_box": [float(v) for v in derived["load_box"]],
                              "sensor_pose": [float(derived["corner_x"]),
                                              float(profile["lidar"]["corner_y"]), math.pi / 4]}
                             if layout == "corners" else {}]),
        ]
    loc_nodes = ["map_server"]
    nodes.append(Node(package="nav2_map_server", executable="map_server", name="map_server",
                      namespace=ns, output="screen", parameters=[nav_file, common]))
    if localization == "gnss":
        nodes += gnss_nodes(ns, x, y, yaw, stations_file, extensions, odom_source)
    elif localization == "ardupilot":
        nodes += gnss_nodes(ns, x, y, yaw, stations_file)[:1]     # sadece rtk_simulator
    elif localization == "hybrid":
        if layout == "front_rear":
            # Alt ad alani: ciktilar /ns/amcl_scan/scan(_dock), girdiler mutlak (suzulmus taramalar)
            nodes.append(Node(
                package="movera_tasks", executable="scan_merger", name="scan_merger",
                namespace=f"{ns}/amcl_scan", output="screen",
                parameters=[common, {"inputs": [f"/{ns}/scan", f"/{ns}/scan_rear"],
                                     "base_frame": f"{ns}/base_footprint",
                                     "self_box": derived["self_box"], "pallet_box": derived["load_box"],
                                     "range_max": float(profile["lidar"]["range_max"])}]))
        loc_nodes.append("amcl")
        nodes.append(Node(package="nav2_amcl", executable="amcl", name="amcl",
                          namespace=ns, output="screen", parameters=[nav_file, common]))
        nodes += hybrid_nodes(ns, x, y, yaw, stations_file, odom_source, monitor_csv)
    else:
        loc_nodes.append("amcl")
        nodes.append(Node(package="nav2_amcl", executable="amcl", name="amcl",
                          namespace=ns, output="screen", parameters=[nav_file, common]))
    nodes.append(Node(package="nav2_lifecycle_manager", executable="lifecycle_manager",
                      name="lifecycle_manager_localization", namespace=ns, output="screen",
                      parameters=[common, {"autostart": True, "node_names": loc_nodes,
                                           "bond_timeout": 30.0}]))
    for name in NAV_NODES:
        pkg = {"controller_server": "nav2_controller", "smoother_server": "nav2_smoother",
               "planner_server": "nav2_planner", "behavior_server": "nav2_behaviors",
               "bt_navigator": "nav2_bt_navigator", "waypoint_follower": "nav2_waypoint_follower",
               "velocity_smoother": "nav2_velocity_smoother"}[name]
        remap = []
        if name == "controller_server":
            remap = [("cmd_vel", "cmd_vel_nav")]
        if name == "velocity_smoother":
            out = "cmd_vel_smoothed" if cm_params is not None else "cmd_vel"
            remap = [("cmd_vel", "cmd_vel_nav"), ("cmd_vel_smoothed", out)]
        nodes.append(Node(package=pkg, executable=name, name=name, namespace=ns, output="screen",
                          parameters=[nav_file, common], remappings=remap))
    if cm_params is not None:
        nodes.append(Node(package="nav2_collision_monitor", executable="collision_monitor",
                          name="collision_monitor", namespace=ns, output="screen",
                          parameters=[nav_file, common]))
    nodes.append(Node(package="nav2_lifecycle_manager", executable="lifecycle_manager",
                      name="lifecycle_manager_navigation", namespace=ns, output="screen",
                      parameters=[common, {"autostart": True, "node_names": nav_nodes,
                                   # Yogun CPU altinda acilista 4 s yetmiyor
                                   "bond_timeout": 30.0}]))
    return nodes


def lidar_filter_nodes(ns, filt_file):
    return [
        Node(package="laser_filters", executable="scan_to_scan_filter_chain",
             name="scan_to_scan_filter_chain", namespace=ns, output="screen",
             parameters=[filt_file], remappings=[("scan", "scan_raw"), ("scan_filtered", "scan")]),
        Node(package="laser_filters", executable="scan_to_scan_filter_chain",
             name="rear_scan_filter", namespace=ns, output="screen",
             parameters=[filt_file], remappings=[("scan", "scan_rear_raw"), ("scan_filtered", "scan_rear")]),
    ]


def ekf_map_params(ns, x, y, yaw):
    """map cercevesindeki EKF: tekerlek hizlari + IMU yonu + RTK konumu."""
    return {
        "frequency": 20.0, "two_d_mode": True, "publish_tf": True, "print_diagnostics": False,
        "map_frame": "map", "odom_frame": f"{ns}/odom", "base_link_frame": f"{ns}/base_footprint",
        "world_frame": "map", "transform_timeout": 0.1,
        # Tekerlek odometrisi: hizlar
        "odom0": f"/{ns}/odom",
        "odom0_config": [False, False, False, False, False, False,
                         True, True, False, False, False, True, False, False, False],
        # IMU: mutlak yon + donus hizi
        "imu0": f"/{ns}/imu/data",
        "imu0_config": [False, False, False, False, False, True,
                        False, False, False, False, False, True, False, False, False],
        "imu0_remove_gravitational_acceleration": True,
        # RTK konumu (navsat_transform_node ciktisi)
        "odom1": f"/{ns}/odometry/gps",
        "odom1_config": [True, True, False, False, False, False,
                         False, False, False, False, False, False, False, False, False],
        "initial_state": [x, y, 0.0, 0.0, 0.0, yaw, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    }


def gnss_nodes(ns, x, y, yaw, stations_file, extensions=False, odom_source="truth"):
    """RTK simulatoru + navsat_transform + EKF (map cercevesinde).

    odom_source=drift: odom kayan tekerlek odometrisi; RTK modeli gercek konumu
    ground_truth/odom'dan olcer."""
    datum = yaml.safe_load(open(stations_file))["datum"]
    common = {"use_sim_time": True}
    seed = sum(ord(c) for c in ns)
    ekf = ekf_map_params(ns, x, y, yaw)
    navsat = {
        "frequency": 10.0, "delay": 1.0, "magnetic_declination_radians": 0.0, "yaw_offset": 0.0,
        "zero_altitude": True, "broadcast_cartesian_transform": False, "publish_filtered_gps": False,
        "use_odometry_yaw": False, "wait_for_datum": True,
        "datum": [float(datum["lat"]), float(datum["lon"]), 0.0],
    }
    if extensions:
        # GNSS kesintisinde LiDAR scan matching (ICP) hiz kaynagi: vx, vy, wz. Konum GPS'ten,
        # kisa sureli hareket LiDAR'dan gelir; konservatif kovaryans kullanilir.
        ekf.update({
            "odom2": f"/{ns}/lidar/odometry",
            "odom2_config": [False, False, False, False, False, False,
                             True, True, False, False, False, True,
                             False, False, False],
            "odom2_differential": False,
        })
    return [
        Node(package="movera_gnss", executable="rtk_simulator", name="rtk_simulator",
             namespace=ns, output="screen",
             parameters=[common, {"stations_file": stations_file, "frame_id": f"{ns}/base_footprint",
                                  "seed": seed}],
             remappings=[("odom", "ground_truth/odom")] if odom_source == "drift" else []),
        Node(package="robot_localization", executable="navsat_transform_node", name="navsat_transform",
             namespace=ns, output="screen", parameters=[common, navsat],
             remappings=[("imu", "imu/data"), ("gps/fix", "gnss/fix")]),
        Node(package="robot_localization", executable="ekf_node", name="ekf_map",
             namespace=ns, output="screen", parameters=[common, ekf]),
    ]


def hybrid_nodes(ns, x, y, yaw, stations_file, odom_source="truth", monitor_csv=""):
    """RTK + navsat + hakem + EKF (AMCL ve RTK ayni EKF'de, hakemden suzulmus)."""
    common = {"use_sim_time": True}
    rtk, navsat, _ = gnss_nodes(ns, x, y, yaw, stations_file, odom_source=odom_source)
    ekf_params = ekf_map_params(ns, x, y, yaw)
    ekf_params.update({
        # RTK: hakemin suzdugu navsat ciktisi
        "odom1": f"/{ns}/localization/gnss_odom",
        # LiDAR + harita: hakemin suzdugu AMCL pozu (x, y, yaw)
        "pose0": f"/{ns}/localization/lidar_pose",
        "pose0_config": [True, True, False, False, False, True,
                         False, False, False, False, False, False, False, False, False],
        "pose0_differential": False,
        # Hakem zaten kapi uyguluyor; EKF'nin kendi Mahalanobis esigi sadece son emniyet
        "pose0_rejection_threshold": 8.0,
        "odom1_rejection_threshold": 8.0,
    })
    nodes = [
        rtk, navsat,
        Node(package="robot_localization", executable="ekf_node", name="ekf_map",
             namespace=ns, output="screen", parameters=[common, ekf_params]),
        Node(package="movera_localization", executable="localization_arbiter",
             name="localization_arbiter", namespace=ns, output="screen",
             parameters=[common, {"stations_file": stations_file}]),
    ]
    if odom_source == "drift":
        nodes.append(Node(package="movera_localization", executable="localization_monitor",
                          name="localization_monitor", namespace=ns, output="screen",
                          parameters=[common, {"base_frame": f"{ns}/base_footprint",
                                               "csv": monitor_csv}]))
    return nodes


def generate_launch_description():
    share = get_package_share_directory("movera_navigation")
    return LaunchDescription([
        DeclareLaunchArgument("ns", default_value="robot1"),
        DeclareLaunchArgument("x", default_value="0.0"),
        DeclareLaunchArgument("y", default_value="0.0"),
        DeclareLaunchArgument("yaw", default_value="0.0"),
        DeclareLaunchArgument("map", default_value=os.path.join(share, "maps", "factory.yaml")),
        DeclareLaunchArgument("nav2_params_file",
                              default_value=os.path.join(share, "config", "nav2_params.yaml")),
        DeclareLaunchArgument("localization", default_value="amcl",
                              description="amcl | gnss | ardupilot | hybrid"),
        DeclareLaunchArgument("odom_source", default_value="truth",
                              description="truth | drift (spawn_robot ile ayni olmali)"),
        DeclareLaunchArgument("monitor_csv", default_value="",
                              description="hybrid + drift: konum hatasi CSV yolu (bos = yazma)"),
        DeclareLaunchArgument("profile", default_value="small", description="small | port_large"),
        DeclareLaunchArgument("nav2_overrides", default_value="",
                              description="sablonun ustune birlestirilecek yaml (bos = yok)"),
        DeclareLaunchArgument("lidar_layout", default_value="front_rear", description="front_rear | corners"),
        DeclareLaunchArgument("stations_file", default_value=os.path.join(
            get_package_share_directory("movera_fleet_bridge"), "config", "port_stations.yaml")),
        DeclareLaunchArgument("keepout_info_topic", default_value="",
                              description="zone_server yasak bolge bilgisi (bos = yok)"),
        DeclareLaunchArgument("extensions", default_value="false",
                              description="Faz 5 hava filtresi ve LiDAR odometrisi"),
        OpaqueFunction(function=setup),
    ])
