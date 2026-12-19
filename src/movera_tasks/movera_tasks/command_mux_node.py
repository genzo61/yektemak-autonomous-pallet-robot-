"""Hareket komutu secici dugumu: cekirdek movera_tasks.command_mux (birim testli).

  cmd_vel_dock         Twist   gorev katmaninin goreli manevralari (yanasma, cikis, dur)
  cmd_vel_auto         Twist   Nav2 (collision_monitor cikisi)
  cmd_vel_teleop       Twist   elle surus (sadece manuel modda)
  localization/health  String  JSON, localization_guard: {"motion_allowed": bool, "reason": ...}
  <estop_topic>        Bool    acil durdurma (latched; True = dur, False = kaldir)
  manual_mode          Bool    latched; True = elle surus, otonom girisler yok sayilir
  ->
  cmd_vel              Twist   tekerlege giden tek komut (rate Hz, girisler bayatsa sifir)
  cmd_mux/status       String  JSON: kaynak, kilitler (2 Hz)
"""

import json

import rclpy
from geometry_msgs.msg import Twist
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool, String

from movera_tasks.command_mux import CommandMux, MuxConfig


class CommandMuxNode(Node):

    def __init__(self):
        super().__init__("command_mux")
        cfg = MuxConfig()
        for k, v in vars(cfg).items():
            self.declare_parameter(k, v)
        for k in vars(cfg):
            setattr(cfg, k, self.get_parameter(k).value)
        self.declare_parameter("rate", 20.0)
        self.declare_parameter("estop_topic", "estop")
        self.mux = CommandMux(cfg)
        self.last = None
        self.src = "none"

        for name in ("dock", "auto", "teleop"):
            self.create_subscription(Twist, f"cmd_vel_{name}", self._cmd_cb(name), 10)
        self.create_subscription(String, "localization/health", self._on_health, 10)
        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(Bool, self.get_parameter("estop_topic").value, self._on_estop, latched)
        self.create_subscription(Bool, "manual_mode", self._on_manual, latched)
        self.pub = self.create_publisher(Twist, "cmd_vel", 10)
        self.status_pub = self.create_publisher(String, "cmd_mux/status", 10)
        self.create_timer(1.0 / float(self.get_parameter("rate").value), self._on_tick)
        self.create_timer(0.5, self._on_status)

    def now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    def _cmd_cb(self, name):
        def cb(msg):
            self.mux.command(name, self.now(), (msg.linear.x, msg.linear.y, msg.angular.z))
        return cb

    def _on_health(self, msg):
        try:
            h = json.loads(msg.data)
        except ValueError:
            return
        self.mux.set_health(self.now(), bool(h.get("motion_allowed", False)), str(h.get("reason", "")))

    def _on_estop(self, msg):
        if msg.data != self.mux.estop:
            self.get_logger().warn("ACIL DURDURMA" if msg.data else "Acil durdurma kaldirildi")
        self.mux.set_estop(msg.data)

    def _on_manual(self, msg):
        if msg.data != self.mux.manual:
            self.get_logger().info("Manuel mod" if msg.data else "Otonom mod")
        self.mux.set_manual(msg.data)

    def _on_tick(self):
        t = self.now()
        (vx, vy, wz), src, why = self.mux.select(t)
        key = (src, why)
        if key != self.last:
            if why:
                self.get_logger().info(f"Komut kaynagi: {src} ({why})")
            self.last = key
        m = Twist()
        m.linear.x, m.linear.y, m.angular.z = vx, vy, wz
        self.pub.publish(m)
        self.src = src

    def _on_status(self):
        t = self.now()
        self.status_pub.publish(String(data=json.dumps({
            "source": self.src, "estop": self.mux.estop, "manual": self.mux.manual,
            "autonomy_blocked": self.mux.autonomy_blocked(t)})))


def main():
    rclpy.init()
    node = CommandMuxNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
