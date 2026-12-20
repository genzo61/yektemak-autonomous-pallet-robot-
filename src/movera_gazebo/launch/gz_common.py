"""Gazebo Harmonic (gz sim) ortak launch parcalari.

  gz_world_actions(world, gui, clock_hz=0)
                                 -> gz sim + /clock + dunya servis koprusu
  gz_robot_actions(ns, ...)      -> robotu ekle + sensor koprusu

Dunya servisleri sabit ROS adlarina koprulenir (movera_fleet_bridge/gz_entities.py):
  /gz/set_pose, /gz/create, /gz/remove
"""

import os
import re

from ament_index_python.packages import get_package_share_directory
from launch.actions import ExecuteProcess, SetEnvironmentVariable
from launch_ros.actions import Node


def world_name(world_file):
    """SDF dosyasindaki <world name="..."> (gz servis adlari bunu icerir)."""
    with open(world_file, encoding="utf-8") as f:
        m = re.search(r'<world\s+name="([^"]+)"', f.read())
    return m.group(1) if m else "default"


def _prepend_env(name, *paths):
    old = os.environ.get(name, "")
    return SetEnvironmentVariable(name, os.pathsep.join([p for p in paths if p] + ([old] if old else [])))


def gz_world_actions(world, gui, clock_hz=0.0):
    """world: dunya dosyasinin tam yolu, gui: bool.

    clock_hz > 0: gz saati (her fizik adimi, 2 ms -> 500 Hz) /clock_raw'a koprulenir ve
    clock_throttle /clock'u bu hizda yayinlar. Saniyede 500 saat mesaji use_sim_time
    kullanan her rclpy dugumunu bogup mesaj dusurtuyordu. 0: eski davranis (dogrudan /clock).
    """
    clock_hz = float(clock_hz or 0.0)
    sim_share = get_package_share_directory("movera_gazebo")
    desc_share = get_package_share_directory("movera_description")
    plugins_lib = os.path.join(os.path.dirname(os.path.dirname(
        get_package_share_directory("movera_gazebo_plugins"))), "lib")
    w = world_name(world)

    env = [
        # model://movera_pallet ve package://movera_description/... cozumlemesi
        _prepend_env("GZ_SIM_RESOURCE_PATH", os.path.join(sim_share, "models"),
                     os.path.dirname(desc_share)),
        _prepend_env("GZ_SIM_SYSTEM_PLUGIN_PATH", plugins_lib),
        # Hibrit dizustu (PRIME on-demand): render NVIDIA'da
        SetEnvironmentVariable("__NV_PRIME_RENDER_OFFLOAD", "1"),
        SetEnvironmentVariable("__GLX_VENDOR_LIBRARY_NAME", "nvidia"),
        SetEnvironmentVariable("QT_QPA_PLATFORM", "xcb"),
    ]
    if not os.path.exists("/proc/driver/nvidia/version"):
        env = env[:2] + env[4:]

    # -r: hemen calistir. gui yoksa sunucu basliksiz ama sensorler icin GPU render (EGL).
    args = ["gz", "sim", "-r", "-v", "2"]
    if not gui:
        args += ["-s", "--headless-rendering"]
    gz = ExecuteProcess(cmd=args + [world], output="screen", name="gz_sim")

    bridge = Node(
        package="ros_gz_bridge", executable="parameter_bridge", name="gz_world_bridge",
        output="screen",
        arguments=[
            "/clock@rosgraph_msgs/msg/Clock[gz.msgs.Clock",
            f"/world/{w}/set_pose@ros_gz_interfaces/srv/SetEntityPose",
            f"/world/{w}/create@ros_gz_interfaces/srv/SpawnEntity",
            f"/world/{w}/remove@ros_gz_interfaces/srv/DeleteEntity",
        ],
        remappings=[
            (f"/world/{w}/set_pose", "/gz/set_pose"),
            (f"/world/{w}/create", "/gz/create"),
            (f"/world/{w}/remove", "/gz/remove"),
        ] + ([("/clock", "/clock_raw")] if clock_hz > 0 else []),
        # seyreltmede kopru kendi ciktisini (clock_raw) degil seyrek /clock'u dinler
        parameters=[{"use_sim_time": True}],
    )
    if clock_hz <= 0:
        return env + [gz, bridge]
    throttle = Node(
        package="movera_gazebo_plugins", executable="clock_throttle", name="clock_throttle",
        output="screen", parameters=[{"rate_hz": clock_hz, "use_sim_time": False}],
    )
    return env + [gz, bridge, throttle]


def gz_spawn_node(ns_topic, name, x, y, yaw, z="0.01", world=None):
    """robot_description konusundan robotu gz'ye ekler (cikinca biter).

    world: biliniyorsa dunya adi; verilmezse create /gazebo/worlds servisini sorar.
    """
    args = ["-topic", ns_topic, "-name", name,
            "-x", str(x), "-y", str(y), "-z", str(z), "-Y", str(yaw)]
    if world:
        args = ["-world", world] + args
    return Node(
        package="ros_gz_sim", executable="create", output="screen", name=f"spawn_{name}",
        arguments=args,
    )


def gz_sensor_bridge(ns, lidar_layout="front_rear", camera=False):
    """Robot sensorlerinin gz topiclerini ayni adla ROS a aktarir."""
    p = f"/{ns}" if ns else ""
    scans = (["scan_raw", "scan_rear_raw"] if lidar_layout == "front_rear" else
             [f"scan_{c}_raw" for c in ("front_left", "front_right", "rear_left", "rear_right")])
    args = [f"{p}/{s}@sensor_msgs/msg/LaserScan[gz.msgs.LaserScan" for s in scans]
    args.append(f"{p}/imu/data@sensor_msgs/msg/Imu[gz.msgs.IMU")
    if camera:
        args += [f"{p}/camera/image_raw@sensor_msgs/msg/Image[gz.msgs.Image",
                 f"{p}/camera/camera_info@sensor_msgs/msg/CameraInfo[gz.msgs.CameraInfo"]
    return Node(
        package="ros_gz_bridge", executable="parameter_bridge",
        name=f"{ns}_sensor_bridge" if ns else "sensor_bridge", output="screen",
        arguments=args, parameters=[{"use_sim_time": True}],
    )
