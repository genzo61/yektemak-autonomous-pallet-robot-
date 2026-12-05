"""Gazebo'da carpismali hareketli insan/forklift ve ani engel surucusu."""

import json
import math

import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from movera_fleet_bridge.gz_entities import GzEntities


def model_sdf(name, shape, size, color):
    geometry = (f"<box><size>{size}</size></box>" if shape == "box"
                else "<cylinder><radius>0.28</radius><length>1.7</length></cylinder>")
    return f"""<sdf version='1.6'><model name='{name}'><static>false</static><allow_auto_disable>false</allow_auto_disable>
      <link name='body'><gravity>false</gravity><kinematic>true</kinematic>
      <collision name='collision'><geometry>{geometry}</geometry></collision>
      <visual name='visual'><geometry>{geometry}</geometry><material><ambient>{color}</ambient><diffuse>{color}</diffuse></material></visual>
      </link></model></sdf>"""


class EnvironmentManager(Node):
    def __init__(self):
        super().__init__("environment_manager")
        # Gazebo Harmonic varlik servisleri (/gz/create, /gz/remove, /gz/set_pose)
        self.gz = GzEntities(self, spawn=True)
        self.weather = self.create_publisher(String, "/environment/weather", 10)
        self.create_subscription(String, "/fleet/command", self.on_command, 20)
        # Rotalar port duzenine gore (tools/generate_port.py): cit x=-4, konteyner
        # bloklari y 3.3..8.4 ve -10.4..-5.3 (x 12..37). route = (bas, son, sabit):
        # cift indeks x boyunca (y sabit), tek indeks y boyunca (x sabit) yurur.
        self.actors = {
            # sarj -> saha yolunu kesen yaya (robotlarin kuzey-guney koridoru)
            "worker_1": {"shape": "cylinder", "size": "", "color": "0.9 0.55 0.1 1", "route": (-2.0, 9.0, 2.5)},
            # sarj alani ile kapi arasindaki koridorda yaya
            "worker_2": {"shape": "cylinder", "size": "", "color": "0.2 0.6 0.9 1", "route": (-11.0, 1.0, 4.5)},
            # konteyner blogu ile rihtim arasindaki yolda forklift (vinc alti seridi)
            "forklift_1": {"shape": "box", "size": "2.2 1.1 1.5", "color": "0.95 0.75 0.05 1", "route": (18.0, 36.0, 10.0)},
        }
        self.spawned, self.pending, self.start = set(), set(), self.get_clock().now()
        self.declare_parameter("actors", True)
        self.enabled = str(self.get_parameter("actors").value).lower() in ("true", "1")
        self.create_timer(1.0, self.ensure_spawned)
        # Proje karari: az aktor (2 yaya + 1 forklift; CPU 3 robotta zaten sinirda).
        # Gazebo servis cagrilarini sinirla; 3 aktor x 4 Hz insan/forklift
        # hareketi icin akici, uc Nav2 yigini icin ise yeterince hafiftir.
        self.create_timer(0.25, self.animate)

    def ensure_spawned(self):
        if not self.enabled or not self.gz.spawn_ready():
            return
        for name, actor in self.actors.items():
            if name in self.spawned or name in self.pending:
                continue
            self.pending.add(name)
            future = self.gz.spawn(name, model_sdf(name, actor["shape"], actor["size"], actor["color"]))
            def done(f, actor_name=name):
                self.pending.discard(actor_name)
                response = f.result()
                if response is not None and response.success:
                    self.spawned.add(actor_name)
                    self.get_logger().info(f"Hareketli aktor olusturuldu: {actor_name}")
                else:
                    self.get_logger().warn(f"Aktor olusturulamadi, tekrar denenecek: {actor_name}")
            future.add_done_callback(done)

    def animate(self):
        if not self.enabled or not self.gz.ready():
            return
        t = (self.get_clock().now() - self.start).nanoseconds * 1e-9
        for i, (name, actor) in enumerate(self.actors.items()):
            if name not in self.spawned:
                continue
            lo, hi, fixed = actor["route"]
            phase = (t * (0.35 + i * 0.06) + i * 4.0) % (2 * (hi - lo))
            x = lo + (phase if phase <= hi - lo else 2 * (hi - lo) - phase)
            z = 0.85 if actor["shape"] == "cylinder" else 0.75
            if i % 2:
                self.gz.set_pose(name, fixed, x, z, yaw=math.pi / 2)
            else:
                self.gz.set_pose(name, x, fixed, z, yaw=0.0)

    def on_command(self, msg):
        try:
            cmd = json.loads(msg.data)
        except (ValueError, TypeError):
            return
        if cmd.get("cmd") != "environment":
            return
        if "weather" in cmd:
            self.weather.publish(String(data=json.dumps({"mode": cmd["weather"]})))
        if "actors" in cmd:
            self.enabled = bool(cmd["actors"])
            if not self.enabled and self.gz.spawn_ready():
                for name in list(self.spawned):
                    self.gz.remove(name)
                self.spawned.clear()
        if cmd.get("obstacle") in ("spawn", "remove"):
            self.emergency_obstacle(cmd)

    def emergency_obstacle(self, cmd):
        name = "safety_test_box"
        if cmd["obstacle"] == "remove" and self.gz.spawn_ready():
            self.gz.remove(name)
            return
        if not self.gz.spawn_ready():
            return
        self.gz.spawn(name, model_sdf(name, "box", "1.0 1.0 1.4", "0.9 0.05 0.05 1"),
                      float(cmd.get("x", 2.5)), float(cmd.get("y", 10.0)), 0.7)


def main():
    rclpy.init()
    node = EnvironmentManager()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()
