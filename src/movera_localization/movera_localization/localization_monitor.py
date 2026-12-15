"""Konumlama dogrulugu izleyicisi (sadece simulasyon).

Gercek konum (ground_truth/odom, dunya = harita cercevesi) ile konum tahmini
(TF map -> base_footprint) arasindaki farki olcer ve CSV'ye yazar:

  t, gt_x, gt_y, gt_yaw, est_x, est_y, est_yaw, odom_x, odom_y, err, err_yaw, odom_err,
  amcl_err, gnss_err, source, zone, gnss_mode

odom_err: sadece kayan tekerlek odometrisiyle olusacak hata (karsilastirma icin).
amcl_err / gnss_err: ham AMCL pozu ve ham RTK konumu (navsat ciktisi) hatasi; son 1 s
icinde olcum yoksa bos. Fuzyonun her kaynaga gore kazancini gosterir.
Kapanista ve her 30 s'de bolge/kaynak kirilimli ozet loglanir; localization/error (JSON, 1 Hz).
"""

import csv
import json
import math
import os

import rclpy
from geometry_msgs.msg import PoseWithCovarianceStamped
from nav_msgs.msg import Odometry
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.time import Time
from std_msgs.msg import String
from tf2_ros import Buffer, TransformException, TransformListener

from movera_localization.metrics import ErrorStats


def yaw_of(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def angdiff(a, b):
    return math.atan2(math.sin(a - b), math.cos(a - b))


class LocalizationMonitor(Node):

    def __init__(self):
        super().__init__("localization_monitor")
        p = self.declare_parameter
        p("map_frame", "map")
        p("base_frame", "base_footprint")
        p("csv", "")
        p("rate", 5.0)
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        self.map_frame, self.base_frame = g("map_frame"), g("base_frame")
        self.tf_buf = Buffer()
        self.tf_listener = TransformListener(self.tf_buf, self)
        self.truth = self.odom = None
        self.status = {}
        self.stats = ErrorStats()
        self.odom_stats = ErrorStats()
        self.csv = None
        if g("csv"):
            os.makedirs(os.path.dirname(os.path.abspath(g("csv"))), exist_ok=True)
            self.csv_file = open(g("csv"), "w", newline="")
            self.csv = csv.writer(self.csv_file)
            self.csv.writerow(["t", "gt_x", "gt_y", "gt_yaw", "est_x", "est_y", "est_yaw", "odom_x",
                               "odom_y", "err", "err_yaw", "odom_err", "amcl_err", "gnss_err",
                               "source", "zone", "gnss_mode"])
        self.create_subscription(Odometry, "ground_truth/odom", self.on_truth, 20)
        self.create_subscription(Odometry, "odom", self.on_odom, 20)
        self.create_subscription(String, "localization/status", self.on_status, 10)
        self.create_subscription(PoseWithCovarianceStamped, "amcl_pose", self.on_amcl, 10)
        self.create_subscription(Odometry, "odometry/gps", self.on_gps, 10)
        self.amcl = self.gps = None
        self.err_pub = self.create_publisher(String, "localization/error", 10)
        self.create_timer(1.0 / g("rate"), self.on_sample)
        self.create_timer(1.0, self.on_publish)
        self.create_timer(30.0, self.log_summary)
        self.last = None

    def on_truth(self, msg):
        p = msg.pose.pose
        self.truth = (p.position.x, p.position.y, yaw_of(p.orientation))

    def on_odom(self, msg):
        p = msg.pose.pose
        self.odom = (p.position.x, p.position.y)

    def now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    def on_amcl(self, msg):
        p = msg.pose.pose.position
        self.amcl = (p.x, p.y, self.now())

    def on_gps(self, msg):
        p = msg.pose.pose.position
        self.gps = (p.x, p.y, self.now())

    def src_err(self, m, gx, gy):
        if m is None or self.now() - m[2] > 1.0:
            return ""
        return f"{math.hypot(m[0] - gx, m[1] - gy):.3f}"

    def on_status(self, msg):
        try:
            self.status = json.loads(msg.data)
        except ValueError:
            pass

    def on_sample(self):
        if self.truth is None:
            return
        try:
            tf = self.tf_buf.lookup_transform(self.map_frame, self.base_frame, Time(),
                                              timeout=Duration(seconds=0.0))
        except TransformException:
            return
        tr = tf.transform.translation
        est = (tr.x, tr.y, yaw_of(tf.transform.rotation))
        gx, gy, gyaw = self.truth
        err = math.hypot(est[0] - gx, est[1] - gy)
        err_yaw = abs(angdiff(est[2], gyaw))
        odom_err = math.hypot(self.odom[0] - gx, self.odom[1] - gy) if self.odom else float("nan")
        src, zone, mode = self.status.get("source"), self.status.get("zone"), self.status.get("gnss_mode")
        self.stats.add(err, f"zone:{zone}" if zone else None, f"source:{src}" if src else None)
        if self.odom:
            self.odom_stats.add(odom_err)
        self.last = {"err": round(err, 3), "err_yaw": round(err_yaw, 3), "odom_err": round(odom_err, 3),
                     "source": src, "zone": zone}
        if self.csv:
            t = self.get_clock().now().nanoseconds * 1e-9
            ox, oy = self.odom if self.odom else (float("nan"), float("nan"))
            self.csv.writerow([f"{t:.2f}", f"{gx:.3f}", f"{gy:.3f}", f"{gyaw:.3f}", f"{est[0]:.3f}",
                               f"{est[1]:.3f}", f"{est[2]:.3f}", f"{ox:.3f}", f"{oy:.3f}", f"{err:.3f}",
                               f"{err_yaw:.3f}", f"{odom_err:.3f}", self.src_err(self.amcl, gx, gy),
                               self.src_err(self.gps, gx, gy), src, zone, mode])

    def on_publish(self):
        if self.last:
            self.err_pub.publish(String(data=json.dumps(self.last)))
        if self.csv:
            self.csv_file.flush()

    def log_summary(self):
        s = self.stats.summary()
        if s.get("all"):
            self.get_logger().info("Konum hatasi: " + json.dumps(s))
            self.get_logger().info("Sadece odometri hatasi: " + json.dumps(self.odom_stats.summary().get("all")))

    def close(self):
        self.log_summary()
        if self.csv:
            self.csv_file.close()


def main():
    rclpy.init()
    node = LocalizationMonitor()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.close()
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
