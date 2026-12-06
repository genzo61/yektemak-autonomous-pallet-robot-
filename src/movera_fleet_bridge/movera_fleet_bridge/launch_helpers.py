"""Launch yardimcilari: filo backend'i (fleet/, ROS'suz surec) + ROS koprusu.

Filo backend'i varsayilan olarak workspace kokundeki fleet/ projesinden `uv run` ile baslatilir
(workspace = repo koku, colcon install/ altinda). Baska kurulumlar icin:
  MOVERA_FLEET_CMD="movera-fleet"   (PATH'te kurulu ise)
  external_fleet:=true              (filo baska yerde calisiyor, ornek docker compose)
"""

import os
import secrets
import shlex
import shutil
import tempfile

import yaml
from ament_index_python.packages import get_package_share_directory
from launch.actions import ExecuteProcess
from launch_ros.actions import Node


def workspace_root():
    """install/<pkg>/share/<pkg> -> workspace koku."""
    share = get_package_share_directory("movera_fleet_bridge")
    return os.path.normpath(os.path.join(share, "..", "..", "..", ".."))


def default_fleet_cmd():
    env = os.environ.get("MOVERA_FLEET_CMD")
    if env:
        return shlex.split(env)
    project = os.path.join(workspace_root(), "fleet")
    if os.path.isfile(os.path.join(project, "pyproject.toml")):
        # uv'nin resmi kurulumu ~/.local/bin'e koyar; etkilesimsiz kabuklarda o PATH'te olmayabilir
        uv = shutil.which("uv") or os.path.expanduser("~/.local/bin/uv")
        return [uv, "run", "--project", project, "--frozen", "movera-fleet"]
    return ["movera-fleet"]


def default_panel_dir():
    d = os.environ.get("MOVERA_PANEL_DIR") or os.path.join(workspace_root(), "web", "dist")
    return d if os.path.isfile(os.path.join(d, "index.html")) else ""


def fleet_actions(settings, robots, expected_world_model="", external=False, fleet_url="", token="",
                  panel_port=8080, use_sim_time=True):
    """Filo backend sureci + kopru dugumu. settings: movera_fleet FleetSettings alanlari."""
    token = token or os.environ.get("MOVERA_BRIDGE_TOKEN") or secrets.token_urlsafe(24)
    settings = dict(settings, robots=list(robots), clock="bridge", bridge_token=token)
    settings.setdefault("panel_port", panel_port)
    settings.setdefault("panel_dir", default_panel_dir())
    api_host = settings.get("api_host", "127.0.0.1")
    connect_host = "127.0.0.1" if api_host in ("0.0.0.0", "::", "") else api_host
    fleet_url = fleet_url or f"ws://{connect_host}:{settings.get('api_port', 8091)}"
    actions = []
    if not external:
        fd, path = tempfile.mkstemp(prefix="movera_fleet_", suffix=".yaml")
        with os.fdopen(fd, "w") as f:
            yaml.safe_dump(settings, f)
        os.chmod(path, 0o600)          # kopru anahtari iceriyor
        actions.append(ExecuteProcess(cmd=default_fleet_cmd() + ["--config", path], name="fleet",
                                      output="screen"))
    actions.append(Node(package="movera_fleet_bridge", executable="fleet_bridge", name="fleet_bridge", output="screen",
                        parameters=[{"use_sim_time": use_sim_time, "fleet_url": fleet_url, "bridge_token": token,
                                     "robots": list(robots), "expected_world_model": expected_world_model}]))
    return actions
