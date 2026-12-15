"""Eski komut icin yonlendirme: kapali alan sahasi movera_site_indoor paketine tasindi.

  ros2 launch movera_site_indoor site.launch.py mode:=mapping|navigation ...

Bu dosya ayni argumanlarla onu calistirir (komut satiri argumanlari aynen gecer).
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import IncludeLaunchDescription, LogInfo
from launch.launch_description_sources import PythonLaunchDescriptionSource


def generate_launch_description():
    site = os.path.join(get_package_share_directory("movera_site_indoor"), "launch", "site.launch.py")
    return LaunchDescription([
        LogInfo(msg="indoor_slam.launch.py -> movera_site_indoor/site.launch.py (yeni komut bu)"),
        IncludeLaunchDescription(PythonLaunchDescriptionSource(site)),
    ])
