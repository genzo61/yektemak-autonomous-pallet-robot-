"""Bir robot icin Pixhawk (ArduPilot Rover SITL) + MAVROS + autopilot koprusu.

  ros2 launch yektemak_autopilot autopilot.launch.py ns:=robot1 instance:=0 profile:=port_large

port_demo.launch.py autopilot:=ardupilot her robot icin bunu acar. ArduPilot
kurulumu: docs/ARDUPILOT_SITL.md (varsayilan yol ~/ardupilot, ARDUPILOT_HOME
ile degistirilebilir).

Portlar (instance I): MAVLink TCP 5760+10*I (MAVROS), JSON fizik UDP 9002+10*I.
SYSID_THISMAV = I+1.
"""

import os
import tempfile

import yaml
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess, OpaqueFunction, TimerAction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from yektemak_tasks.robot_profile import load_profile

# imu: ATTITUDE mesaji; local_position yonu buradan gelir (olmadan yaw hep 0)
MAVROS_PLUGINS = ["sys_status", "sys_time", "command", "param", "setpoint_raw", "imu",
                  "local_position", "global_position", "geofence"]


def setup(context):
    lc = lambda n: LaunchConfiguration(n).perform(context)  # noqa: E731
    ns, inst = lc("ns"), int(lc("instance"))
    profile = load_profile(lc("profile"))
    datum = yaml.safe_load(open(lc("stations_file")))["datum"]
    home = os.environ.get("ARDUPILOT_HOME", os.path.expanduser("~/ardupilot"))
    binary = os.path.join(home, "build", "sitl", "bin", "ardurover")
    if not os.path.isfile(binary):
        raise RuntimeError(f"ardurover yok: {binary} (docs/ARDUPILOT_SITL.md)")
    ap_defaults = os.path.join(home, "Tools", "autotest", "default_params")
    ours = os.path.join(get_package_share_directory("yektemak_autopilot"), "config", "ardupilot",
                        "rover_skid.parm")
    # Robota ozel: profil hizlari (ArduPilot tarafinda da ayni sinirlar)
    lim = profile["limits"]
    wheel_max = round(lim["v_max"] / 0.75, 3)          # CRUISE_THROTTLE 75 -> v_max
    track = round(2.0 * profile["wheel"].get("y", profile["body"]["width"] / 2), 3)
    work = tempfile.mkdtemp(prefix=f"sitl_{ns}_")
    extra = os.path.join(work, "robot.parm")
    with open(extra, "w") as f:
        f.write(f"# {ns} icin uretildi\nCRUISE_SPEED {lim['v_max']}\nWP_SPEED {lim['v_max']}\n"
                f"ATC_ACCEL_MAX {lim['acc']}\nATC_DECEL_MAX {lim['dec']}\n"
                f"ATC_STR_RAT_MAX {round(lim['w_max'] * 57.2958, 1)}\n"
                f"ATC_STR_RAT_FF {round(1.0 / (2.0 * wheel_max / track), 3)}\n")
    defaults = ",".join([os.path.join(ap_defaults, "rover.parm"),
                         os.path.join(ap_defaults, "rover-skid.parm"), ours, extra])
    sitl = ExecuteProcess(
        cmd=[binary, "--model", "JSON", "-I", str(inst), "--sysid", str(inst + 1),
             "--home", f"{datum['lat']},{datum['lon']},0,0", "--defaults", defaults],
        cwd=work, output="log", name=f"sitl_{ns}")
    mavros = Node(
        # MAVROS 2.16 (Jazzy): UAS dugumu "mavros" adiyla namespace altinda acilir ve
        # konulari ~/ (dugum alt alani) kullanir -> namespace=ns ile /<ns>/mavros/state.
        # (namespace=ns/mavros konulari /<ns>/mavros/mavros/... yapiyordu.)
        package="mavros", executable="mavros_node", namespace=ns, output="log",
        parameters=[{"fcu_url": f"tcp://127.0.0.1:{5760 + 10 * inst}", "gcs_url": "",
                     "tgt_system": inst + 1, "tgt_component": 1, "fcu_protocol": "v2.0",
                     "use_sim_time": True, "plugin_allowlist": MAVROS_PLUGINS}])
    bridge = Node(
        package="yektemak_autopilot", executable="autopilot_node", name="autopilot", namespace=ns,
        output="screen",
        parameters=[{"use_sim_time": True, "instance": inst, "datum_lat": float(datum["lat"]),
                     "datum_lon": float(datum["lon"]), "wheel_speed_max": wheel_max, "track": track}])
    # Kopru once acilsin (UDP portunu baglasin), SITL sonra; MAVROS SITL TCP'si acilinca
    return [bridge, TimerAction(period=1.0, actions=[sitl]), TimerAction(period=3.0, actions=[mavros])]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("ns", default_value="robot1"),
        DeclareLaunchArgument("instance", default_value="0"),
        DeclareLaunchArgument("profile", default_value="port_large"),
        DeclareLaunchArgument("stations_file", default_value=os.path.join(
            get_package_share_directory("yektemak_fleet"), "config", "port_large_stations.yaml")),
        OpaqueFunction(function=setup),
    ])
