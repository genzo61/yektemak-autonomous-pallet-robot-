"""Harita cikarilirken (SLAM pozu, RTK konumu) ciftlerini kaydeder: georef'in girdisi.

Her gnss/fix mesajinda, fix'in zaman damgasindaki map -> base_footprint (SLAM) pozu TF'ten
okunur; RTK konumu sahanin datumuna gore ENU'ya cevrilir. FIX olmayanlar da yazilir
(status sutunu), georef sadece FIX'leri kullanir.

SLAM'in map -> odom'u taramayi isledikten sonra gelir (gercek zamandan yavas simulasyonda
~1 s geride): fix'ler kuyrukta bekler, TF o ana yetisince yazilir, max_wait'ten eskisi atilir.
Bag'den de calisir (ros2 bag play --clock: /clock, /tf, /tf_static, /gnss/fix).

  ros2 run movera_mapping georef_logger --ros-args -p stations_file:=... -p csv:=out/gnss_pairs.csv

CSV: t, map_x, map_y, map_yaw, e, n, status (NavSatStatus: 2 FIX, 1 FLOAT, 0 SINGLE)
"""

import math
import os

import rclpy
from rclpy.executors import ExternalShutdownException
import yaml
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.time import Time
from sensor_msgs.msg import NavSatFix
from tf2_ros import Buffer, TransformException, TransformListener

from movera_gnss.utm import LocalFrame


class GeorefLogger(Node):

    def __init__(self):
        super().__init__("georef_logger")
        p = self.declare_parameter
        p("stations_file", "")
        p("csv", "gnss_pairs.csv")
        p("map_frame", "map")
        p("base_frame", "base_footprint")
        p("max_wait", 5.0)
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        with open(g("stations_file")) as f:
            d = yaml.safe_load(f)["datum"]
        self.frame = LocalFrame(d["lat"], d["lon"])
        self.map_frame, self.base_frame = g("map_frame"), g("base_frame")
        self.tf = Buffer(cache_time=Duration(seconds=30.0))
        self.listener = TransformListener(self.tf, self)
        path = g("csv")
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.out = open(path, "w")
        self.out.write("t,map_x,map_y,map_yaw,e,n,status\n")
        self.n = {0: 0, 1: 0, 2: 0}
        self.missed = 0
        self.max_wait = float(g("max_wait"))
        self.queue = []
        self.create_subscription(NavSatFix, "gnss/fix", self.on_fix, 50)
        self.create_timer(0.1, self.flush_queue)
        self.create_timer(10.0, self.report)

    def on_fix(self, m):
        self.queue.append(m)

    def flush_queue(self):
        now = self.get_clock().now()
        keep = []
        for m in self.queue:
            stamp = Time.from_msg(m.header.stamp)
            if self.tf.can_transform(self.map_frame, self.base_frame, stamp):
                self.write(m, stamp)
            elif (now - stamp).nanoseconds * 1e-9 > self.max_wait:
                self.missed += 1
            else:
                keep.append(m)
        self.queue = keep

    def write(self, m, stamp):
        try:
            tr = self.tf.lookup_transform(self.map_frame, self.base_frame, stamp)
        except TransformException:
            self.missed += 1
            return
        t, q = tr.transform.translation, tr.transform.rotation
        yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        e, n = self.frame.to_local(m.latitude, m.longitude)
        st = int(m.status.status)
        self.out.write(f"{m.header.stamp.sec + m.header.stamp.nanosec * 1e-9:.3f},{t.x:.4f},{t.y:.4f},"
                       f"{yaw:.5f},{e:.4f},{n:.4f},{st}\n")
        self.n[st] = self.n.get(st, 0) + 1

    def report(self):
        self.out.flush()
        self.get_logger().info(f"cift: FIX {self.n.get(2, 0)}, FLOAT {self.n.get(1, 0)}, "
                               f"SINGLE {self.n.get(0, 0)}, TF yok {self.missed}, kuyruk {len(self.queue)}")


def main():
    rclpy.init()
    node = GeorefLogger()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.report()
        node.out.close()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
