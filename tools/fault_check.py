#!/usr/bin/env python3
"""Hata enjeksiyonu denemesi: otonom katmanin kotu durumlardan kendi basina cikmasi.

  ros2 launch movera_site_mixed site.launch.py gui:=false mission:=false out_dir:=/tmp/f
  python3 tools/fault_check.py --scenario kidnap --out /tmp/f/fault.yaml

Senaryolar (araba home'dan --goal hedefine gider; hata --trigger_x gecilince verilir):
  kidnap       Robot surerken Gazebo'da baska bir yere isinlanir (--to x,y,yaw). Tekerlek
               odometrisi bunu gormez: AMCL eski yerde sanir. Beklenen: bekci LOST der, command_mux
               Nav2'yi keser, robot durur, yeniden konumlanir, hedefe varir.
  kidnap_idle  Robot hareketsizken isinlanir (kapaliyken yeri degisti). Gorev sonra verilir.
  estop        Surerken acil durdurma (--hold s), sonra kaldirma. Beklenen: durma, bekleme boyunca
               hareket yok, kaldirinca hedefe devam.
  manual       Surerken manuel mod: 3 s elle ileri (cmd_vel_teleop), sonra otonoma donus.
  cmd_loss     Surerken komut zinciri kopar: command_mux surecine SIGSTOP (--hold s), sonra SIGCONT.
               Beklenen: tekerlek bekcisi (planar_drive cmd_timeout) robotu durdurur.
  stuck        Robotun 3.5 m onune LiDAR duzleminin (0.24 m) ustunde asili bir kiris (0.28-0.53 m) konur.
               Beklenen: stuck_monitor takilmayi bulur, gecici yasak daire konur, Nav2 etrafindan
               dolanip hedefe varir.
Olculen (gercek konuma gore): tespit / durma suresi, durma mesafesi, bekleme sirasinda en buyuk
hiz, yeniden konumlama hatasi, hedefe varis ve varis hatasi.
"""

import argparse
import json
import math
import os
import subprocess
import threading
import time

import rclpy
from rclpy.parameter import Parameter
import yaml
from geometry_msgs.msg import PoseStamped, Twist
from gz.msgs10.boolean_pb2 import Boolean
from gz.msgs10.entity_factory_pb2 import EntityFactory
from gz.msgs10.pose_pb2 import Pose
from gz.transport13 import Node as GzNode
from nav2_simple_commander.robot_navigator import BasicNavigator, TaskResult
from nav_msgs.msg import Odometry
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool, Empty, String


# LiDAR duzleminin (0.24 m) USTUNDE asili kiris (0.28-0.53 m): 2D LiDAR gormez, govde yuzune
# (0.14-0.40 m) carpar, tekerleklere (ust 0.25 m) degmez. Ornek: raf cikintisi, catal ucu.
BEAM_SDF = """<sdf version='1.9'><model name='hidden_beam'><static>true</static><link name='l'>
<pose>0 0 0.405 0 0 0</pose>
<collision name='c'><geometry><box><size>0.4 1.8 0.25</size></box></geometry></collision>
<visual name='v'><geometry><box><size>0.4 1.8 0.25</size></box></geometry>
<material><diffuse>0.8 0.7 0.1 1</diffuse></material></visual></link></model></sdf>"""


def yaw_of(q):
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def wrap(a):
    return math.atan2(math.sin(a), math.cos(a))


class Probe:
    """Gercek konum + saglik + mux durumu; zaman damgali kayit."""

    def __init__(self, node):
        self.node = node
        self.truth = None
        self.speed = 0.0
        self.health = {}
        self.mux = {}
        self.stuck_events = []
        node.create_subscription(String, "stuck/event", lambda m: self.stuck_events.append(json.loads(m.data)), 10)
        self.events = []
        self.reloc_errors = []     # (konum m, yon derece): yeniden konumlama anindaki gercek konuma gore
        self.last_reloc_t = None
        self.hook = None
        node.create_subscription(Odometry, "ground_truth/odom", self._on_truth, 20)
        node.create_subscription(String, "localization/health", self._on_health, 10)
        node.create_subscription(String, "cmd_mux/status", self._on_mux, 10)

    def now(self):
        return self.node.get_clock().now().nanoseconds * 1e-9

    def _on_truth(self, m):
        p = m.pose.pose
        self.truth = (p.position.x, p.position.y, yaw_of(p.orientation))
        tw = m.twist.twist
        self.speed = math.hypot(tw.linear.x, tw.linear.y)
        if self.hook:
            self.hook()      # durma anini her olcumde yakala (kilit beklerken de)

    def _on_health(self, m):
        h = json.loads(m.data)
        if h.get("state") != self.health.get("state"):
            self.events.append((self.now(), "health", h.get("state"), h.get("score")))
            r = h.get("reloc")
            if h.get("state") == "RELOCALIZING" and self.truth and r and r.get("t") != self.last_reloc_t:
                self.last_reloc_t = r.get("t")
                self.reloc_errors.append((round(math.hypot(r["x"] - self.truth[0], r["y"] - self.truth[1]), 3),
                                          round(math.degrees(abs(wrap(r["yaw"] - self.truth[2]))), 2)))
        self.health = h

    def _on_mux(self, m):
        d = json.loads(m.data)
        if d.get("autonomy_blocked") != self.mux.get("autonomy_blocked"):
            self.events.append((self.now(), "mux", d.get("autonomy_blocked"), d.get("source")))
        self.mux = d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", choices=["kidnap", "kidnap_idle", "estop", "manual", "cmd_loss", "stuck"], required=True)
    ap.add_argument("--world", default="movera_mixed_site")
    ap.add_argument("--model", default="movera_cart")
    ap.add_argument("--goal", default="30.0,-6.0,0.0")
    ap.add_argument("--trigger_x", type=float, default=12.0, help="hata, gercek x bunu gecince verilir")
    ap.add_argument("--to", default="9.0,0.5,1.2", help="kidnap: isinlanma pozu (dunya)")
    ap.add_argument("--hold", type=float, default=8.0, help="estop / cmd_loss suresi (sim s)")
    ap.add_argument("--timeout", type=float, default=420.0, help="hedef icin sure siniri (sim s)")
    ap.add_argument("--localizer", default="robot_localization", help="amcl (localization:=amcl) | robot_localization")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    rclpy.init()
    nav = BasicNavigator(node_name="fault_check")
    nav.set_parameters([Parameter("use_sim_time", value=True)])
    probe = Probe(nav)
    latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    estop_pub = nav.create_publisher(Bool, "estop", latched)
    restart_pub = nav.create_publisher(Empty, "motion_restart", 10)
    manual_pub = nav.create_publisher(Bool, "manual_mode", latched)
    teleop_pub = nav.create_publisher(Twist, "cmd_vel_teleop", 10)
    gz = GzNode()

    def sim_wait(sec, cond=None):
        t0 = probe.now()
        while probe.now() - t0 < sec and rclpy.ok():
            rclpy.spin_once(nav, timeout_sec=0.02)
            if cond and cond():
                return True
        return False

    def teleport(x, y, yaw):
        req = Pose()
        req.name = a.model
        req.position.x, req.position.y, req.position.z = x, y, 0.05
        req.orientation.z, req.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        ok, rep = gz.request(f"/world/{a.world}/set_pose", req, Pose, Boolean, 2000)
        return ok and rep.data

    def goal_pose(g):
        ps = PoseStamped()
        ps.header.frame_id = "map"
        ps.header.stamp = nav.get_clock().now().to_msg()
        ps.pose.position.x, ps.pose.position.y = g[0], g[1]
        ps.pose.orientation.z, ps.pose.orientation.w = math.sin(g[2] / 2), math.cos(g[2] / 2)
        return ps

    nav.waitUntilNav2Active(localizer=a.localizer)
    # bekci acilis dogrulamasi
    sim_wait(60.0, lambda: probe.health.get("state") == "OK" and probe.truth is not None)
    goal = [float(v) for v in a.goal.split(",")]
    res = {"scenario": a.scenario, "goal": goal}
    t_start = probe.now()

    def run_goal(watch=None):
        """Hedefi ver; kilit olursa iptal edip kilit kalkinca tekrar ver (gorev katmani gibi)."""
        deadline = probe.now() + a.timeout
        failures = 0
        while probe.now() < deadline and rclpy.ok():
            sim_wait(120.0, lambda: not probe.mux.get("autonomy_blocked"))
            nav.goToPose(goal_pose(goal))
            interrupted = False
            while not nav.isTaskComplete():
                rclpy.spin_once(nav, timeout_sec=0.02)
                if watch:
                    watch()
                if probe.mux.get("autonomy_blocked"):
                    nav.cancelTask()
                    interrupted = True
                    break
                if probe.now() > deadline:
                    nav.cancelTask()
                    return False
            if not interrupted:
                if nav.getResult() == TaskResult.SUCCEEDED:
                    return True
                # gorev katmani gibi: basarisiz hedef 3 kez tekrar denenir
                failures += 1
                if failures > 3:
                    return False
                nav.clearAllCostmaps()
        return False

    if a.scenario == "kidnap_idle":
        to = [float(v) for v in a.to.split(",")]
        t0 = probe.now()
        teleport(*to)
        res["teleport_to"] = to
        lost = sim_wait(30.0, lambda: probe.health.get("state") in ("LOST", "RELOCALIZING"))
        res["lost_detected_s"] = round(probe.now() - t0, 2) if lost else None
        ok = sim_wait(60.0, lambda: probe.health.get("state") == "OK" and probe.health.get("reloc"))
        res["recovered_s"] = round(probe.now() - t0, 2) if ok else None
        res["reloc"] = probe.health.get("reloc") or {}
        res["reached"] = run_goal()
    else:
        fired = {"t": None, "stop_t": None, "stop_xy": None, "fire_xy": None, "max_v_blocked": 0.0}

        def watch():
            if fired["t"] is None and probe.truth and probe.truth[0] >= a.trigger_x:
                fired["t"] = probe.now()
                fired["fire_xy"] = probe.truth[:2]
                fired["v0"] = probe.speed
                if a.scenario == "kidnap":
                    to = [float(v) for v in a.to.split(",")]
                    teleport(*to)
                    fired["fire_xy"] = tuple(to[:2])
                elif a.scenario == "estop":
                    estop_pub.publish(Bool(data=True))
                elif a.scenario == "manual":
                    manual_pub.publish(Bool(data=True))
                elif a.scenario == "cmd_loss":
                    subprocess.run(["pkill", "-STOP", "-f", "command_mux"], check=False)
                elif a.scenario == "stuck":
                    x, y, yaw = probe.truth
                    req = EntityFactory()
                    req.sdf = BEAM_SDF
                    req.pose.position.x, req.pose.position.y = x + 3.5 * math.cos(yaw), y + 3.5 * math.sin(yaw)
                    req.pose.orientation.z, req.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
                    ok, rep = gz.request(f"/world/{a.world}/create", req, EntityFactory, Boolean, 3000)
                    fired["spawned"] = bool(ok and rep.data)
            if fired["t"] is not None and fired["stop_t"] is None and probe.speed < 0.02 and a.scenario != "stuck":
                fired["stop_t"] = probe.now()
                fired["stop_xy"] = probe.truth[:2]

        probe.hook = lambda: fired["t"] is not None and watch()
        if a.scenario in ("estop", "manual", "cmd_loss"):
            # kilit suresince run_goal beklemede kalir; kaldirma ayri is parcaciginda degil, burada
            def driver():
                while fired["t"] is None and rclpy.ok():
                    time.sleep(0.05)
                t_fire = fired["t"]
                if a.scenario == "manual":
                    # 3 s elle ileri, sonra otonoma don
                    while probe.now() - t_fire < 1.0:
                        time.sleep(0.02)
                    fired["teleop_from"] = probe.truth[:2]
                    while probe.now() - t_fire < 4.0:
                        m = Twist()
                        m.linear.x = 0.3
                        teleop_pub.publish(m)
                        time.sleep(0.05)
                    fired["teleop_to"] = probe.truth[:2]
                    manual_pub.publish(Bool(data=False))
                else:
                    while probe.now() - t_fire < a.hold:
                        if probe.speed > fired["max_v_blocked"] and probe.now() - t_fire > 2.0:
                            fired["max_v_blocked"] = probe.speed
                        time.sleep(0.02)
                    if a.scenario == "estop":
                        estop_pub.publish(Bool(data=False))
                        # kaldirmak tek basina hareket ettirmemeli; hareket ayri izinle baslar
                        t_rel, moved = probe.now(), 0.0
                        while probe.now() - t_rel < 3.0:
                            moved = max(moved, probe.speed)
                            time.sleep(0.02)
                        fired["max_v_released"] = moved
                        restart_pub.publish(Empty())
                    else:
                        subprocess.run(["pkill", "-CONT", "-f", "command_mux"], check=False)
                fired["released_t"] = probe.now()
            threading.Thread(target=driver, daemon=True).start()
        estop_pub.publish(Bool(data=False))
        manual_pub.publish(Bool(data=False))
        res["reached"] = run_goal(watch)
        if fired["t"] is not None:
            res["fired_at_s"] = round(fired["t"] - t_start, 1)
            res["speed_at_fire"] = round(fired.get("v0", 0.0), 2)
            if fired["stop_t"]:
                res["stop_time_s"] = round(fired["stop_t"] - fired["t"], 2)
                res["stop_distance_m"] = round(math.hypot(fired["stop_xy"][0] - fired["fire_xy"][0],
                                                          fired["stop_xy"][1] - fired["fire_xy"][1]), 2)
            if a.scenario in ("estop", "cmd_loss"):
                res["max_speed_while_blocked"] = round(fired["max_v_blocked"], 3)
            if a.scenario == "estop":
                res["max_speed_before_restart_permission"] = round(fired.get("max_v_released", 9.9), 3)
            if a.scenario == "manual" and fired.get("teleop_to"):
                res["teleop_moved_m"] = round(math.hypot(fired["teleop_to"][0] - fired["teleop_from"][0],
                                                         fired["teleop_to"][1] - fired["teleop_from"][1]), 2)
            if a.scenario == "stuck":
                res["spawned"] = fired.get("spawned")
                res["stuck_events"] = probe.stuck_events
                if probe.stuck_events:
                    res["stuck_detected"] = True
            if a.scenario == "kidnap":
                r = probe.health.get("reloc") or {}
                res["reloc"] = r
                lost = [e for e in probe.events if e[1] == "health" and e[2] == "LOST" and e[0] >= fired["t"]]
                res["lost_detected_s"] = round(lost[0][0] - fired["t"], 2) if lost else None
        else:
            res["fired_at_s"] = None
    if probe.truth:
        res["arrival_error_cm"] = round(100 * math.hypot(probe.truth[0] - goal[0], probe.truth[1] - goal[1]), 1)
    if probe.reloc_errors:
        res["reloc_error_m"], res["reloc_yaw_error_deg"] = probe.reloc_errors[-1]
        res["relocalizations"] = len(probe.reloc_errors)
    res["total_s"] = round(probe.now() - t_start, 1)
    # basari olcutu: hedefe varis + senaryoya ozgu kosul
    checks = [bool(res["reached"])]
    if a.scenario in ("kidnap", "kidnap_idle"):
        checks.append(res.get("reloc_error_m") is not None and res["reloc_error_m"] < 0.3)
    if a.scenario in ("estop", "cmd_loss"):
        checks.append(res.get("stop_time_s") is not None and res.get("max_speed_while_blocked", 1.0) < 0.05)
    if a.scenario == "estop":
        checks.append(res.get("max_speed_before_restart_permission", 1.0) < 0.05)
    if a.scenario == "manual":
        checks.append(0.3 < res.get("teleop_moved_m", 0.0) < 1.5)
    if a.scenario == "stuck":
        checks.append(bool(res.get("stuck_detected")))
    res["passed"] = all(checks)
    res["events"] = [[round(e[0] - t_start, 1), e[1], e[2], e[3]] for e in probe.events]
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        yaml.safe_dump(res, f, sort_keys=False)
    print(f"FAULT_CHECK_DONE {a.scenario} passed={res['passed']}", flush=True)
    nav.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
