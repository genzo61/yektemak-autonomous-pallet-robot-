"""Hafif 2B LiDAR odometrisi (scan matching).

Kose LiDAR'li robotta tek bir ham LiDAR taramasi kullanilir (scan_topic): birlesik
/scan, dort sensorun farkli anlardaki son taramalarini hareket telafisi olmadan
birlestirir ve hiz tahmininde hizla orantili hata uretir. Noktalar sabit sensor
pozuyla govde cercevesine tasinir, robotun kendi govdesi/paleti (exclude_box)
atilir; hava kosulu filtresi (apply_weather) burada da uygulanir.

Ardisik birlesik 360 derece taramalari nokta-nokta ICP ile hizalar ve robotun
govde cercevesindeki hizini (vx, vy, wz) yayinlar. Teker odometrisi yalnizca
ICP baslangic tahmini olarak kullanilir; donus sirasinda isin kaymasini telafi
eder. Eslesme zayifsa (az ortak nokta, buyuk hata) olcum yayinlanmaz.

GNSS kesilince robot_localization icin bagimsiz bir hiz kaynagi saglar
(odom2). ArduPilot modunda EKF3 birincil kaynak kalir; bu topic tanidir.
"""

import json
import math
import os

# numpy'den once: OpenBLAS her cekirdege is parcacigi acip yuk altinda donerek
# bekliyor (3x3 ters matris 3.6 ms, robot basina ~%40 CPU olculdu). Tek is parcacigi.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np  # noqa: E402
import rclpy
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String

from .core import condition_ranges, icp_2d, scan_points


class LidarOdometry(Node):
    def __init__(self):
        super().__init__("lidar_odometry")
        self.declare_parameter("base_frame", "base_footprint")
        self.declare_parameter("scan_topic", "scan_conditioned")
        self.declare_parameter("apply_weather", False)
        self.declare_parameter("exclude_box", [0.0, 0.0, 0.0, 0.0])   # xmin xmax ymin ymax (govde)
        # Sensorun govdeye gore sabit pozu (x, y, yaw). Python TF dinleyicisi yogun /tf
        # akisini ayristirirken robot basina ~%40 CPU yiyordu; poz profilden gelir.
        self.declare_parameter("sensor_pose", [0.0, 0.0, 0.0])
        self.declare_parameter("step", 2)              # her N isindan biri (CPU)
        self.declare_parameter("min_inlier_ratio", 0.5)
        self.declare_parameter("max_rmse", 0.08)
        self.previous = None
        self.last_stamp = None
        self.odom_twist = (0.0, 0.0)
        self.rejected = 0
        self.pub = self.create_publisher(Odometry, "lidar/odometry", 10)
        self.mode, self.seq = "clear", 0
        self.sensor = tuple(float(v) for v in self.get_parameter("sensor_pose").value)
        self.create_subscription(LaserScan, self.get_parameter("scan_topic").value, self.on_scan,
                                 qos_profile_sensor_data)
        if self.get_parameter("apply_weather").value:
            self.create_subscription(String, "/environment/weather", self.on_weather, 10)
        self.create_subscription(Odometry, "odom", self.on_odom, 10)

    def on_odom(self, msg):
        self.odom_twist = (msg.twist.twist.linear.x, msg.twist.twist.angular.z)

    def on_weather(self, msg):
        try:
            mode = json.loads(msg.data).get("mode", "clear")
        except (ValueError, TypeError, AttributeError):
            mode = msg.data
        if mode in ("clear", "rain", "fog"):
            self.mode = mode

    def on_scan(self, msg):
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        ranges = msg.ranges
        if self.mode != "clear":
            ranges = condition_ranges(ranges, self.mode, self.seq)
            self.seq += 1
        points = scan_points(ranges, msg.angle_min, msg.angle_increment, msg.range_min,
                             msg.range_max, int(self.get_parameter("step").value))
        sx, sy, syaw = self.sensor
        c, s_ = math.cos(syaw), math.sin(syaw)
        points = points @ np.array([[c, s_], [-s_, c]]) + (sx, sy)
        box = list(self.get_parameter("exclude_box").value)
        if box[1] > box[0]:
            inside = ((points[:, 0] > box[0]) & (points[:, 0] < box[1])
                      & (points[:, 1] > box[2]) & (points[:, 1] < box[3]))
            points = points[~inside]
        if self.previous is not None:
            dt = stamp - self.last_stamp
            if 0.02 < dt < 1.0:
                self.match(msg, points, dt)
        self.previous, self.last_stamp = points, stamp

    def match(self, msg, points, dt):
        v, w = self.odom_twist
        th0 = w * dt
        init = (v * dt * math.cos(th0 / 2), v * dt * math.sin(th0 / 2), th0)
        dx, dy, dth, inl, rmse, cov = icp_2d(points, self.previous, init)
        if (cov is None or inl < self.get_parameter("min_inlier_ratio").value
                or rmse > self.get_parameter("max_rmse").value):
            self.rejected += 1
            if self.rejected % 50 == 1:
                self.get_logger().warn(f"LiDAR eslesmesi reddedildi (inlier {inl:.2f}, rmse {rmse:.3f})")
            return
        out = Odometry()
        out.header.stamp = msg.header.stamp
        out.header.frame_id = "lidar_odom"
        out.child_frame_id = self.get_parameter("base_frame").value
        out.twist.twist.linear.x = max(-2.5, min(2.5, dx / dt))
        out.twist.twist.linear.y = max(-1.0, min(1.0, dy / dt))
        out.twist.twist.angular.z = max(-2.0, min(2.0, dth / dt))
        # ICP kovaryansi (rmse^2 H^-1, tarama basina) -> hiz kovaryansi; alt sinirli.
        # Koridorda gozlenemeyen eksen kendiliginden buyuk varyans alir.
        floor = (0.01 / dt) ** 2
        for i, j in ((0, 0), (1, 1), (0, 1), (1, 0)):
            out.twist.covariance[i * 6 + j] = float(cov[i, j]) / dt ** 2 + (floor if i == j else 0.0)
        out.twist.covariance[35] = float(cov[2, 2]) / dt ** 2 + (0.002 / dt) ** 2
        self.pub.publish(out)


def main():
    rclpy.init()
    node = LidarOdometry()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()
