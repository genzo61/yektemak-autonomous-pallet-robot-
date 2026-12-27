"""Hareket komutu secici dugumu: cekirdek movera_tasks.command_mux (birim testli).

  cmd_vel_dock         Twist   gorev katmaninin goreli manevralari (yanasma, cikis, dur)
  cmd_vel_auto         Twist   Nav2 (collision_monitor cikisi)
  cmd_vel_teleop       Twist   elle surus (sadece manuel modda)
  localization/health  String  JSON, localization_guard: {"motion_allowed": bool, "reason": ...}
  <estop_topic>        Bool    acil durdurma (latched; True = dur, False = kaldir). Kaldirmak hareket
                               baslatmaz: robot yeniden baslatma izni bekler.
  <restart_topic>      Empty   yeniden baslatma izni (latched DEGIL: gec baglanan dugum eski izni almaz;
                               estop etkinken gelen izin gecersizdir)
  manual_mode          Bool    latched; True = elle surus, otonom girisler yok sayilir
  ->
  cmd_vel              Twist   tekerlege giden tek komut (rate Hz, girisler bayatsa sifir)
  cmd_mux/status       String  JSON (2 Hz): source, reason, estop, restart_required, manual, autonomy_blocked,
                               rejected {locked, invalid}, clock_resets

Zamanlayicilar duvar (steady) saatiyle calisir: simulasyon duraklatilsa ya da /clock kesilse de
sifir hiz ve durum yayini surer.
"""

import json
import time

import rclpy
from geometry_msgs.msg import Twist
from rclpy.clock import Clock, ClockType
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool, Empty, String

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
        self.declare_parameter("restart_topic", "motion_restart")
        self.mux = CommandMux(cfg)
        self.last = None
        self.src, self.why = "none", ""
        self.resets = 0

        for name in ("dock", "auto", "teleop"):
            self.create_subscription(Twist, f"cmd_vel_{name}", self._cmd_cb(name), 10)
        self.create_subscription(String, "localization/health", self._on_health, 10)
        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(Bool, self.get_parameter("estop_topic").value, self._on_estop, latched)
        self.create_subscription(Empty, self.get_parameter("restart_topic").value, self._on_restart, 10)
        self.create_subscription(Bool, "manual_mode", self._on_manual, latched)
        self.pub = self.create_publisher(Twist, "cmd_vel", 10)
        self.status_pub = self.create_publisher(String, "cmd_mux/status", 10)
        steady = Clock(clock_type=ClockType.STEADY_TIME)
        self.create_timer(1.0 / float(self.get_parameter("rate").value), self._on_tick, clock=steady)
        self.create_timer(0.5, self._on_status, clock=steady)

    def now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    def _cmd_cb(self, name):
        def cb(msg):
            cmd = (msg.linear.x, msg.linear.y, msg.angular.z)
            why = self.mux.command(name, self.now(), cmd, time.monotonic())
            if why == "invalid":
                self.get_logger().error(f"cmd_vel_{name}: gecersiz hiz {cmd}, reddedildi (robot durduruluyor)",
                                        throttle_duration_sec=2.0)
            elif why == "locked" and any(cmd):
                self.get_logger().warn(f"cmd_vel_{name}: kilit etkin ({self.mux.gate.reason}), komut reddedildi",
                                       throttle_duration_sec=5.0)
        return cb

    def _on_health(self, msg):
        try:
            h = json.loads(msg.data)
            allowed, reason = h.get("motion_allowed") is True, str(h.get("reason", ""))
        except (ValueError, AttributeError):
            allowed, reason = False, "konum saglik mesaji bozuk"
        self.mux.set_health(self.now(), allowed, reason, time.monotonic())

    def _on_estop(self, msg):
        if msg.data != self.mux.estop:
            self.get_logger().warn("ACIL DURDURMA" if msg.data else
                                   "Acil durdurma kaldirildi: hareket icin yeniden baslatma izni gerekli")
        self.mux.set_estop(msg.data)

    def _on_restart(self, _msg):
        ok, why = self.mux.authorize_restart()
        # iki ayri cagri: rclpy ayni satirdan farkli onem derecesiyle cagrilinca istisna atar
        if ok:
            self.get_logger().info(f"Yeniden baslatma: {why}")
        else:
            self.get_logger().error(f"Yeniden baslatma reddedildi: {why}")

    def _on_manual(self, msg):
        if msg.data != self.mux.manual:
            self.get_logger().info("Manuel mod" if msg.data else "Otonom mod")
        self.mux.set_manual(msg.data)

    def _on_tick(self):
        (vx, vy, wz), src, why = self.mux.select(self.now(), time.monotonic())
        if self.mux.clock_resets != self.resets:
            self.resets = self.mux.clock_resets
            self.get_logger().warn("ROS saati geri gitti (simulasyon sifirlandi): komutlar ve konum sagligi silindi")
        key = (src, why)
        if key != self.last:
            if why:
                self.get_logger().info(f"Komut kaynagi: {src} ({why})")
            self.last = key
        m = Twist()
        m.linear.x, m.linear.y, m.angular.z = vx, vy, wz
        self.pub.publish(m)
        self.src, self.why = src, why

    def _on_status(self):
        self.status_pub.publish(String(data=json.dumps({
            "source": self.src, "reason": self.why, "estop": self.mux.estop,
            "restart_required": self.mux.restart_required, "manual": self.mux.manual,
            "autonomy_blocked": self.mux.autonomy_blocked(self.now(), time.monotonic()),
            "rejected": self.mux.rejected, "clock_resets": self.mux.clock_resets})))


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
