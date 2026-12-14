"""Hibrit konumlama hakem dugumu (robot basina bir tane, namespace icinde).

Girdiler (hepsi robotun namespace'inde):
  odometry/filtered   nav_msgs/Odometry          ekf_map ciktisi (fuzyon tahmini)
  amcl_pose           PoseWithCovarianceStamped  AMCL (tf_broadcast: false)
  odometry/gps        nav_msgs/Odometry          navsat_transform ciktisi (map cercevesi)
  gnss/quality        std_msgs/String JSON       RTK modu (FIX/FLOAT/SINGLE/NONE)
  speed_limit         nav2_msgs/SpeedLimit       gorev yoneticisinin istegi (yuklu %60 vb.)

Ciktilar:
  localization/lidar_pose  PoseWithCovarianceStamped  suzulmus AMCL -> ekf pose0
  localization/gnss_odom   nav_msgs/Odometry          suzulmus RTK  -> ekf odom1
  localization/pose        PoseWithCovarianceStamped  fuzyon pozu (gorev yoneticisi amcl_pose yerine)
  localization/status      std_msgs/String JSON       kaynak, bolge, sapmalar (2 Hz)
  initialpose              PoseWithCovarianceStamped  AMCL yeniden tohumlama
  speed_limit_effective    nav2_msgs/SpeedLimit       min(gorev, konum guveni) -> controller_server

Karar mantigi movera_localization.arbiter icinde (birim testli).
"""

import json
import math

import rclpy
import yaml
from geometry_msgs.msg import PoseWithCovarianceStamped
from nav2_msgs.msg import SpeedLimit
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String

from movera_localization.arbiter import Arbiter, ArbiterConfig, combine_speed, parse_zones


def yaw_of(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


class LocalizationArbiter(Node):

    def __init__(self):
        super().__init__("localization_arbiter")
        p = self.declare_parameter
        p("stations_file", "")
        p("map_frame", "map")
        cfg = ArbiterConfig()
        for k, v in vars(cfg).items():
            p(k, float(v))
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        for k in vars(cfg):
            setattr(cfg, k, float(g(k)))
        zones = []
        if g("stations_file"):
            with open(g("stations_file")) as f:
                zones = parse_zones(yaml.safe_load(f).get("localization_zones", []))
        self.map_frame = g("map_frame")
        self.arb = Arbiter(zones, cfg, t0=self.now())
        self.mission_speed = 0.0
        self.loc_speed = 0.0
        self.last_speed = None
        self.amcl_xy = None
        self.moving = False
        self.fused_msg = None
        self.prev_source = None

        self.create_subscription(Odometry, "odometry/filtered", self.on_fused, 20)
        self.create_subscription(PoseWithCovarianceStamped, "amcl_pose", self.on_amcl, 10)
        self.create_subscription(Odometry, "odometry/gps", self.on_gps, 10)
        self.create_subscription(String, "gnss/quality", self.on_quality, 10)
        reliable = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(SpeedLimit, "speed_limit", self.on_mission_speed, reliable)

        self.lidar_pub = self.create_publisher(PoseWithCovarianceStamped, "localization/lidar_pose", 10)
        self.gnss_pub = self.create_publisher(Odometry, "localization/gnss_odom", 10)
        # AMCL'in amcl_pose QoS'u ile ayni (Nav2 BasicNavigator transient_local bekler)
        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.pose_pub = self.create_publisher(PoseWithCovarianceStamped, "localization/pose", latched)
        self.status_pub = self.create_publisher(String, "localization/status", 10)
        self.init_pub = self.create_publisher(PoseWithCovarianceStamped, "initialpose", 10)
        self.speed_pub = self.create_publisher(SpeedLimit, "speed_limit_effective", reliable)
        self.create_timer(0.5, self.on_tick)
        self.last_log = {}

    def now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    def log_once(self, key, text, period=5.0):
        t = self.now()
        if t - self.last_log.get(key, -1e9) >= period:
            self.last_log[key] = t
            self.get_logger().info(text)

    # ------------------------------------------------------------------ girdiler
    def on_fused(self, msg):
        p = msg.pose.pose
        self.arb.update_fused(p.position.x, p.position.y, yaw_of(p.orientation))
        tw = msg.twist.twist
        self.moving = abs(tw.linear.x) > 0.02 or abs(tw.angular.z) > 0.02
        self.fused_msg = msg
        out = PoseWithCovarianceStamped()
        out.header = msg.header
        out.pose = msg.pose
        self.pose_pub.publish(out)

    def on_amcl(self, msg):
        t = self.now()
        c = msg.pose.covariance
        std_xy = math.sqrt(max(c[0], c[7], 0.0))
        std_yaw = math.sqrt(max(c[35], 0.0))
        p = msg.pose.pose.position
        self.amcl_xy = (p.x, p.y)
        d = self.arb.lidar(t, p.x, p.y, std_xy, std_yaw)
        if d.accept:
            out = PoseWithCovarianceStamped()
            out.header = msg.header
            out.pose.pose = msg.pose.pose
            cov = list(c)
            cov[0] = cov[7] = d.std ** 2
            cov[1] = cov[6] = 0.0
            out.pose.covariance = cov
            self.lidar_pub.publish(out)
        else:
            self.log_once("lidar", f"LiDAR reddedildi: {d.reason}")
        if self.arb.should_reseed_lidar(t, self.amcl_xy):
            self.reseed_amcl()

    def on_gps(self, msg):
        t = self.now()
        p = msg.pose.pose.position
        std = math.sqrt(max(msg.pose.covariance[0], msg.pose.covariance[7], 0.0))
        d = self.arb.gnss(t, p.x, p.y, std)
        if d.accept:
            out = Odometry()
            out.header = msg.header
            out.header.frame_id = self.map_frame
            out.child_frame_id = msg.child_frame_id
            out.pose.pose = msg.pose.pose
            cov = [0.0] * 36
            cov[0] = cov[7] = d.std ** 2
            for i in (14, 21, 28, 35):
                cov[i] = 1e6
            out.pose.covariance = cov
            self.gnss_pub.publish(out)
        else:
            self.log_once("gnss", f"GNSS reddedildi: {d.reason}")

    def on_quality(self, msg):
        try:
            self.arb.set_gnss_mode(json.loads(msg.data).get("mode", "NONE"))
        except (ValueError, AttributeError):
            pass

    def on_mission_speed(self, msg):
        self.mission_speed = msg.speed_limit if msg.percentage else 0.0
        self.publish_speed(force=True)

    # ------------------------------------------------------------------ ciktilar
    def reseed_amcl(self):
        if self.fused_msg is None:
            return
        out = PoseWithCovarianceStamped()
        out.header.stamp = self.fused_msg.header.stamp
        out.header.frame_id = self.map_frame
        out.pose.pose = self.fused_msg.pose.pose
        cov = [0.0] * 36
        cov[0] = cov[7] = 0.05 ** 2
        cov[35] = 0.05 ** 2
        out.pose.covariance = cov
        self.init_pub.publish(out)
        p = out.pose.pose.position
        self.get_logger().warn(f"AMCL RTK FIX'ten uzaklasti, fuzyon pozuyla tohumlandi ({p.x:.2f}, {p.y:.2f})")

    def publish_speed(self, force=False):
        val = combine_speed(self.mission_speed, self.loc_speed)
        if force or val != self.last_speed:
            self.last_speed = val
            m = SpeedLimit()
            m.percentage = True
            m.speed_limit = float(val)
            self.speed_pub.publish(m)

    def on_tick(self):
        t = self.now()
        if not self.moving:
            self.arb.hold(t)
        source, speed = self.arb.tick(t)
        if self.prev_source != source:
            self.get_logger().info(f"Konum kaynagi: {self.prev_source} -> {source} "
                                   f"(bolge {self.arb.s.zone}, GNSS {self.arb.s.gnss_mode})")
            self.prev_source = source
        self.loc_speed = speed if speed < 100.0 else 0.0
        self.publish_speed()
        st = self.arb.status(t)
        st["speed_limit"] = self.last_speed
        self.status_pub.publish(String(data=json.dumps(st)))


def main():
    rclpy.init()
    node = LocalizationArbiter()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
