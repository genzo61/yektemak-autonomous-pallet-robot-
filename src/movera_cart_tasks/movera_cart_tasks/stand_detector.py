"""Sehpa dedektoru dugumu: birlesik LiDAR taramasinda hedef sehpayi bulur.

Cekirdek: movera_cart_tasks.stand_detection (ROS'suz, testli). Bu dugum sadece sarar:

  scan_dock (LaserScan, base_footprint; govde kutusu cikarilmis)  ->  detect_stand
  stand_detector/target (PoseStamped, abone)  beklenen sehpa pozu = arabanin varacagi poz
      (sehpa merkezi, yon = arabanin giris yonu). Genelde map cercevesinde. Bos frame_id: dur.
  detected_dock_pose (PoseStamped, yayin)  opennav_docking'in dis algilama girdisi; govde
      cercevesinde, tarama zaman damgasiyla. Yalniz guvenilir olcumde yayinlanir
      (en az min_legs ayak, artik < max_rms, ic aciklik bos).
  stand_detector/status (String, JSON)  her taramada: durum, ayak sayisi, artik, engel
  stand_detector/markers (MarkerArray)  RViz: ayaklar ve bulunan sehpa

Bir kez bulunduktan sonra sehpa odom cercevesinde izlenir: sonraki taramalarda beklenen poz
son olcumdur (robot hareket ederken harita konum hatasi araya girmez). track_timeout boyunca
bulunamazsa hedef pozuna geri donulur.
"""

import json
import math
import os

import rclpy
import yaml
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import Point, PoseStamped
from rclpy.duration import Duration
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String
from tf2_ros import Buffer, TransformListener
from visualization_msgs.msg import Marker, MarkerArray

from movera_cart_tasks.stand_detection import DetectorParams, StandGeometry, detect_stand, scan_to_points


def yaw_of(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


def tf_to_xyyaw(tr):
    t = tr.transform
    return t.translation.x, t.translation.y, yaw_of(t.rotation)


def compose(a, b):
    """a * b (2D pozlar)."""
    c, s = math.cos(a[2]), math.sin(a[2])
    return a[0] + c * b[0] - s * b[1], a[1] + s * b[0] + c * b[1], a[2] + b[2]


def inverse(a):
    c, s = math.cos(a[2]), math.sin(a[2])
    return -(c * a[0] + s * a[1]), -(-s * a[0] + c * a[1]), -a[2]


class StandDetector(Node):

    def __init__(self):
        super().__init__("stand_detector")
        p = self.declare_parameter
        p("scan_topic", "scan_dock")
        p("base_frame", "base_footprint")
        p("odom_frame", "odom")
        p("cart_config", "")            # bos: movera_description/config/cart/movera_cart.yaml
        p("min_legs", 3)
        p("max_rms", 0.03)
        p("search_radius", 1.0)
        p("yaw_window_deg", 25.0)
        p("track_timeout", 1.0)
        p("max_range", 8.0)
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        self.base, self.odom = g("base_frame"), g("odom_frame")
        cfg_path = g("cart_config") or os.path.join(
            get_package_share_directory("movera_description"), "config", "cart", "movera_cart.yaml")
        with open(cfg_path) as f:
            self.geom = StandGeometry.from_cart_config(yaml.safe_load(f))
        self.params = DetectorParams(min_legs=int(g("min_legs")), search_radius=float(g("search_radius")),
                                     yaw_window=math.radians(float(g("yaw_window_deg"))),
                                     max_range=float(g("max_range")))
        self.max_rms = float(g("max_rms"))
        self.track_timeout = float(g("track_timeout"))

        self.tf = Buffer()
        self.tfl = TransformListener(self.tf, self)
        self.target = None          # PoseStamped (hedef cercevesinde)
        self.track = None           # (x, y, yaw) odom cercevesinde, son guvenilir olcum
        self.track_time = None

        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(PoseStamped, "stand_detector/target", self.on_target, latched)
        self.create_subscription(LaserScan, g("scan_topic"), self.on_scan, qos_profile_sensor_data)
        self.pub_pose = self.create_publisher(PoseStamped, "detected_dock_pose", 10)
        self.pub_status = self.create_publisher(String, "stand_detector/status", 10)
        self.pub_markers = self.create_publisher(MarkerArray, "stand_detector/markers", 10)
        self.get_logger().info(
            f"Sehpa dedektoru hazir: ayak araligi {self.geom.leg_dx:.2f} x {self.geom.leg_dy:.2f} m, "
            f"en az {self.params.min_legs} ayak, tarama {g('scan_topic')}")

    def on_target(self, msg):
        if not msg.header.frame_id:
            self.target, self.track = None, None
            self.get_logger().info("Hedef temizlendi, dedektor bekliyor")
            return
        self.target, self.track = msg, None
        p = msg.pose.position
        self.get_logger().info(f"Hedef sehpa: {msg.header.frame_id} ({p.x:.2f}, {p.y:.2f}, "
                               f"{math.degrees(yaw_of(msg.pose.orientation)):.1f} derece)")

    def lookup(self, target, source, stamp):
        try:
            return tf_to_xyyaw(self.tf.lookup_transform(target, source, stamp, timeout=Duration(seconds=0.05)))
        except Exception:  # noqa: BLE001
            return None

    def status(self, state, det=None, **extra):
        d = {"state": state}
        if det is not None:
            d.update(legs=det.legs, rms_cm=round(det.rms * 100, 2), obstruction=det.obstruction,
                     x=round(det.x, 3), y=round(det.y, 3), yaw_deg=round(math.degrees(det.yaw), 2))
        d.update(extra)
        self.pub_status.publish(String(data=json.dumps(d)))

    def on_scan(self, scan):
        if self.target is None:
            return
        stamp = Time.from_msg(scan.header.stamp)
        now = self.get_clock().now()
        odom_base = self.lookup(self.odom, self.base, stamp)
        if odom_base is None:
            self.status("no_tf")
            return
        # beklenen poz (govde cercevesinde): izleniyorsa son olcum, degilse hedef
        if self.track is not None and (now - self.track_time).nanoseconds * 1e-9 <= self.track_timeout:
            prior = compose(inverse(odom_base), self.track)
            source = "track"
        else:
            self.track = None
            tgt = self.lookup(self.base, self.target.header.frame_id, stamp)
            if tgt is None:
                self.status("no_tf")
                return
            q = self.target.pose
            prior = compose(tgt, (q.position.x, q.position.y, yaw_of(q.orientation)))
            source = "target"

        pts = scan_to_points(scan.ranges, scan.angle_min, scan.angle_increment, scan.range_min, scan.range_max)
        det = detect_stand(pts, self.geom, self.params, prior=prior)
        if det is None:
            self.status("not_found", prior=source)
            self.markers(scan.header, None)
            return
        self.markers(scan.header, det)
        if det.rms > self.max_rms:
            self.status("poor_fit", det, prior=source)
            return
        if det.obstruction > 0:
            self.status("obstructed", det, prior=source)
            return
        self.track = compose(odom_base, (det.x, det.y, det.yaw))
        self.track_time = now
        out = PoseStamped()
        out.header = scan.header
        out.header.frame_id = self.base
        out.pose.position.x, out.pose.position.y = det.x, det.y
        out.pose.orientation.z, out.pose.orientation.w = math.sin(det.yaw / 2), math.cos(det.yaw / 2)
        self.pub_pose.publish(out)
        self.status("detected", det, prior=source)

    def markers(self, header, det):
        arr = MarkerArray()
        m = Marker()
        m.header = header
        m.header.frame_id = self.base
        m.ns, m.id, m.type = "stand", 0, Marker.LINE_STRIP
        if det is None:
            m.action = Marker.DELETE
            arr.markers.append(m)
            self.pub_markers.publish(arr)
            return
        m.action = Marker.ADD
        m.scale.x = 0.04
        rgb = (0.1, 0.8, 0.2) if det.obstruction == 0 else (0.9, 0.2, 0.1)
        m.color.r, m.color.g, m.color.b, m.color.a = (*rgb, 1.0)
        c, s = math.cos(det.yaw), math.sin(det.yaw)
        hx, hy = self.geom.outer_half
        for lx, ly in ((hx, hy), (hx, -hy), (-hx, -hy), (-hx, hy), (hx, hy)):
            m.points.append(Point(x=det.x + c * lx - s * ly, y=det.y + s * lx + c * ly, z=0.24))
        arr.markers.append(m)
        legs = Marker()
        legs.header = m.header
        legs.ns, legs.id, legs.type, legs.action = "stand", 1, Marker.SPHERE_LIST, Marker.ADD
        legs.scale.x = legs.scale.y = legs.scale.z = 0.12
        legs.color.r, legs.color.g, legs.color.b, legs.color.a = 1.0, 0.6, 0.0, 1.0
        legs.points = [Point(x=x, y=y, z=0.24) for x, y in det.leg_centers]
        arr.markers.append(legs)
        self.pub_markers.publish(arr)


def main():
    rclpy.init()
    node = StandDetector()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
