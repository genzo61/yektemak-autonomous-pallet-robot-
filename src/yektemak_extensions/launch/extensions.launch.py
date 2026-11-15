from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    record = LaunchConfiguration("record")
    return LaunchDescription([
        DeclareLaunchArgument("actors", default_value="true"),
        DeclareLaunchArgument("record", default_value="false"),
        DeclareLaunchArgument("bag_dir", default_value="/tmp/yektemak_bag"),
        Node(package="yektemak_extensions", executable="environment_manager",
             name="environment_manager", output="screen",
             # Her zaman calisir (test engeli, hava komutlari); aktorler parametreyle
             parameters=[{"use_sim_time": True, "actors": LaunchConfiguration("actors")}]),
        Node(package="yektemak_extensions", executable="pallet_perception",
             name="pallet_perception", output="screen", parameters=[{"use_sim_time": True}]),
        Node(package="yektemak_extensions", executable="fleet_metrics",
             name="fleet_metrics", output="screen", parameters=[{"use_sim_time": True}]),
        Node(package="yektemak_extensions", executable="fleet_api",
             name="fleet_api", output="screen", parameters=[{"port": 8090}]),
        ExecuteProcess(
            cmd=["ros2", "bag", "record", "-o", LaunchConfiguration("bag_dir"),
                 "/fleet/state", "/fleet/metrics", "/fleet/command", "/tf", "/tf_static",
                 "/robot1/odom", "/robot1/gnss/fix", "/robot1/scan_conditioned"],
            output="screen", condition=IfCondition(record)),
    ])
