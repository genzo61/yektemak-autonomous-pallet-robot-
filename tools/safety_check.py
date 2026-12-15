#!/usr/bin/env python3
"""Guvenlik katmani denemesi: avluda arabanin yoluna yaya cikar ya da ani engel konur.

  ros2 launch movera_site_mixed site.launch.py gui:=false mission:=false out_dir:=/tmp/s [safety:=false]
  python3 tools/safety_check.py --scenario cross --out /tmp/s/safety_cross.yaml

Araba depodan (home) avludaki hedefe (38, 0) gider; avluda 0.8 m/s ile dogu yonunde surer.
  cross  Yaya (r 0.25 m silindir) yolun 4 m guneyinden 1.2 m/s ile kuzeye yurur. Araba yayanin
         gecis cizgisine 4 m kala tetiklenir (--trigger): yaya yol cizgisine arabanin on tamponuyla
         ayni anda varir. Yaya durmaz, yolu kesip 4 m kuzeye gecer.
  block  Arabanin 4.5 m onune (on tampondan ~3.3 m) aniden bir palet yigini (1.2 x 1.0 m) konur ve
         kalir. Araba durup etrafindan yeni yol bulmali ve hedefe varmali.
Olculen: robot govdesi (2.4 x 1.4 m, gercek poz) ile engel arasindaki en kucuk bosluk, temas,
engel yakinken en kucuk hiz, collision_monitor eylemleri, hedefe varis. Govde/daire boslugu
movera_tasks.trial_metrics icinde (birim testli).
"""

import argparse
import math
import os
import threading

import rclpy
import rclpy.executors
import rclpy.parameter
import yaml
from gz.msgs10.boolean_pb2 import Boolean
from gz.msgs10.entity_factory_pb2 import EntityFactory
from gz.msgs10.pose_pb2 import Pose
from gz.transport13 import Node as GzNode
from geometry_msgs.msg import PoseStamped
from movera_tasks.trial_metrics import rect_circle_clearance
from nav2_msgs.msg import CollisionMonitorState
from nav2_simple_commander.robot_navigator import BasicNavigator, TaskResult
from nav_msgs.msg import Odometry

BODY_HALF = (1.2, 0.7)       # govde 2.4 x 1.4 m (movera_cart.yaml body)
GOAL = (38.0, 0.0, 0.0)
ACTIONS = {0: "yok", 1: "dur", 2: "yavasla", 3: "yaklasma", 4: "sinirla"}  # CollisionMonitorState

PED_SDF = """<sdf version='1.9'><model name='{name}'><static>true</static><link name='l'>
<collision name='c'><geometry><cylinder><radius>{r}</radius><length>1.8</length></cylinder></geometry></collision>
<visual name='v'><geometry><cylinder><radius>{r}</radius><length>1.8</length></cylinder></geometry>
<material><diffuse>0.9 0.3 0.1 1</diffuse></material></visual></link></model></sdf>"""
BOX_SDF = """<sdf version='1.9'><model name='{name}'><static>true</static><link name='l'>
<collision name='c'><geometry><box><size>{sx} {sy} 1.0</size></box></geometry></collision>
<visual name='v'><geometry><box><size>{sx} {sy} 1.0</size></box></geometry>
<material><diffuse>0.6 0.45 0.25 1</diffuse></material></visual></link></model></sdf>"""


class Gz:
    def __init__(self, world):
        self.node = GzNode()
        self.world = world

    def create(self, sdf, x, y, z):
        req = EntityFactory()
        req.sdf = sdf
        req.pose.position.x, req.pose.position.y, req.pose.position.z = x, y, z
        ok, rep = self.node.request(f"/world/{self.world}/create", req, EntityFactory, Boolean, 3000)
        return ok and rep.data

    def move(self, name, x, y, z):
        req = Pose()
        req.name = name
        req.position.x, req.position.y, req.position.z = x, y, z
        req.orientation.w = 1.0
        ok, _ = self.node.request(f"/world/{self.world}/set_pose", req, Pose, Boolean, 500)
        return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", choices=["cross", "block"], required=True)
    ap.add_argument("--world", default="movera_mixed_site")
    ap.add_argument("--out", required=True)
    ap.add_argument("--trigger", type=float, default=4.0,
                    help="cross: araba merkezi yayanin gecis cizgisine bu kadar kala yaya yurumeye baslar (m)")
    ap.add_argument("--timeout", type=float, default=240.0, help="hedef icin sure siniri (sim s)")
    a = ap.parse_args()

    rclpy.init()
    nav = BasicNavigator(node_name="safety_check")
    # Gozlem dugumu ayri yurutucude doner (BasicNavigator kendi dugumunu kendisi dondurur)
    obs = rclpy.create_node("safety_check_obs",
                            parameter_overrides=[rclpy.parameter.Parameter("use_sim_time", value=True)])

    def now():                       # simulasyon saati: yaya hizi sim zamanina gore
        return obs.get_clock().now().nanoseconds * 1e-9
    gz = Gz(a.world)
    state = {"pose": None, "speed": 0.0, "action": 0, "actions": {}}
    lock = threading.Lock()

    def on_odom(m):
        q = m.pose.pose.orientation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        with lock:
            state["pose"] = (m.pose.pose.position.x, m.pose.pose.position.y, yaw)
            state["speed"] = math.hypot(m.twist.twist.linear.x, m.twist.twist.linear.y)

    def on_cm(m):
        with lock:
            state["action"] = m.action_type
            if m.action_type:
                key = f"{ACTIONS.get(m.action_type, m.action_type)}:{m.polygon_name}"
                state["actions"][key] = state["actions"].get(key, 0) + 1

    obs.create_subscription(Odometry, "ground_truth/odom", on_odom, 20)
    obs.create_subscription(CollisionMonitorState, "collision_monitor_state", on_cm, 10)
    executor = rclpy.executors.SingleThreadedExecutor()
    executor.add_node(obs)
    threading.Thread(target=executor.spin, daemon=True).start()
    nav.waitUntilNav2Active(localizer="robot_localization")

    if a.scenario == "cross":
        name, r, cross_x = "pedestrian", 0.25, 31.0
        obstacle = {"name": name, "radius": r}
        start = (cross_x, -4.0)
        gz.create(PED_SDF.format(name=name, r=r), start[0], start[1], 0.9)
    else:
        name, r = "pallet_stack", math.hypot(0.6, 0.5)   # kutuyu cevreleyen daire (bosluk icin temkinli)
        obstacle = {"name": name, "radius": r}
        start = (60.0, 60.0)                              # sahne disinda bekler
        gz.create(BOX_SDF.format(name=name, sx=1.2, sy=1.0), start[0], start[1], 0.5)

    goal = PoseStamped()
    goal.header.frame_id = "map"
    goal.header.stamp = nav.get_clock().now().to_msg()
    goal.pose.position.x, goal.pose.position.y = GOAL[0], GOAL[1]
    goal.pose.orientation.w = 1.0
    nav.goToPose(goal)

    ox, oy = start
    triggered = False
    t_trig = None
    min_clear, min_speed_near, samples = 1e9, None, 0
    t0 = now()
    while not nav.isTaskComplete():
        threading.Event().wait(0.05)
        with lock:
            pose, speed = state["pose"], state["speed"]
        if pose is None:
            continue
        if not triggered:
            if a.scenario == "cross" and pose[0] > cross_x - a.trigger and abs(pose[1]) < 2.0:
                triggered, t_trig = True, now()
            elif a.scenario == "block" and pose[0] > 24.0 and abs(pose[1]) < 2.0:
                ox, oy = pose[0] + 4.5, pose[1]          # yolun uzerine (dogu), govde yonunden bagimsiz
                gz.move(name, ox, oy, 0.5)
                triggered, t_trig = True, now()
        if triggered and a.scenario == "cross":
            oy = min(4.0, start[1] + 1.2 * (now() - t_trig))
            gz.move(name, ox, oy, 0.9)
        if triggered:
            c = rect_circle_clearance(pose[0], pose[1], pose[2], BODY_HALF[0], BODY_HALF[1], ox, oy, r)
            min_clear = min(min_clear, c)
            if c < 1.5:
                min_speed_near = speed if min_speed_near is None else min(min_speed_near, speed)
            samples += 1
        if now() - t0 > a.timeout:
            nav.cancelTask()
            break
    result = nav.getResult()
    with lock:
        pose = state["pose"]
        actions = dict(state["actions"])
    out = {
        "scenario": a.scenario,
        "obstacle": obstacle,
        "triggered": triggered,
        "result": str(result).split(".")[-1],
        "reached": result == TaskResult.SUCCEEDED,
        "duration_s": round(now() - t0, 1),
        "goal_error_m": round(math.hypot(pose[0] - GOAL[0], pose[1] - GOAL[1]), 3) if pose else None,
        "min_clearance_m": round(min_clear, 3) if triggered else None,
        "contact": bool(triggered and min_clear <= 0.0),
        "min_speed_near_mps": None if min_speed_near is None else round(min_speed_near, 3),
        "collision_monitor_actions": actions,
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        yaml.safe_dump(out, f, sort_keys=False, allow_unicode=True)
    print(yaml.safe_dump(out, sort_keys=False, allow_unicode=True), flush=True)
    print("SAFETY_CHECK_DONE", flush=True)
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
