"""Filo yonetimi: filo backend'i (fleet/, ROS'suz) + ROS koprusu + her robot icin ajan.

Simulasyon (fleet_sim.launch.py) calisiyor olmali. Hepsi bir arada icin:
  ros2 launch movera_bringup fleet_demo.launch.py

Filo backend'i workspace kokundeki fleet/ projesinden baslatilir (uv gerekir; bkz.
movera_fleet_bridge/launch_helpers.py). Operator paneli ayni surecte http://localhost:8080 (web/dist
derlenmis olmali: cd web && npm run build). Durum ~/.local/share/movera/fleet_<senaryo>.db
dosyasinda kalicidir (fresh_db:=true ile sifirdan). REST API v2 varsayilan 127.0.0.1:8091;
anahtarlar ~/.config/movera/api_keys.yaml (bkz. docs/PHASE6_ERP.md).
"""

import os

import yaml
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from movera_fleet_bridge.launch_helpers import fleet_actions
from movera_tasks.robot_profile import agent_params, load_profile, payload_kg, port_world_name


def setup(context):
    share = get_package_share_directory("movera_fleet_bridge")
    scenario = LaunchConfiguration("scenario").perform(context)
    prefix = "port_" if scenario == "port" else ""
    profile_name = LaunchConfiguration("profile").perform(context)
    # Liman istasyon duzeni profile gore uretilir (generate_port.py)
    sname = f"{port_world_name(profile_name)}_stations.yaml" if scenario == "port" else "stations.yaml"
    stations_file = os.path.join(share, "config", sname)
    stations = yaml.safe_load(open(stations_file))["stations"]
    fleet_cfg = os.path.join(share, "config", f"{prefix}fleet.yaml")
    params = yaml.safe_load(open(fleet_cfg))["fleet_manager"]["ros__parameters"]
    auto = LaunchConfiguration("auto").perform(context).lower() == "true"
    n = int(LaunchConfiguration("robots").perform(context) or 0)
    profile = load_profile(profile_name)
    layout = "corners" if scenario == "port" else "front_rear"
    # Profil -> ajan parametreleri; senaryo yaml'i sonra gelir ve ezebilir
    robot_params = agent_params(profile, layout)
    dims = {"robot_length": profile["body"]["length"], "robot_width": profile["body"]["width"],
            "load_length": profile["load"]["length"], "load_width": profile["load"]["width"],
            "profile": profile["name"], "payload_kg": payload_kg(profile) or 0.0}
    arg = lambda n: LaunchConfiguration(n).perform(context)  # noqa: E731
    world = port_world_name(profile_name) if scenario == "port" else "factory"
    db_path = arg("db_path") or os.path.join("~", ".local", "share", "movera", f"fleet_{world}.db")
    if n > 0:
        params["robots"], params["homes"] = params["robots"][:n], params["homes"][:n]
    data = yaml.safe_load(open(stations_file))
    settings = {k: v for k, v in params.items() if k != "use_sim_time"}
    settings.update({
        "stations_file": stations_file, "auto_start": auto, "db_path": os.path.expanduser(db_path),
        "fresh_db": arg("fresh_db").lower() == "true", "mode": arg("mode"),
        "erp_locations_file": os.path.join(share, "config", f"{prefix}erp_locations.yaml"),
        "api_host": arg("api_host"), "api_port": int(arg("api_port")), "cors_origins": arg("cors_origins"),
        "sync_sim_pallets": arg("sync_sim_pallets").lower() == "true",
        "resume_dispatch_on_restore": arg("resume_dispatch_on_restore").lower() == "true",
        "payload_kg": dims.pop("payload_kg"), "profile": dims.pop("profile"), "dims": dims,
    })
    world_model = "port_yard" if data.get("scenario") == "port" else "factory_building"
    nodes = fleet_actions(settings, params["robots"], world_model,
                          external=arg("external_fleet").lower() == "true", fleet_url=arg("fleet_url"),
                          token=arg("bridge_token"))
    for robot, home in zip(params["robots"], params["homes"]):
        h = stations[home]
        nodes.append(Node(
            package="movera_tasks", executable="robot_agent", name="robot_agent",
            namespace=robot, output="screen",
            parameters=[robot_params, os.path.join(share, "config", f"{prefix}agent.yaml"),
                        {"robot_name": robot, "home": [h["x"], h["y"], h["yaw"]]}]))
    if arg("rosbridge").lower() == "true":
        # Panel artik rosbridge kullanmaz (canli veri /api/v2/ws); RViz/arac icin istege bagli.
        # rosbridge kimlik dogrulamasizdir: uretimde rosbridge_address:=127.0.0.1
        nodes.append(Node(package="rosbridge_server", executable="rosbridge_websocket",
                          name="rosbridge_websocket", output="screen",
                          parameters=[{"port": 9090, "use_sim_time": True, "address": arg("rosbridge_address")}]))
    return nodes


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("scenario", default_value="factory", description="factory | port"),
        DeclareLaunchArgument("profile", default_value="small", description="small | port_large"),
        DeclareLaunchArgument("robots", default_value="0", description="0 = config dosyasindaki tum robotlar"),
        DeclareLaunchArgument("auto", default_value="false",
                              description="Otomatik uretim modu acilista acik mi"),
        DeclareLaunchArgument("mode", default_value="manual", description="manual | auto | erp"),
        DeclareLaunchArgument("db_path", default_value="",
                              description="Kalici veri (bos: ~/.local/share/movera/fleet_<senaryo>.db)"),
        DeclareLaunchArgument("fresh_db", default_value="false",
                              description="Acilista kalici veriyi sil (demo)"),
        DeclareLaunchArgument("resume_dispatch_on_restore", default_value="false",
                              description="Geri yuklemede gorev atama operator onayi beklemesin"),
        DeclareLaunchArgument("sync_sim_pallets", default_value="true",
                              description="Geri yuklemede Gazebo paletlerini kalici konumlara tasi"),
        DeclareLaunchArgument("api_host", default_value="127.0.0.1",
                              description="API v2 bind adresi (disari: reverse proxy)"),
        DeclareLaunchArgument("api_port", default_value="8091"),
        DeclareLaunchArgument("cors_origins", default_value="",
                              description="Virgulle ayrilmis izinli origin listesi"),
        DeclareLaunchArgument("external_fleet", default_value="false",
                              description="true: filo backend'i baska yerde calisiyor (ornek docker compose)"),
        DeclareLaunchArgument("fleet_url", default_value="",
                              description="Kopru icin filo adresi (bos: ws://127.0.0.1:<api_port>)"),
        DeclareLaunchArgument("bridge_token", default_value="",
                              description="Kopru anahtari (bos: MOVERA_BRIDGE_TOKEN ya da rastgele)"),
        DeclareLaunchArgument("rosbridge", default_value="false",
                              description="rosbridge_websocket (9090) de baslatilsin mi (panel gerektirmez)"),
        DeclareLaunchArgument("rosbridge_address", default_value="",
                              description="rosbridge bind adresi (bos: tum arayuzler; uretimde 127.0.0.1)"),
        OpaqueFunction(function=setup),
    ])
