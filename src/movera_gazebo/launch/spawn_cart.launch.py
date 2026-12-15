"""MOVERA Cart'i (mecanum, 2 capraz LiDAR) Gazebo'ya ekler ve sensor zincirini kurar.

  ros2 launch movera_gazebo spawn_cart.launch.py x:=3.5 y:=3.0 yaw:=0.0

Tek robot, namespace yok (konular /scan, /cmd_vel ...). Zincir:

  gz: scan_fl_raw, scan_rr_raw, imu/data, joint_states (kaldirma tablasi) -> ros_gz_bridge
  planar_drive: ground_truth/odom (gercek konum, TF yok)
  wheel_odom_sim: ground_truth/odom -> wheel/odom   kayan mecanum odometrisi (TF yok)
  ekf_filter_node: wheel/odom + imu/data -> odometry/filtered + TF odom -> base_footprint
  scan_merger: iki 270 derece tarama -> /scan (360 derece, base_footprint, hareket telafili);
               load_state=True iken tasinan sehpanin ayaklari /scan'den cikarilir
"""

import math
import os
import sys

import yaml
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import Command, LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gz_common import gz_spawn_node  # noqa: E402


def cart_config():
    path = os.path.join(get_package_share_directory("movera_description"), "config", "cart", "movera_cart.yaml")
    with open(path) as f:
        return yaml.safe_load(f)


def self_box(c, pad=0.10):
    """Govde + kose LiDAR'lari: birlesik taramada bu kutunun icindeki noktalar atilir."""
    o = c["lidar"]["outset"] / math.sqrt(2.0)
    hx, hy = c["body"]["length"] / 2 + o + pad, c["body"]["width"] / 2 + o + pad
    return [-hx, hx, -hy, hy]


def stand_box(c, pad=0.05):
    """Tasinan yuk sehpasi: yukluyken (load_state) /scan'den bu kutunun icindeki noktalar atilir."""
    b, st = c["body"], c["stand"]
    hx = b["length"] / 2 + st["gap_x"] + st["leg_size"] + pad
    hy = b["width"] / 2 + st["gap_y"] + st["leg_size"] + pad
    return [-hx, hx, -hy, hy]


def setup(context):
    arg = lambda n: LaunchConfiguration(n).perform(context)  # noqa: E731
    c = cart_config()
    description = ParameterValue(
        Command(["xacro ", PathJoinSubstitution([FindPackageShare("movera_description"), "urdf",
                                                  "movera_cart.urdf.xacro"]), " use_sim:=true"]),
        value_type=str)
    ekf = os.path.join(get_package_share_directory("movera_mapping"), "config", "ekf_cart.yaml")
    sim = {"use_sim_time": True}
    box = self_box(c)
    return [
        Node(package="robot_state_publisher", executable="robot_state_publisher", output="screen",
             parameters=[{"robot_description": description, **sim}]),
        gz_spawn_node("/robot_description", "movera_cart", arg("x"), arg("y"), arg("yaw"), z="0.02"),
        Node(package="ros_gz_bridge", executable="parameter_bridge", name="cart_sensor_bridge",
             output="screen", parameters=[sim],
             arguments=["/scan_fl_raw@sensor_msgs/msg/LaserScan[gz.msgs.LaserScan",
                        "/scan_rr_raw@sensor_msgs/msg/LaserScan[gz.msgs.LaserScan",
                        "/imu/data@sensor_msgs/msg/Imu[gz.msgs.IMU",
                        # kaldirma tablasi eklemi -> robot_state_publisher (lift_deck_link TF'i)
                        "/joint_states@sensor_msgs/msg/JointState[gz.msgs.Model"]),
        Node(package="movera_localization", executable="wheel_odom_sim", name="wheel_odom_sim",
             output="screen", remappings=[("odom", "wheel/odom")],
             parameters=[{**sim, "holonomic": True, "publish_tf": False, "seed": 11,
                          **{k: float(v) for k, v in c["odom_drift"].items()}}]),
        Node(package="robot_localization", executable="ekf_node", name="ekf_filter_node",
             output="screen", parameters=[ekf]),
        Node(package="movera_tasks", executable="scan_merger", name="scan_merger", output="screen",
             parameters=[{**sim, "inputs": ["scan_fl_raw", "scan_rr_raw"], "base_frame": "base_footprint",
                          "range_min": float(c["lidar"]["range_min"]),
                          "range_max": float(c["lidar"]["range_max"]),
                          "self_box": box, "pallet_box": box, "loaded_box": stand_box(c), "max_age": 0.25,
                          # 0.1 derece: kutulama acisi hatasi 20 m'de en fazla 1.7 cm (0.5'te 8.7 cm)
                          "angle_increment": math.radians(0.1),
                          "motion_compensation": True, "odom_frame": "odom", "new_data_only": True}]),
    ]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("x", default_value="3.5"),
        DeclareLaunchArgument("y", default_value="3.0"),
        DeclareLaunchArgument("yaw", default_value="0.0"),
        OpaqueFunction(function=setup),
    ])
