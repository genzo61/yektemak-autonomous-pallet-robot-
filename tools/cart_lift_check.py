#!/usr/bin/env python3
"""MOVERA Cart kaldirma tablasi denemesi: sehpanin altina gir, kaldir, tasi, birak, cik.

Calisan bir simulasyona karsi kosulur (araba spawn_cart.launch.py ile eklenmis olmali):

  ros2 launch movera_site_mixed site.launch.py mission:=false      # ya da baska bir saha
  python3 tools/cart_lift_check.py --world movera_mixed_site --stand 9 0 0 --carry 9 -5.5 -90

Surus gercek konumla (ground_truth/odom) yapilir: burada olculen tabla ve sehpa, Nav2 degil.
Sehpanin gercek pozu 'gz model -p' ile okunur. Cikti: her adimda sehpa pozu ve yuksekligi,
sonda GECTI / KALDI satiri.
"""

import argparse
import math
import os
import re
import subprocess
import sys
import time

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import Float64MultiArray
from std_srvs.srv import SetBool

STAND_SDF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "movera_gazebo", "models",
                         "movera_cart_stand", "model.sdf")


def wrap(a):
    return math.atan2(math.sin(a), math.cos(a))


def gz_pose(name):
    """'gz model -m <ad> -p' ciktisindan (x, y, z, yaw)."""
    out = subprocess.run(["gz", "model", "-m", name, "-p"], capture_output=True, text=True, timeout=20).stdout
    nums = re.findall(r"\[([^\]]+)\]", out)
    if len(nums) < 2:
        return None
    xyz = [float(v) for v in nums[-2].split()]
    rpy = [float(v) for v in nums[-1].split()]
    return xyz[0], xyz[1], xyz[2], rpy[2]


class Check(Node):

    def __init__(self, cmd_topic="cmd_vel_dock"):
        super().__init__("cart_lift_check")
        self.pose = None
        self.lift = None
        self.create_subscription(Odometry, "ground_truth/odom", self.on_odom, 20)
        self.create_subscription(JointState, "joint_states", self.on_js, 20)
        # command_mux (varsayilan) acikken tekerlek komutu cmd_vel_dock girisinden gider;
        # cart_navigation cmd_mux:=false ise --cmd_topic cmd_vel
        self.cmd = self.create_publisher(Twist, cmd_topic, 10)
        self.lift_pub = self.create_publisher(Float64MultiArray, "lift_controller/commands", 10)
        self.attach = self.create_client(SetBool, "pallet_attacher/attach")

    def on_odom(self, m):
        p, q = m.pose.pose.position, m.pose.pose.orientation
        self.pose = (p.x, p.y, math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z)))

    def on_js(self, m):
        if "lift_deck_joint" in m.name:
            self.lift = m.position[m.name.index("lift_deck_joint")]

    def spin_for(self, sec):
        end = time.time() + sec
        while time.time() < end:
            rclpy.spin_once(self, timeout_sec=0.02)

    def wait(self, cond, timeout):
        end = time.time() + timeout
        while time.time() < end:
            rclpy.spin_once(self, timeout_sec=0.05)
            if cond():
                return True
        return False

    def drive_to(self, x, y, yaw, vmax=0.3, wmax=0.3, tol=0.02, tol_yaw=0.01, timeout=120.0):
        """Dunya cercevesinde poza git (mecanum: govde cercevesinde vx, vy, wz)."""
        end = time.time() + timeout
        while time.time() < end:
            rclpy.spin_once(self, timeout_sec=0.05)
            if self.pose is None:
                continue
            px, py, pyaw = self.pose
            ex, ey, eyaw = x - px, y - py, wrap(yaw - pyaw)
            if math.hypot(ex, ey) < tol and abs(eyaw) < tol_yaw:
                self.cmd.publish(Twist())
                return True
            c, s = math.cos(pyaw), math.sin(pyaw)
            bx, by = c * ex + s * ey, -s * ex + c * ey
            k = min(1.0, vmax / max(1e-6, 0.8 * math.hypot(bx, by)))
            t = Twist()
            t.linear.x, t.linear.y = 0.8 * bx * k, 0.8 * by * k
            t.angular.z = max(-wmax, min(wmax, 1.2 * eyaw))
            self.cmd.publish(t)
        self.cmd.publish(Twist())
        return False

    def set_lift(self, h, timeout=30.0):
        self.lift_pub.publish(Float64MultiArray(data=[h]))
        ok = self.wait(lambda: self.lift is not None and abs(self.lift - h) < 0.003, timeout)
        self.spin_for(1.0)
        return ok

    def call_attach(self, on):
        if not self.attach.wait_for_service(timeout_sec=10.0):
            return False, "servis yok"
        fut = self.attach.call_async(SetBool.Request(data=on))
        rclpy.spin_until_future_complete(self, fut, timeout_sec=10.0)
        r = fut.result()
        return (r.success, r.message) if r else (False, "cevap yok")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--world", required=True)
    ap.add_argument("--stand", nargs=3, type=float, required=True, metavar=("X", "Y", "YAW_DEG"))
    ap.add_argument("--carry", nargs=3, type=float, required=True, metavar=("X", "Y", "YAW_DEG"))
    ap.add_argument("--name", default="stand_1")
    ap.add_argument("--cmd_topic", default="cmd_vel_dock", help="cmd_vel_dock (command_mux) | cmd_vel")
    a = ap.parse_args()

    rclpy.init()
    n = Check(a.cmd_topic)
    log = lambda s: print(s, flush=True)  # noqa: E731
    sx, sy, syaw = a.stand[0], a.stand[1], math.radians(a.stand[2])
    cx, cy, cyaw = a.carry[0], a.carry[1], math.radians(a.carry[2])
    failed = []

    def need(name, cond):
        if not cond:
            failed.append(name)
            log(f"  !! {name}")

    r = subprocess.run(["ros2", "run", "ros_gz_sim", "create", "-world", a.world, "-file", STAND_SDF,
                        "-name", a.name, "-x", str(sx), "-y", str(sy), "-z", "0.005", "-Y", str(syaw)],
                       capture_output=True, text=True, timeout=60)
    log(f"sehpa eklendi ({r.returncode})")
    n.wait(lambda: n.pose is not None and n.lift is not None, 30.0)
    n.spin_for(3.0)
    z_ground = gz_pose(a.name)[2]
    log(f"baslangic: araba {tuple(round(v, 2) for v in n.pose)}, tabla {n.lift:.3f} m, sehpa z {z_ground:.3f}")

    # 1) sehpanin onune, sonra altina: sehpanin uzun (x) ekseni boyunca, arabaya yakin uctan
    x0, y0, _ = n.pose
    yaw_in = syaw if math.cos(math.atan2(sy - y0, sx - x0) - syaw) >= 0 else wrap(syaw + math.pi)
    need("sehpa onune surus", n.drive_to(sx - 3.0 * math.cos(yaw_in), sy - 3.0 * math.sin(yaw_in), yaw_in))
    need("altina giris", n.drive_to(sx, sy, yaw_in, vmax=0.2))
    px, py, pyaw = n.pose
    log(f"altina girildi: hizalama {math.hypot(px - sx, py - sy) * 100:.1f} cm, "
        f"{math.degrees(wrap(pyaw - yaw_in)):.2f} derece")

    # 2) kaldir + kilitle
    t0 = time.time()
    need("tabla 0.06 m", n.set_lift(0.06))
    att = n.call_attach(True)
    need("kilit", att[0])
    st = gz_pose(a.name)
    lift_up = st[2] - z_ground
    log(f"kaldirildi: tabla {n.lift:.3f} m ({time.time() - t0:.1f} s duvar), sehpa yukseldi {lift_up * 100:.1f} cm, "
        f"kilit: {att}")
    need("sehpa 2-6 cm yukseldi", 0.02 < lift_up < 0.06)

    def rel():
        """Sehpanin araba govde cercevesindeki konumu (x, y, yaw)."""
        p = gz_pose(a.name)
        qx, qy, qyaw = n.pose
        dx, dy = p[0] - qx, p[1] - qy
        c, s_ = math.cos(qyaw), math.sin(qyaw)
        return c * dx + s_ * dy, -s_ * dx + c * dy, wrap(p[3] - qyaw)
    rel0 = rel()

    # 3) tasi (mecanum: once yana kay, sonra don)
    need("tasima surusu", n.drive_to(cx, cy, yaw_in, vmax=0.3))
    need("tasima donusu", n.drive_to(cx, cy, cyaw, wmax=0.2))
    st = gz_pose(a.name)
    px, py, pyaw = n.pose
    rel1 = rel()
    slip = math.hypot(rel1[0] - rel0[0], rel1[1] - rel0[1])
    log(f"tasindi: araba ({px:.2f}, {py:.2f}, {math.degrees(pyaw):.1f}), sehpa ({st[0]:.2f}, {st[1]:.2f}, "
        f"{math.degrees(st[3]):.1f}), tasirken kayma {slip * 100:.1f} cm / "
        f"{math.degrees(wrap(rel1[2] - rel0[2])):.2f} derece, sehpa z {st[2] - z_ground:+.3f}")
    need("tasirken kayma < 1 cm", slip < 0.01)

    # 4) indir, kilidi ac, geri cik
    # sehpa bagliyken tabla 0'a inemez: ayaklar tabla ~0.02 m'deyken yere basar. Once yere koy,
    # kilidi ac, sonra tablayi tamamen indir.
    n.lift_pub.publish(Float64MultiArray(data=[0.0]))
    need("sehpa yere kondu", n.wait(lambda: n.lift < 0.025, 15.0))
    n.spin_for(1.0)
    det = n.call_attach(False)
    need("kilit acma", det[0])
    need("tabla 0 m", n.set_lift(0.0))
    n.spin_for(2.0)
    st = gz_pose(a.name)
    log(f"birakildi: sehpa ({st[0]:.2f}, {st[1]:.2f}, {math.degrees(st[3]):.1f}), z {st[2] - z_ground:+.3f}, "
        f"kilit acma: {det}")
    need("sehpa yere indi", abs(st[2] - z_ground) < 0.01)
    px, py, pyaw = n.pose
    need("geri cikis", n.drive_to(px - 3.0 * math.cos(pyaw), py - 3.0 * math.sin(pyaw), pyaw))
    st2 = gz_pose(a.name)
    moved = math.hypot(st2[0] - st[0], st2[1] - st[1])
    log(f"cikildi: sehpa cikista {moved * 100:.1f} cm surüklendi")
    need("sehpa surüklenmedi (< 2 cm)", moved < 0.02)
    err = math.hypot(st2[0] - cx, st2[1] - cy)
    log(f"sehpa hedefe gore {err * 100:.1f} cm, {math.degrees(wrap(st2[3] - cyaw)):.1f} derece")
    log("GECTI" if not failed else "KALDI: " + ", ".join(failed))
    rclpy.shutdown()
    sys.exit(0 if not failed else 1)


if __name__ == "__main__":
    main()
