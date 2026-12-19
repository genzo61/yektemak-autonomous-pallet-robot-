"""Konum bekcisi: robotun kullandigi konum (map -> base TF'i) taramayla tutarli mi, degilse
robotu durdurup yeniden konumlar. Cekirdek movera_localization.scan_match (birim testli).

Akis:
  * Her taramada (rate Hz) gecerli poz, uc noktalarin haritaya dusme oraniyla puanlanir.
    HealthTracker: OK / DEGRADED / LOST / UNKNOWN (acik alanda yeterli yapi yoksa karar yok).
  * localization/health (JSON) -> command_mux: motion_allowed False iken Nav2 komutlari
    tekerlege gitmez; gorev katmani da hedefi iptal edip bekler.
  * LOST ve robot durmus: once son saglam pozun cevresi, olmazsa tum harita aranir. Sonuc
    kesin ise (yeterli skor + belirsizlik yok) AMCL'e initialpose, hibritte ekf_global'e
    set_pose verilir; kisa bir oturma suresinden sonra tekrar puanlanir. Belirsizse robot
    bekler, retry_period'da bir tekrar dener; operator RViz'den '2D Pose Estimate' verebilir.
  * Acilis: ilk kesin karara kadar (INIT) otonom hareket yok. Baslangic pozu yanlissa
    (robot baska yerde acildi) ayni yeniden konumlama calisir; pose_file verilmisse oradaki
    son saglam poz ilk aday olur (gercek robotta kapanip acilma).

  map                  OccupancyGrid (map_server, latched)
  scan                 LaserScan (birlesik)
  odom                 Odometry (durma kontrolu icin hiz)
  initialpose          PoseWithCovarianceStamped (operatorden; kendi yayinimiz da buraya)
  ->
  localization/health  String JSON {state, score, points, motion_allowed, reason, reloc}
  initialpose          AMCL tohumlama
  <set_pose_topic>     (bos degilse) ekf_global set_pose
"""

import json
import math
import os

import numpy as np
import rclpy
import yaml
from geometry_msgs.msg import PoseWithCovarianceStamped
from nav_msgs.msg import OccupancyGrid, Odometry
from rclpy.duration import Duration
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String
from tf2_ros import Buffer, TransformException, TransformListener

from movera_localization.scan_match import (
    LOST, OK, UNKNOWN, HealthConfig, HealthTracker, LikelihoodField, relocalize, scan_points, scores)


def yaw_of(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


class LocalizationGuard(Node):

    def __init__(self):
        super().__init__("localization_guard")
        p = self.declare_parameter
        hc = HealthConfig()
        for k, v in vars(hc).items():
            p(k, v)
        p("map_frame", "map")
        p("base_frame", "base_footprint")
        p("rate", 4.0)
        p("tolerance", 0.15)
        p("auto_relocalize", True)
        p("local_radius", 3.0)
        p("min_reloc_score", 0.75)      # dogru pozda taze tarama ~0.95-1.0 verir
        p("settle_time", 2.0)          # yeniden konumlamadan sonra puanlamadan once bekle (s)
        p("init_unknown_time", 5.0)
        p("init_check_time", 4.0)      # acilista bu kadar OK gelmezse yeniden konumla (s)    # acilista acik alandaysa (UNKNOWN) bu kadar sonra izin ver
        p("retry_period", 10.0)
        p("stationary_speed", 0.03)
        p("set_pose_topic", "")
        p("pose_file", "")             # bos degilse son saglam poz buraya yazilir / acilista okunur
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        for k in vars(hc):
            setattr(hc, k, type(getattr(hc, k))(g(k)))
        self.tracker = HealthTracker(hc)
        self.map_frame, self.base_frame = g("map_frame"), g("base_frame")
        self.tol = float(g("tolerance"))
        self.pose_file = os.path.expanduser(g("pose_file"))

        self.field = None
        self.scan = None
        self.sensor_pose = None
        self.speed = 0.0
        self.phase = "init"            # init | run | settle
        self.phase_t = None
        self.last_ok_pose = self._load_pose()
        self.last_saved = -1e9
        self.last_reloc_try = -1e9
        self.own_initialpose_t = -1e9
        self.reloc_info = None
        self.seed_failed = False
        self.score = None
        self.points = 0
        self.prev_state = None

        self.tf = Buffer()
        self.tf_listener = TransformListener(self.tf, self)
        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(OccupancyGrid, "map", self._on_map, latched)
        self.create_subscription(LaserScan, "scan", self._on_scan, qos_profile_sensor_data)
        self.create_subscription(Odometry, "odom", self._on_odom, 20)
        self.create_subscription(PoseWithCovarianceStamped, "initialpose", self._on_initialpose, 10)
        self.health_pub = self.create_publisher(String, "localization/health", 10)
        self.init_pub = self.create_publisher(PoseWithCovarianceStamped, "initialpose", 10)
        sp = g("set_pose_topic")
        self.set_pose_pub = self.create_publisher(PoseWithCovarianceStamped, sp, 10) if sp else None
        self.create_timer(1.0 / float(g("rate")), self._on_tick)

    # ------------------------------------------------------------------ yardimcilar
    def now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    def _load_pose(self):
        if not self.pose_file or not os.path.exists(self.pose_file):
            return None
        try:
            with open(self.pose_file) as f:
                d = yaml.safe_load(f)
            return (float(d["x"]), float(d["y"]), float(d["yaw"]))
        except (OSError, KeyError, TypeError, ValueError):
            return None

    def _save_pose(self, pose, t):
        if not self.pose_file or t - self.last_saved < 5.0:
            return
        self.last_saved = t
        tmp = self.pose_file + ".tmp"
        os.makedirs(os.path.dirname(self.pose_file) or ".", exist_ok=True)
        with open(tmp, "w") as f:
            yaml.safe_dump({"x": round(pose[0], 3), "y": round(pose[1], 3), "yaw": round(pose[2], 4)}, f)
        os.replace(tmp, self.pose_file)

    def _lookup(self, target, source, stamp=None):
        tr = self.tf.lookup_transform(target, source, stamp or Time(), timeout=Duration(seconds=0.05))
        t = tr.transform
        return (t.translation.x, t.translation.y, yaw_of(t.rotation))

    # ------------------------------------------------------------------ abonelikler
    def _on_map(self, msg):
        info = msg.info
        occ = np.asarray(msg.data, dtype=np.int16).reshape(info.height, info.width)
        self.field = LikelihoodField(occ, info.resolution, (info.origin.position.x, info.origin.position.y))
        self.get_logger().info(f"Harita alindi: {info.width}x{info.height} @ {info.resolution} m")

    def _on_scan(self, msg):
        self.scan = msg

    def _on_odom(self, msg):
        tw = msg.twist.twist
        self.speed = max(math.hypot(tw.linear.x, tw.linear.y), abs(tw.angular.z) * 0.7)

    def _on_initialpose(self, msg):
        if self.now() - self.own_initialpose_t < 0.5:
            return
        p = msg.pose.pose
        given = (p.position.x, p.position.y, yaw_of(p.orientation))
        try:
            cur = self._lookup(self.map_frame, self.base_frame)
        except TransformException:
            cur = None
        if cur is not None and math.hypot(given[0] - cur[0], given[1] - cur[1]) < 0.5 and \
                abs(math.remainder(given[2] - cur[2], 2 * math.pi)) < math.radians(15):
            return      # kucuk duzeltme (hibrit hakemin AMCL'i RTK'ya tohumlamasi): yeniden dogrulama gerekmez
        self.get_logger().info(f"Disaridan baslangic pozu verildi ({given[0]:.2f}, {given[1]:.2f}): dogrulaniyor")
        self._enter_settle()

    def _enter_settle(self):
        self.tracker.reset(UNKNOWN)
        self.phase, self.phase_t = "settle", self.now()

    # ------------------------------------------------------------------ dongu
    def _current(self):
        """(poz, uc noktalar) ya da None."""
        if self.field is None or self.scan is None:
            return None
        s = self.scan
        try:
            if self.sensor_pose is None:
                self.sensor_pose = self._lookup(self.base_frame, s.header.frame_id)
            pose = self._lookup(self.map_frame, self.base_frame, Time.from_msg(s.header.stamp))
        except TransformException:
            try:
                pose = self._lookup(self.map_frame, self.base_frame)
            except TransformException:
                return None
        pts = scan_points(s.ranges, s.angle_min, s.angle_increment, s.range_min, s.range_max,
                          self.sensor_pose, max_points=180)
        return pose, pts

    def _on_tick(self):
        t = self.now()
        cur = self._current()
        if cur is None:
            self._publish(t, None)
            return
        pose, pts = cur
        if self.phase == "settle":
            if t - self.phase_t < float(self.get_parameter("settle_time").value):
                self._publish(t, pose)
                return
            self.phase, self.phase_t = "init", t
        if self.phase_t is None:
            self.phase_t = t
        self.points = len(pts)
        self.score = float(scores(self.field, pts, [pose], self.tol)[0]) if len(pts) else 0.0
        state = self.tracker.update(t, self.score, self.points)
        if state == OK:
            self.seed_failed = False
            self.last_ok_pose = pose
            self._save_pose(pose, t)
            self.phase = "run"
        elif self.phase == "init" and state == UNKNOWN and \
                t - self.phase_t >= float(self.get_parameter("init_unknown_time").value):
            self.phase = "run"
        # acilista baslangic pozu yanlissa skor LOST esiginin ustunde takilabilir: kesin karar
        # gelmediyse init_check_time sonra da yeniden konumla
        stuck_init = self.phase == "init" and state != UNKNOWN and \
            t - self.phase_t >= float(self.get_parameter("init_check_time").value)
        if (state == LOST or stuck_init) and self.get_parameter("auto_relocalize").value:
            self._try_relocalize(t, pose, pts)
        self._publish(t, pose)

    def _try_relocalize(self, t, pose, pts):
        if self.speed > float(self.get_parameter("stationary_speed").value):
            return      # command_mux durduruyor; durunca dene
        if t - self.last_reloc_try < float(self.get_parameter("retry_period").value):
            return
        self.last_reloc_try = t
        # son tohumlamadan sonra hic OK gorulmediyse o tahmin yanlisti: onsel kullanma, tum harita
        prior = None if self.seed_failed else (self.last_ok_pose or pose)
        where = f"onsel ({prior[0]:.2f}, {prior[1]:.2f})" if prior else "tum harita (onceki tohum tutmadi)"
        self.get_logger().warn(f"KONUM KAYBOLDU (skor {self.score:.2f}): yeniden konumlama, {where}")
        res = relocalize(self.field, pts, prior=prior, local_radius=float(self.get_parameter("local_radius").value),
                         tolerance=self.tol, min_score=float(self.get_parameter("min_reloc_score").value))
        self.reloc_info = {"ok": res.ok, "x": round(res.pose[0], 3), "y": round(res.pose[1], 3),
                           "yaw": round(res.pose[2], 3), "score": round(res.score, 3),
                           "second": round(res.second, 3), "reason": res.reason, "t": round(t, 1)}
        if not res.ok:
            self.get_logger().error(f"Yeniden konumlama basarisiz: {res.reason}. Robot bekliyor; "
                                    "operator konum verebilir (2D Pose Estimate).")
            return
        self.get_logger().warn(f"Yeniden konumlandi ({res.reason}): ({res.pose[0]:.2f}, {res.pose[1]:.2f}, "
                               f"{math.degrees(res.pose[2]):.0f} der) skor {res.score:.2f}, "
                               f"ikinci aday {res.second:.2f}")
        self._seed(res.pose)
        self.seed_failed = True       # OK gelince temizlenir
        self._enter_settle()

    def _seed(self, pose):
        m = PoseWithCovarianceStamped()
        m.header.frame_id = self.map_frame
        m.header.stamp = self.get_clock().now().to_msg()
        m.pose.pose.position.x, m.pose.pose.position.y = float(pose[0]), float(pose[1])
        m.pose.pose.orientation.z, m.pose.pose.orientation.w = math.sin(pose[2] / 2), math.cos(pose[2] / 2)
        cov = [0.0] * 36
        cov[0] = cov[7] = 0.1 ** 2
        cov[35] = 0.05 ** 2
        m.pose.covariance = cov
        self.own_initialpose_t = self.now()
        self.init_pub.publish(m)
        if self.set_pose_pub is not None:
            self.set_pose_pub.publish(m)

    def _publish(self, t, pose):
        state = self.tracker.state
        if self.phase == "settle":
            allowed, reason = False, "yeniden konumlandi, oturuyor"
        elif self.phase == "init":
            allowed, reason = False, "acilis: konum dogrulaniyor"
        elif state == LOST:
            allowed, reason = False, "konum kayboldu"
        else:
            allowed, reason = True, ""
        if self.field is None or pose is None:
            allowed, reason = False, "harita / tarama / TF yok"
        label = "INIT" if self.phase == "init" and state != LOST else state
        if self.phase == "settle":
            label = "RELOCALIZING"
        if label != self.prev_state:
            sc = f"{self.score:.2f}" if self.score is not None else "-"
            self.get_logger().info(f"Konum sagligi: {self.prev_state} -> {label} (skor {sc}, {self.points} nokta)")
            self.prev_state = label
        out = {"state": label, "score": None if self.score is None else round(self.score, 3),
               "points": self.points, "motion_allowed": allowed, "reason": reason, "reloc": self.reloc_info}
        if pose is not None:
            out["pose"] = [round(pose[0], 3), round(pose[1], 3), round(pose[2], 3)]
        self.health_pub.publish(String(data=json.dumps(out)))


def main():
    rclpy.init()
    node = LocalizationGuard()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    node.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
