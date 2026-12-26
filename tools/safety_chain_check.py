#!/usr/bin/env python3
"""Hareket guvenlik zinciri denetimi: komut -> command_mux -> cmd_vel -> planar_drive -> GERCEK hiz.

Calisan bir araba simulasyonuna (gorevsiz) baglanir, elle surus girisinden (cmd_vel_teleop) surekli
komut basarken her durumda Gazebo'nun gercek hizini olcer. Yaklasik 1 dakika surer.

  ros2 launch movera_site_akis site.launch.py mode:=navigation surum:=v3 mission:=false traffic:=false gui:=false
  python3 tools/safety_chain_check.py --world movera_v3 [--out safety_chain.yaml]

Sifirlama Nav2 / AMCL'yi eski durumda birakir: denetimden sonra launch yeniden baslatilmali.
Senaryolar: surekli komut, acil durdurma, kaldirma (izinsiz), izin, estop sirasinda izin, NaN, +/-Inf,
bayat komut, Gazebo duraklat / devam, Gazebo sifirlama (saat geri gider). Cikis kodu: hepsi gecerse 0.
"""

import argparse
import json
import math
import subprocess
import sys
import threading
import time

import rclpy
import yaml
from geometry_msgs.msg import Twist
from gz.msgs10.boolean_pb2 import Boolean
from gz.msgs10.world_control_pb2 import WorldControl
from gz.transport13 import Node as GzNode
from nav_msgs.msg import Odometry
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool, Empty, String

STILL, MOVING = 0.03, 0.10      # m/s


class Chain(Node):

    def __init__(self, world, model):
        super().__init__("safety_chain_check", parameter_overrides=[Parameter("use_sim_time", value=True)])
        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.estop = self.create_publisher(Bool, "estop", latched)
        self.manual = self.create_publisher(Bool, "manual_mode", latched)
        self.restart = self.create_publisher(Empty, "motion_restart", 10)
        self.teleop = self.create_publisher(Twist, "cmd_vel_teleop", 10)
        self.speed, self.xy, self.mux, self.samples = 0.0, None, {}, 0
        self.create_subscription(Odometry, "ground_truth/odom", self._truth, 20)
        self.create_subscription(String, "cmd_mux/status", lambda m: setattr(self, "mux", json.loads(m.data)), 10)
        self.cmd, self.sign, self.stop = None, 1.0, False
        self.gz, self.world, self.model, self.results = GzNode(), world, model, []
        self.pump = threading.Thread(target=self._publish, daemon=True)
        self.pump.start()

    def _truth(self, m):
        t, p = m.twist.twist, m.pose.pose.position
        self.speed, self.xy = math.hypot(t.linear.x, t.linear.y), (p.x, p.y)
        self.samples += 1

    def _publish(self):
        while not self.stop:
            if self.cmd is not None:
                m = Twist()
                m.linear.x = self.cmd
                self.teleop.publish(m)
            time.sleep(0.05)

    def drive(self):
        self.sign = -self.sign          # ileri / geri: robot oldugu yerin cevresinde kalir
        self.cmd = 0.25 * self.sign

    def control(self, **kw):
        req = WorldControl()
        if "reset" in kw:
            req.reset.all = True
        else:
            req.pause = kw["pause"]
        ok, rep = self.gz.request(f"/world/{self.world}/control", req, WorldControl, Boolean, 5000)
        return bool(ok and rep.data)

    def peak(self, settle, window=1.0):
        """settle s bekle, sonra window s boyunca en buyuk gercek hiz (duvar saati)."""
        time.sleep(settle)
        end, top, n0 = time.monotonic() + window, 0.0, self.samples
        while time.monotonic() < end:
            top = max(top, self.speed)
            time.sleep(0.01)
        return top if self.samples > n0 else math.nan      # olcum gelmediyse gecersiz

    def check(self, name, value, ok):
        self.results.append({"name": name, "value": round(value, 3) if math.isfinite(value) else None, "ok": bool(ok)})
        print(f"{'GECTI' if ok else 'KALDI'}  {name}: {value:.3f}", flush=True)

    def still(self, name, settle=1.0, window=1.0):
        v = self.peak(settle, window)
        self.check(name, v, v < STILL)

    def moves(self, name):
        v = self.peak(1.0)
        self.check(name, v, v > MOVING)


def scenario(c):
    c.estop.publish(Bool(data=False))
    c.manual.publish(Bool(data=True))
    time.sleep(0.5)
    c.restart.publish(Empty())
    c.drive()
    c.moves("gecerli komut hareket ettirir")
    c.estop.publish(Bool(data=True))
    c.still("acil durdurma: surekli komuta ragmen durur")
    c.restart.publish(Empty())
    c.still("acil durdurma sirasinda izin gecersiz", 0.2)
    c.estop.publish(Bool(data=False))
    c.still("kaldirma tek basina hareket baslatmaz", 0.2, 2.0)
    c.drive()
    c.still("izin yokken yeni komut reddedilir", 0.2)
    c.restart.publish(Empty())
    c.moves("izin + yeni komut hareket ettirir")
    for name, bad in (("NaN", math.nan), ("+Inf", math.inf), ("-Inf", -math.inf)):
        c.cmd = bad
        c.still(f"{name}: durur, onceki komuta donmez")
        c.drive()
        c.moves(f"{name} sonrasi gecerli komut")
    c.cmd = None
    c.still("yayinci susunca bayat komut durur", 2.0)      # 0.5 s zaman asimi + 0.5 s yavaslama rampasi (sim s)
    # duraklat / devam: duraklamadan kalan komut devam edince uygulanmamali
    c.drive()
    c.moves("duraklatma oncesi hareket")
    ok = c.control(pause=True)
    c.cmd = None
    time.sleep(4.0)
    at = c.xy
    ok = c.control(pause=False) and ok
    c.still("duraklat / devam: eski komut surmez", 1.0)
    d = math.dist(at, c.xy)
    c.check("devam sonrasi yol (m)", d, ok and d < 0.25)
    # sifirlama: saat geri gider
    c.drive()
    c.moves("sifirlama oncesi hareket")
    before = c.mux.get("clock_resets", 0)
    c.cmd = None
    ok = c.control(reset=True)
    # 'reset all' sonradan eklenen modelleri siler (ros_gz_sim create ile gelen araba da): yeniden ekle
    time.sleep(1.0)
    subprocess.run(["ros2", "run", "ros_gz_sim", "create", "-world", c.world, "-topic", "robot_description", "-name",
                    c.model, "-x", str(at[0]), "-y", str(at[1]), "-z", "0.02"], capture_output=True, timeout=20)
    c.still("sifirlama sonrasi eklenen robota eski komut uygulanmaz", 2.0, 2.0)
    n = c.mux.get("clock_resets", 0) - before
    c.check("mux saat sifirlamasini gordu", float(n), ok and n >= 1)
    c.drive()
    c.moves("sifirlama sonrasi yeni komut calisir")
    c.cmd = 0.0
    time.sleep(0.5)
    c.cmd = None
    c.manual.publish(Bool(data=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--world", required=True, help="Gazebo dunya adi (movera_v3, movera_akis ...)")
    ap.add_argument("--model", default="movera_cart")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    rclpy.init()
    c = Chain(a.world, a.model)
    ex = SingleThreadedExecutor()
    ex.add_node(c)
    spin = threading.Thread(target=ex.spin, daemon=True)
    spin.start()
    end = time.monotonic() + 20
    while (c.xy is None or not c.mux) and time.monotonic() < end:
        time.sleep(0.1)
    if c.xy is None or not c.mux:
        sys.exit("ground_truth/odom ya da cmd_mux/status gelmiyor")
    scenario(c)
    ok = all(r["ok"] for r in c.results)
    print(f"SAFETY_CHAIN_DONE {sum(r['ok'] for r in c.results)}/{len(c.results)}", flush=True)
    if a.out:
        with open(a.out, "w") as f:
            yaml.safe_dump({"ok": ok, "checks": c.results}, f, sort_keys=False, allow_unicode=True)
    c.stop = True
    c.pump.join()
    ex.shutdown()
    spin.join(2.0)
    rclpy.try_shutdown()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
