"""slam_toolbox ile harita cikarma (online async).

Jazzy'de slam_toolbox bir lifecycle dugumudur: CONFIGURE ve ACTIVATE gecisleri
burada gonderilir (bkz. slam_toolbox/launch/online_async_launch.py).

Harita kaydetmek icin (ayri terminalde):
  ros2 run nav2_map_server map_saver_cli -f ~/yektemak_ws/src/yektemak_navigation/maps/warehouse
"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, EmitEvent, RegisterEventHandler
from launch.events import matches_action
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import LifecycleNode
from launch_ros.event_handlers import OnStateTransition
from launch_ros.events.lifecycle import ChangeState
from launch_ros.substitutions import FindPackageShare
from lifecycle_msgs.msg import Transition


def generate_launch_description():
    params = LaunchConfiguration("slam_params_file")
    slam = LifecycleNode(
        package="slam_toolbox",
        executable="async_slam_toolbox_node",
        name="slam_toolbox",
        namespace="",
        output="screen",
        parameters=[params, {"use_sim_time": True, "use_lifecycle_manager": False}],
    )
    configure = EmitEvent(event=ChangeState(
        lifecycle_node_matcher=matches_action(slam),
        transition_id=Transition.TRANSITION_CONFIGURE))
    activate = RegisterEventHandler(OnStateTransition(
        target_lifecycle_node=slam,
        start_state="configuring",
        goal_state="inactive",
        entities=[EmitEvent(event=ChangeState(
            lifecycle_node_matcher=matches_action(slam),
            transition_id=Transition.TRANSITION_ACTIVATE))],
    ))
    return LaunchDescription([
        DeclareLaunchArgument(
            "slam_params_file",
            default_value=PathJoinSubstitution(
                [FindPackageShare("yektemak_navigation"), "config", "slam_mapping.yaml"]),
        ),
        slam,
        configure,
        activate,
    ])
