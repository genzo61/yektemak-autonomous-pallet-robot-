"""Takilma izleyici: Nav2 suruyor ama robot ilerlemiyorsa (LiDAR'in goremedigi engel) robotun
ittigi yone (son tekerlek komutu; yoksa yolun yonu) gecici bir yasak daire koydurur; Nav2 onu
gorup etrafindan yeni yol planlar. Ayni yerde tekrar takilirsa daire buyur (engelin genisligi
bilinmiyor). Ardindan, LiDAR o yonu bos goruyorsa, itme yonunun tersine kisa bir kacis yapar
(escape_distance): engele dayanan robotu MPPI kendisi geri cekmiyor, Nav2 kurtarmasi da denetleyici
hata vermedigi icin baslamiyor. Kacis command_mux'un dock girisinden gider (Nav2'nin ustunde).
Cekirdek movera_tasks.stuck_detector (birim testli).

  cmd_vel              Twist     tekerlege giden komut (command_mux cikisi). Son 1 s icinde sifirdan
                                 farkli degilse (collision_monitor ya da kilit durduruyor) surus etkin
                                 sayilmaz: engel gorunuyor ya da robot bilerek bekliyor.
  cmd_mux/status       String    sadece Nav2 (source = auto) degerlendirilir; yanasma / elle surus
                                 manevralari takilma sayilmaz
  plan                 Path      Nav2 genel yolu: itme yonu yoksa engelin yonu
  scan                 LaserScan birlesik tarama (govde cercevesi): kacis yonu bos mu
  ->
  blocked_zones/add    PointStamped (map)  zone_server gecici engel ekler; point.z = yaricap (m)
  stuck/event          String JSON
  cmd_vel_dock         Twist     kacis komutu (escape_topic)
"""

import json
import math

import rclpy
import numpy as np
from geometry_msgs.msg import PointStamped, Twist
from nav_msgs.msg import Path
from sensor_msgs.msg import LaserScan
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from std_msgs.msg import String
from tf2_ros import Buffer, TransformException, TransformListener

from movera_tasks.geometry import yaw_from_quaternion
from movera_tasks.stuck_detector import (RadiusEscalator, StuckConfig, StuckDetector, blocked_point,
                                        escape_clear, motion_direction, path_direction)


class StuckMonitor(Node):

    def __init__(self):
        super().__init__("stuck_monitor")
        cfg = StuckConfig()
        for k, v in vars(cfg).items():
            self.declare_parameter(k, v)
        for k in vars(cfg):
            setattr(cfg, k, float(self.get_parameter(k).value))
        p = self.declare_parameter
        p("half_length", 1.30)   # Nav2 footprint 1.27 + padding 0.03
        p("half_width", 0.80)
        p("blocked_radius", 0.6)
        p("blocked_radius_step", 0.3)
        p("blocked_radius_max", 1.2)
        p("escape_distance", 0.4)
        p("escape_speed", 0.15)
        p("escape_margin", 0.3)
        p("escape_topic", "cmd_vel_dock")
        p("map_frame", "map")
        p("base_frame", "base_footprint")
        self.det = StuckDetector(cfg)
        self.radius = RadiusEscalator(float(self.get_parameter("blocked_radius").value),
                                      float(self.get_parameter("blocked_radius_step").value),
                                      float(self.get_parameter("blocked_radius_max").value))
        self.last_drive = -1e9
        self.push = (0.0, 0.0)   # surus komutunun (vx, vy) yumusatilmis ortalamasi: itme yonu
        self.source = "none"
        self.path = []
        self.scan_pts = None
        self.escape = None       # (bitis zamani, vx, vy)
        self.tf = Buffer()
        self.tf_listener = TransformListener(self.tf, self)
        self.create_subscription(Twist, "cmd_vel", self._on_cmd, 10)
        self.create_subscription(String, "cmd_mux/status", self._on_mux, 10)
        self.create_subscription(Path, "plan", self._on_plan, 10)
        self.create_subscription(LaserScan, "scan", self._on_scan, qos_profile_sensor_data)
        self.escape_pub = self.create_publisher(Twist, self.get_parameter("escape_topic").value, 10)
        self.create_timer(0.05, self._on_escape_tick)
        self.block_pub = self.create_publisher(PointStamped, "blocked_zones/add", 10)
        self.event_pub = self.create_publisher(String, "stuck/event", 10)
        self.create_timer(0.25, self._on_tick)

    def now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    def _on_cmd(self, msg):
        if math.hypot(msg.linear.x, msg.linear.y) > 0.005 or abs(msg.angular.z) > 0.01:
            self.last_drive = self.now()
            a = 0.2
            self.push = ((1 - a) * self.push[0] + a * msg.linear.x, (1 - a) * self.push[1] + a * msg.linear.y)

    def _on_mux(self, msg):
        try:
            d = json.loads(msg.data)
            self.source = d.get("source", "none")
        except (ValueError, AttributeError):
            return
        if d.get("estop") or d.get("restart_required"):
            self.escape = None      # yarim kalan kacis, yeniden baslatma izninden sonra surmesin

    def _on_plan(self, msg):
        self.path = [(ps.pose.position.x, ps.pose.position.y) for ps in msg.poses]

    def _on_scan(self, msg):
        r = np.asarray(msg.ranges, dtype=float)
        a = msg.angle_min + msg.angle_increment * np.arange(r.size)
        ok = np.isfinite(r) & (r >= msg.range_min) & (r <= msg.range_max)
        self.scan_pts = np.column_stack((r[ok] * np.cos(a[ok]), r[ok] * np.sin(a[ok])))

    def _on_escape_tick(self):
        if self.escape is None:
            return
        t_end, vx, vy = self.escape
        m = Twist()
        if self.now() < t_end:
            m.linear.x, m.linear.y = vx, vy
        else:
            self.escape = None
        self.escape_pub.publish(m)

    def start_escape(self, push_dir):
        g = lambda n: float(self.get_parameter(n).value)  # noqa: E731
        d = push_dir + math.pi
        if self.scan_pts is None or not escape_clear(self.scan_pts, d, g("escape_distance"),
                                                     g("half_length"), g("half_width"), g("escape_margin")):
            self.get_logger().warn("Kacis yonu bos degil (ya da tarama yok): kacis yapilmadi")
            return False
        v = g("escape_speed")
        self.escape = (self.now() + g("escape_distance") / v, v * math.cos(d), v * math.sin(d))
        self.push = (0.0, 0.0)
        return True

    def _pose(self):
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        try:
            tr = self.tf.lookup_transform(g("map_frame"), g("base_frame"), Time()).transform
        except TransformException:
            return None
        return (tr.translation.x, tr.translation.y, yaw_from_quaternion(tr.rotation))

    def _on_tick(self):
        pose = self._pose()
        if pose is None:
            return
        t = self.now()
        active = self.source == "auto" and t - self.last_drive < 1.0
        if self.det.update(t, pose, active):
            self.report(pose)

    def report(self, pose):
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        push = motion_direction(*self.push)
        direction, src = push, "itme"
        if direction is None:
            direction, src = path_direction(pose, self.path), "yol"
        if direction is None:
            self.get_logger().warn("Takilma tespit edildi ama yon yok (hedefte?), engel konmadi")
            return
        r = self.radius.next(pose)
        bx, by = blocked_point(pose, direction, g("half_length"), g("half_width"), r)
        m = PointStamped()
        m.header.frame_id = g("map_frame")
        m.header.stamp = self.get_clock().now().to_msg()
        m.point.x, m.point.y, m.point.z = bx, by, r
        self.block_pub.publish(m)
        escaped = self.start_escape(push) if push is not None else False
        self.event_pub.publish(String(data=json.dumps({
            "pose": [round(v, 3) for v in pose], "direction_deg": round(math.degrees(direction), 1),
            "direction_source": src, "radius": round(r, 2), "blocked": [round(bx, 3), round(by, 3)],
            "escape": escaped})))
        self.get_logger().warn(f"TAKILDI: Nav2 suruyor, robot {g('stuck_time'):.0f} s ilerlemedi. {src} yonu "
                               f"{math.degrees(direction):.0f} der; gecici engel ({bx:.2f}, {by:.2f}) r {r:.1f} m"
                               f"{'; geri kaciliyor' if escaped else ''}")


def main():
    rclpy.init()
    node = StuckMonitor()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
