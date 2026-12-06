"""LIMAN DEMOSU: acik liman sahasi + 3 robot (4 kose LiDAR, RTK-GNSS) + filo + panel.

  pkill -9 -f 'gz sim'                # once eski Gazebo kalmasin
  ros2 launch movera_bringup port_demo.launch.py profile:=port_large
  Tarayicida: http://localhost:8080

  profile:=port_large  buyuk liman robotu + skid yuk (varsayilan small = eski demo)
  auto:=true           otomatik akis acilista acik (giris -> saha -> konteyner -> rihtim)
  gui:=false           Gazebo penceresi kapali (cok daha hafif)
  robots:=2            robot sayisi (1-3), bilgisayar zorlanirsa
  rmw:=fastrtps        DDS secimi (varsayilan cyclonedds, asagiya bakin)
  autopilot:=ardupilot her robotta Pixhawk = ArduPilot Rover SITL (EKF3 konum,
                       GUIDED hiz, geofence, failsafe). Kurulum: docs/ARDUPILOT_SITL.md
                       Varsayilan none = robot_localization (bugunku davranis).

DDS: varsayilan CycloneDDS. Fast DDS ile 3 robotta gzserver icindeki cmd_vel
aboneligi yuk altinda mesaj almayi birakti (robot son komutla surundu).
Ayni senaryo CycloneDDS ile sorunsuz. Ek olarak surus eklentisinde komut
bekcisi var (0.5 s komut yoksa dur). Komut satirindan izlerken ayni RMW'yi
kullanmak icin:  export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction,
                            SetEnvironmentVariable, TimerAction)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare
from movera_tasks.robot_profile import port_world_name

import yaml

# ad, renk, sarj istasyonu
ROBOTS = [("robot1", "Blue", "CH_1"), ("robot2", "Orange", "CH_2"), ("robot3", "Green", "CH_3")]


def include(pkg, name, args):
    return IncludeLaunchDescription(
        PythonLaunchDescriptionSource(PathJoinSubstitution([FindPackageShare(pkg), "launch", name])),
        launch_arguments=args.items())


def setup(context):
    n = max(1, min(3, int(LaunchConfiguration("robots").perform(context))))
    gui = LaunchConfiguration("gui").perform(context)
    auto = LaunchConfiguration("auto").perform(context)
    profile = LaunchConfiguration("profile").perform(context)
    ardupilot = LaunchConfiguration("autopilot").perform(context) == "ardupilot"
    extensions = LaunchConfiguration("extensions").perform(context)
    wname = port_world_name(profile)
    nav = get_package_share_directory("movera_navigation")
    world = os.path.join(get_package_share_directory("movera_gazebo"), "worlds", f"{wname}.world")
    stations = os.path.join(get_package_share_directory("movera_fleet_bridge"), "config", f"{wname}_stations.yaml")
    st = yaml.safe_load(open(stations))["stations"]
    overrides = os.path.join(nav, "config", "port_nav2_overrides.yaml")
    actions = [include("movera_gazebo", "factory.launch.py", {"gui": gui, "world": world})]
    # Tum robotlar ayni liman maskelerini kullanir; bir kez baslatmak yeterli.
    actions.append(TimerAction(period=5.0, actions=[include(
        "movera_navigation", "port_filters.launch.py",
        {"keepout_mask": os.path.join(nav, "maps", "port_keepout.yaml"),
         "speed_mask": os.path.join(nav, "maps", f"{wname}_speed.yaml")})]))
    for i, (ns, color, home) in enumerate(ROBOTS[:n]):
        h = st[home]
        pose = {"x": str(h["x"]), "y": str(h["y"]), "yaw": str(h["yaw"])}
        actions.append(TimerAction(period=8.0 + 12.0 * i, actions=[include(
            "movera_gazebo", "spawn_robot.launch.py",
            {"ns": ns, "color": color, "lidar_layout": "corners", "profile": profile,
             "drive_topic": "sitl_cmd_vel" if ardupilot else "cmd_vel",
             "camera": extensions, **pose})]))
        if ardupilot:
            # SITL + MAVROS + kopru; Nav2'den once hazir olsun (EKF hizalanmasi)
            actions.append(TimerAction(period=20.0 + 12.0 * i, actions=[include(
                "movera_autopilot", "autopilot.launch.py",
                {"ns": ns, "instance": str(i), "profile": profile, "stations_file": stations})]))
        actions.append(TimerAction(period=45.0 + 5.0 * i, actions=[include(
            "movera_navigation", "robot_navigation.launch.py",
            {"ns": ns, **pose, "localization": "ardupilot" if ardupilot else "gnss",
             "lidar_layout": "corners", "profile": profile,
             "extensions": extensions,
             "nav2_overrides": overrides,
             "map": os.path.join(nav, "maps", "port.yaml"), "stations_file": stations})]))
    actions.append(TimerAction(period=70.0, actions=[include(
        "movera_fleet_bridge", "fleet.launch.py",
        {"scenario": "port", "auto": auto, "robots": str(n), "profile": profile,
         # docker: filo backend'i ayri konteynerde (external_fleet:=true fleet_url:=ws://fleet:8091)
         **{k: LaunchConfiguration(k).perform(context)
            for k in ("external_fleet", "fleet_url", "bridge_token", "fresh_db")}})]))
    if extensions.lower() == "true":
        actions.append(TimerAction(period=72.0, actions=[include(
            "movera_extensions", "extensions.launch.py",
            {"actors": LaunchConfiguration("actors").perform(context),
             "record": LaunchConfiguration("record").perform(context)})]))
    return actions


def rmw_env(context):
    rmw = LaunchConfiguration("rmw").perform(context)
    actions = [SetEnvironmentVariable("RMW_IMPLEMENTATION", f"rmw_{rmw}_cpp"),
               # numpy kullanan Python dugumleri (scan_merger, lidar_odometry...): OpenBLAS is
               # parcaciklari yuk altinda donerek bekleyip CPU yiyordu.
               SetEnvironmentVariable("OPENBLAS_NUM_THREADS", "1"),
               SetEnvironmentVariable("OMP_NUM_THREADS", "1")]
    if rmw == "cyclonedds":
        # CycloneDDS'in varsayilan otomatik participant araligi (0..9), Nav2'nin
        # ayri process'leri nedeniyle tek robotta bile doluyor. Uc robot + panel
        # yaklasik 60 participant acar; araligi tum filo icin yeterli tut.
        actions.append(SetEnvironmentVariable(
            "CYCLONEDDS_URI",
            "<CycloneDDS><Domain>"
            # Tek makine: loopback + unicast. LAN multicast ile her surec her paketle
            # uyaniyordu (3 robotta 28+ recvMC is parcacigi, RTF 0.1-0.2).
            "<General><Interfaces><NetworkInterface address=\"127.0.0.1\"/></Interfaces>"
            "<AllowMulticast>false</AllowMulticast></General>"
            "<Discovery><ParticipantIndex>auto</ParticipantIndex>"
            "<MaxAutoParticipantIndex>120</MaxAutoParticipantIndex>"
            "<Peers><Peer address=\"localhost\"/></Peers></Discovery>"
            "</Domain></CycloneDDS>"))
    return actions


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("gui", default_value="true"),
        DeclareLaunchArgument("auto", default_value="false"),
        DeclareLaunchArgument("robots", default_value="3"),
        DeclareLaunchArgument("profile", default_value="small", description="small | port_large"),
        DeclareLaunchArgument("rmw", default_value="cyclonedds", description="cyclonedds | fastrtps"),
        DeclareLaunchArgument("autopilot", default_value="none", description="none | ardupilot"),
        DeclareLaunchArgument("extensions", default_value="true",
                              description="Faz 5 aktor, algi, API, metrik ve LiDAR yedegi"),
        DeclareLaunchArgument("actors", default_value="true"),
        DeclareLaunchArgument("record", default_value="false", description="Secili topicleri rosbag'e kaydet"),
        DeclareLaunchArgument("external_fleet", default_value="false",
                              description="Filo backend'i baska yerde calisiyor (docker compose)"),
        DeclareLaunchArgument("fleet_url", default_value="", description="external_fleet icin ws://host:8091"),
        DeclareLaunchArgument("bridge_token", default_value=""),
        DeclareLaunchArgument("fresh_db", default_value="false",
                              description="Filo kalici verisini sifirla (temiz demo)"),
        OpaqueFunction(function=rmw_env),
        OpaqueFunction(function=setup),
    ])
