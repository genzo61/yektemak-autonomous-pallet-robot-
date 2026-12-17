"""MOVERA Cart icin Nav2: harita + konumlama + MPPI (Omni).

  ros2 launch movera_navigation cart_navigation.launch.py map:=/yol/slam_map_nav.yaml
  ros2 launch movera_navigation cart_navigation.launch.py map:=... localization:=hybrid \
      stations_file:=.../stations.yaml x:=3.5 y:=0 yaw:=0

Robot ve sensor zinciri (yerel EKF: odom -> base_footprint, birlesik /scan) ayri baslatilir:
movera_gazebo/spawn_cart.launch.py. Parametreler: nav2_bringup varsayilanlari +
config/cart_nav2_overrides.yaml. Hiz zinciri: controller/behavior -> cmd_vel_nav ->
velocity_smoother -> cmd_vel_smoothed -> collision_monitor -> cmd_vel (safety:=true, varsayilan).
safety:=false ile monitor calismaz, smoother dogrudan cmd_vel'e yazar (onceki davranis).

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


def localization_nodes(localization, x, y, yaw, stations_file):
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
             remappings=[("odometry/filtered", GLOBAL)]),
    ]
    if localization == "hybrid":
        nodes.append(Node(package="movera_localization", executable="localization_arbiter",
                          name="localization_arbiter", output="screen",
                          parameters=[sim, {"stations_file": stations_file}],
                          remappings=[("odometry/filtered", GLOBAL)]))
    return nodes


def monitor_node(monitor_csv):
    """Gercek konuma gore konum hatasi (her modda): CSV + /localization/error."""
    return Node(package="movera_localization", executable="localization_monitor",
                name="localization_monitor", output="screen",
                parameters=[{"use_sim_time": True, "base_frame": "base_footprint", "csv": monitor_csv}],
                remappings=[("odom", "wheel/odom")])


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
    to_nav = [("cmd_vel", "cmd_vel_nav")]
    nav_nodes = ["controller_server", "planner_server", "behavior_server", "bt_navigator", "velocity_smoother"]
    safety = arg("safety").lower() == "true"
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
    actions = [node("nav2_map_server", "map_server", "map_server", extra={"yaml_filename": map_yaml})]
    loc_nodes = ["map_server"]
    if localization in ("amcl", "hybrid"):
        actions.append(node("nav2_amcl", "amcl", "amcl", extra=amcl))
        loc_nodes.append("amcl")
    if localization in ("hybrid", "gnss"):
        if not arg("stations_file"):
            raise RuntimeError(f"localization:={localization} icin stations_file gerekli")
        actions += localization_nodes(localization, x, y, yaw, arg("stations_file"))
    if arg("monitor_csv"):
        actions.append(monitor_node(os.path.expanduser(arg("monitor_csv"))))
    actions += [
        node("nav2_controller", "controller_server", "controller_server", to_nav, extra=controller or None),
        node("nav2_planner", "planner_server", "planner_server"),
        node("nav2_behaviors", "behavior_server", "behavior_server", to_nav),
        node("nav2_bt_navigator", "bt_navigator", "bt_navigator"),
        node("nav2_velocity_smoother", "velocity_smoother", "velocity_smoother",
             [("cmd_vel", "cmd_vel_nav")] + ([] if safety else [("cmd_vel_smoothed", "cmd_vel")])),
        *([node("nav2_collision_monitor", "collision_monitor", "collision_monitor")] if safety else []),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="lifecycle_manager_localization",
             output="screen", parameters=[{"use_sim_time": True, "autostart": True, "node_names": loc_nodes}]),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="lifecycle_manager_navigation",
             output="screen", parameters=[{"use_sim_time": True, "autostart": True, "node_names": nav_nodes}]),
    ]
    return actions


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("map", description="harita yaml"),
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
        OpaqueFunction(function=setup),
    ])
