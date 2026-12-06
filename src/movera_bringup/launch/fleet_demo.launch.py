"""TAM DEMO: fabrika + 2 robot + Nav2 + filo yoneticisi + operator paneli.

  ros2 launch movera_bringup fleet_demo.launch.py
  Tarayicida: http://localhost:8080

  auto:=true    otomatik uretim acilista acik
  gui:=false    Gazebo penceresi kapali (daha hafif)
  rviz:=false   RViz kapali (panel zaten haritayi gosteriyor)
"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, SetEnvironmentVariable, TimerAction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare


def include(pkg, name, args):
    return IncludeLaunchDescription(
        PythonLaunchDescriptionSource(PathJoinSubstitution([FindPackageShare(pkg), "launch", name])),
        launch_arguments=args.items())


def generate_launch_description():
    gui, rviz, auto = (LaunchConfiguration(k) for k in ("gui", "rviz", "auto"))
    return LaunchDescription([
        DeclareLaunchArgument("gui", default_value="true"),
        # CycloneDDS: Fast DDS yuk altinda gzserver aboneliklerinde mesaj kaybetti (port_demo notu)
        SetEnvironmentVariable("RMW_IMPLEMENTATION", "rmw_cyclonedds_cpp"),
        # numpy kullanan Python dugumleri (scan_merger, lidar_odometry...): OpenBLAS is
        # parcaciklari yuk altinda donerek bekleyip CPU yiyordu.
        SetEnvironmentVariable("OPENBLAS_NUM_THREADS", "1"),
        SetEnvironmentVariable("OMP_NUM_THREADS", "1"),
        # Nav2 dugumleri ayri process: varsayilan 10 otomatik participant yetmez.
        SetEnvironmentVariable(
            "CYCLONEDDS_URI",
            "<CycloneDDS><Domain>"
            # Tek makine: loopback + unicast. LAN multicast ile her surec her paketle
            # uyaniyordu (3 robotta 28+ recvMC is parcacigi, RTF 0.1-0.2).
            "<General><Interfaces><NetworkInterface address=\"127.0.0.1\"/></Interfaces>"
            "<AllowMulticast>false</AllowMulticast></General>"
            "<Discovery><ParticipantIndex>auto</ParticipantIndex>"
            "<MaxAutoParticipantIndex>120</MaxAutoParticipantIndex>"
            "<Peers><Peer address=\"localhost\"/></Peers></Discovery>"
            "</Domain></CycloneDDS>"),
        DeclareLaunchArgument("rviz", default_value="false"),
        DeclareLaunchArgument("auto", default_value="false"),
        include("movera_bringup", "fleet_sim.launch.py", {"gui": gui, "rviz": rviz}),
        # Nav2 yiginlari ayaga kalksin, sonra filo (ajanlar Nav2'yi kendileri de bekler)
        TimerAction(period=50.0, actions=[include("movera_fleet_bridge", "fleet.launch.py", {"auto": auto, "profile": "small"})]),
    ])
