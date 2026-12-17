"""Takilma izleyici: Nav2 suruyor ama robot ilerlemiyorsa (LiDAR'in goremedigi engel) yolun
ilerledigi yone gecici bir yasak daire koydurur; Nav2 onu gorup etrafindan yeni yol planlar.
Cekirdek movera_tasks.stuck_detector (birim testli).

  cmd_vel              Twist     tekerlege giden komut (command_mux cikisi). Son 1 s icinde sifirdan
                                 farkli degilse (collision_monitor ya da kilit durduruyor) surus etkin
                                 sayilmaz: engel gorunuyor ya da robot bilerek bekliyor.
  cmd_mux/status       String    sadece Nav2 (source = auto) degerlendirilir; yanasma / elle surus
                                 manevralari takilma sayilmaz
  plan                 Path      Nav2 genel yolu: engelin yonu
  ->
  blocked_zones/add    PointStamped (map)  zone_server gecici engel ekler
  stuck/event          String JSON
"""

import json
import math

import rclpy
from geometry_msgs.msg import PointStamped, Twist
from nav_msgs.msg import Path
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.time import Time
from std_msgs.msg import String
from tf2_ros import Buffer, TransformException, TransformListener

from movera_tasks.geometry import yaw_from_quaternion
from movera_tasks.stuck_detector import StuckConfig, StuckDetector, blocked_point, path_direction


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
        p("map_frame", "map")
        p("base_frame", "base_footprint")
        self.det = StuckDetector(cfg)
        self.last_drive = -1e9
        self.source = "none"
        self.path = []
        self.tf = Buffer()
        self.tf_listener = TransformListener(self.tf, self)
        self.create_subscription(Twist, "cmd_vel", self._on_cmd, 10)
        self.create_subscription(String, "cmd_mux/status", self._on_mux, 10)
        self.create_subscription(Path, "plan", self._on_plan, 10)
        self.block_pub = self.create_publisher(PointStamped, "blocked_zones/add", 10)
        self.event_pub = self.create_publisher(String, "stuck/event", 10)
        self.create_timer(0.25, self._on_tick)

    def now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    def _on_cmd(self, msg):
        if math.hypot(msg.linear.x, msg.linear.y) > 0.005 or abs(msg.angular.z) > 0.01:
            self.last_drive = self.now()

    def _on_mux(self, msg):
        try:
            self.source = json.loads(msg.data).get("source", "none")
        except ValueError:
            pass

    def _on_plan(self, msg):
        self.path = [(ps.pose.position.x, ps.pose.position.y) for ps in msg.poses]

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
        direction = path_direction(pose, self.path)
        if direction is None:
            self.get_logger().warn("Takilma tespit edildi ama yol yonu yok (hedefte?), engel konmadi")
            return
        bx, by = blocked_point(pose, direction, g("half_length"), g("half_width"), g("blocked_radius"))
        m = PointStamped()
        m.header.frame_id = g("map_frame")
        m.header.stamp = self.get_clock().now().to_msg()
        m.point.x, m.point.y = bx, by
        self.block_pub.publish(m)
        self.event_pub.publish(String(data=json.dumps({
            "pose": [round(v, 3) for v in pose], "direction_deg": round(math.degrees(direction), 1),
            "blocked": [round(bx, 3), round(by, 3)]})))
        self.get_logger().warn(f"TAKILDI: Nav2 suruyor, robot {g('stuck_time'):.0f} s ilerlemedi. Yol yonu "
                               f"{math.degrees(direction):.0f} der; gecici engel ({bx:.2f}, {by:.2f})")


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
