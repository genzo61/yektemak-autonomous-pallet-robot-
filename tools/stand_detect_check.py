#!/usr/bin/env python3
"""Sehpa dedektoru dogruluk denemesi: dedektorun olcumunu Gazebo'daki gercek pozla karsilastirir.

Calisan simulasyona karsi kosulur (araba + scan_merger + stand_detector ayakta olmali):

  ros2 launch movera_site_mixed site.launch.py gui:=false mission:=false
  ros2 run movera_cart_tasks stand_detector --ros-args -p use_sim_time:=true
  python3 tools/stand_detect_check.py --world movera_mixed_site --stand 9 0 0
  python3 tools/stand_detect_check.py --world movera_mixed_site --stand 9 -6.4 0 --via 4.5 -6.4

Adimlar: sehpa eklenir; araba sehpanin onunde birkac hazirlik pozuna (mesafe, yanal kayma,
yon hatasi) gider ve her pozda olcumleri toplar; sonra yavasca sehpanin altina girer ve
hareket halindeyken olcer. Dedektore verilen hedef bilerek 0.3 m / 5 derece kaydirilir
(istasyon kaydinin kaba oldugu durum). Hata: dedektorun pozu, gercek robot pozuyla dunyaya
tasinip sehpanin gercek pozuyla karsilastirilir (harita konum hatasi karismaz).
"""

import argparse
import json
import math
import os
import subprocess
import sys
import time

import numpy as np
import rclpy
from geometry_msgs.msg import PoseStamped
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cart_lift_check import STAND_SDF, Check, gz_pose, wrap  # noqa: E402


class DetCheck(Check):

    def __init__(self):
        super().__init__()
        self.samples = []      # (t, x, y, yaw) dunya cercevesinde, dedektorden
        self.hist = []         # (sim zamani, x, y, yaw) gercek robot pozu
        self.states = []
        self.create_subscription(PoseStamped, "detected_dock_pose", self.on_det, 20)
        self.create_subscription(String, "stand_detector/status", self.on_status, 20)
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.target_pub = self.create_publisher(PoseStamped, "stand_detector/target", latched)

    def on_odom(self, m):
        super().on_odom(m)
        self.hist.append((m.header.stamp.sec + m.header.stamp.nanosec * 1e-9, *self.pose))
        if len(self.hist) > 400:
            del self.hist[:100]

    def on_det(self, m):
        if not self.hist:
            return
        # govde cercevesindeki olcum -> taramanin anindaki gercek robot pozuyla dunya cercevesi
        t = m.header.stamp.sec + m.header.stamp.nanosec * 1e-9
        _, px, py, pyaw = min(self.hist, key=lambda h: abs(h[0] - t))
        x, y = m.pose.position.x, m.pose.position.y
        q = m.pose.orientation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        c, s = math.cos(pyaw), math.sin(pyaw)
        self.samples.append((time.time(), px + c * x - s * y, py + s * x + c * y, wrap(pyaw + yaw)))

    def on_status(self, m):
        self.states.append(json.loads(m.data).get("state"))

    def set_target(self, x, y, yaw, frame="map"):
        t = PoseStamped()
        t.header.frame_id = frame
        t.header.stamp = self.get_clock().now().to_msg()
        t.pose.position.x, t.pose.position.y = x, y
        t.pose.orientation.z, t.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        self.target_pub.publish(t)

    def collect(self, sec):
        self.samples, self.states = [], []
        self.spin_for(sec)
        return list(self.samples), list(self.states)


def stats(samples, truth):
    if not samples:
        return None
    e = np.array([math.hypot(x - truth[0], y - truth[1]) for _, x, y, _ in samples])
    ey = np.array([abs(wrap(yaw - truth[3])) for _, _, _, yaw in samples])
    return e, ey


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--world", required=True)
    ap.add_argument("--stand", nargs=3, type=float, required=True, metavar=("X", "Y", "YAW_DEG"))
    ap.add_argument("--name", default="stand_det")
    ap.add_argument("--dwell", type=float, default=6.0, help="her pozda olcum suresi (s, duvar)")
    ap.add_argument("--via", nargs=2, type=float, action="append", default=[], metavar=("X", "Y"),
                    help="hazirlik pozlarindan once gecilecek ara nokta (engellerden kacmak icin); tekrarlanabilir")
    a = ap.parse_args()

    rclpy.init()
    n = DetCheck()
    log = lambda s: print(s, flush=True)  # noqa: E731
    sx, sy, syaw = a.stand[0], a.stand[1], math.radians(a.stand[2])
    subprocess.run(["ros2", "run", "ros_gz_sim", "create", "-world", a.world, "-file", STAND_SDF,
                    "-name", a.name, "-x", str(sx), "-y", str(sy), "-z", "0.005", "-Y", str(syaw)],
                   capture_output=True, text=True, timeout=60)
    n.wait(lambda: n.pose is not None, 30.0)
    n.spin_for(3.0)
    gx, gy, gz, gyaw = gz_pose(a.name)
    truth = (gx, gy, gz, gyaw)
    # giris yonu: sehpanin x ekseni, arabaya yakin uctan
    x0, y0, _ = n.pose
    yaw_in = syaw if math.cos(math.atan2(sy - y0, sx - x0) - syaw) >= 0 else wrap(syaw + math.pi)
    truth = (gx, gy, gz, wrap(gyaw if abs(wrap(gyaw - yaw_in)) < math.pi / 2 else gyaw + math.pi))
    log(f"sehpa gercek: ({gx:.3f}, {gy:.3f}, {math.degrees(truth[3]):.2f} derece)")
    # kaba hedef: 0.3 m ve 5 derece kaydirilmis
    n.set_target(sx + 0.2, sy - 0.22, wrap(yaw_in + math.radians(5.0)))

    c, s = math.cos(yaw_in), math.sin(yaw_in)
    rows, fails = [], []
    poses = [(3.0, 0.0, 0.0), (3.0, 0.3, 0.0), (3.0, -0.3, 8.0), (2.6, 0.0, -10.0), (4.0, 0.2, 5.0)]

    for vx, vy in a.via:
        if not n.drive_to(vx, vy, n.pose[2], tol=0.05, tol_yaw=0.05):
            fails.append(f"ara nokta {vx},{vy}")

    def true_pose():
        gx, gy, gz, gyaw = gz_pose(a.name)
        return gx, gy, gz, wrap(gyaw if abs(wrap(gyaw - yaw_in)) < math.pi / 2 else gyaw + math.pi)

    for back, lat, dyaw in poses:
        px, py = sx - c * back - s * lat, sy - s * back + c * lat
        if not n.drive_to(px, py, wrap(yaw_in + math.radians(dyaw)), tol=0.03, tol_yaw=0.02):
            rx, ry, ryaw = n.pose
            fails.append(f"poz {back},{lat},{dyaw}")
            log(f"  !! poza varilamadi: araba ({rx:.2f}, {ry:.2f}, {math.degrees(ryaw):.1f}), "
                f"hedef ({px:.2f}, {py:.2f})")
        truth = true_pose()
        drift = math.hypot(truth[0] - gx, truth[1] - gy)
        if drift > 0.005:
            log(f"  !! sehpa yerinden oynadi: {drift * 100:.1f} cm")
        smp, st = n.collect(a.dwell)
        r = stats(smp, truth)
        rate = len(smp) / max(1, len(st))
        if r is None:
            log(f"  {back:.1f} m geride, {lat:+.1f} m yanal, {dyaw:+.0f} derece: OLCUM YOK, durumlar {set(st)}")
            fails.append(f"olcum yok {back},{lat}")
            continue
        e, ey = r
        rows.append((f"{back:.1f} m / {lat:+.1f} m / {dyaw:+.0f} derece", len(smp), rate, e, ey))
        log(f"  {back:.1f} m geride, {lat:+.1f} m yanal, {dyaw:+.0f} derece: {len(smp)} olcum (%{rate * 100:.0f}), "
            f"hata ort {e.mean() * 100:.1f} / maks {e.max() * 100:.1f} cm, yon ort {math.degrees(ey.mean()):.2f} / "
            f"maks {math.degrees(ey.max()):.2f} derece")

    # hazirlik pozundan sehpa altina yavas giris (hareket halinde olcum)
    n.drive_to(sx - c * 3.0, sy - s * 3.0, yaw_in, tol=0.02, tol_yaw=0.01)
    n.samples, n.states = [], []
    ok_in = n.drive_to(sx, sy, yaw_in, vmax=0.15, tol=0.02, tol_yaw=0.01)
    n.spin_for(a.dwell)
    truth = true_pose()
    smp, st = list(n.samples), list(n.states)
    r = stats(smp, truth)
    if not ok_in:
        fails.append("altina giris")
    if r is None:
        fails.append("giriste olcum yok")
        log("  giris: OLCUM YOK")
    else:
        e, ey = r
        rate = len(smp) / max(1, len(st))
        rows.append(("giris (0.15 m/s) + altinda", len(smp), rate, e, ey))
        log(f"  giris + altinda: {len(smp)} olcum (%{rate * 100:.0f}), hata ort {e.mean() * 100:.1f} / "
            f"p95 {np.percentile(e, 95) * 100:.1f} / maks {e.max() * 100:.1f} cm, "
            f"yon maks {math.degrees(ey.max()):.2f} derece; durumlar {sorted(set(st))}")
    # geri cik
    n.drive_to(sx - c * 3.0, sy - s * 3.0, yaw_in, tol=0.03, tol_yaw=0.02)
    n.set_target(0.0, 0.0, 0.0, frame="")

    allerr = np.concatenate([r[3] for r in rows]) if rows else np.array([np.inf])
    log("| poz (geri / yanal / yon) | olcum | oran | ort (cm) | p95 (cm) | maks (cm) | yon maks (derece) |")
    log("|---|---|---|---|---|---|---|")
    for name, k, rate, e, ey in rows:
        log(f"| {name} | {k} | %{rate * 100:.0f} | {e.mean() * 100:.1f} | {np.percentile(e, 95) * 100:.1f} | "
            f"{e.max() * 100:.1f} | {math.degrees(ey.max()):.2f} |")
    ok = not fails and np.percentile(allerr, 95) < 0.03
    p95 = np.percentile(allerr, 95) * 100
    log(("GECTI" if ok else "KALDI: " + ", ".join(fails)) + f" (tum olcumler p95 {p95:.1f} cm)")
    rclpy.shutdown()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
