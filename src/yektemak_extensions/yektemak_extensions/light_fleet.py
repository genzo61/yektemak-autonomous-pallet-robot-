"""Nav2/Gazebo olmadan 10 robotluk kinematik filo simule eder.

Politika: ilk active_limit robot aktif, digerleri yedek. Yedekler "reserve"
durumunu bildirir; filo yoneticisi bu durumdaki robota gorev atamaz. Sarj
gereken yedekler FIFO kuyruga girer, ayni anda en fazla charger_count robot
sarj olur. Aktif robot bostayken bataryasi battery_low altina duserse en dolu
hazir yedekle yer degistirir. Hazir yedek yoksa filo yoneticisi robotu sarja
yollar ve robot orada (gercek ajan gibi) "charging" olur.
"""

import json
import math

import rclpy
from rclpy.node import Node
from std_msgs.msg import String

from .core import ChargePolicy


class LightFleet(Node):
    def __init__(self):
        super().__init__("light_fleet")
        self.declare_parameter("robots", [f"robot{i}" for i in range(1, 11)])
        self.declare_parameter("homes", [0.0, 10.0, 0.0, 13.0, 0.0, 16.0])
        self.declare_parameter("active_limit", 5)
        self.declare_parameter("charger_count", 3)
        self.declare_parameter("battery_low", 30.0)       # filo yoneticisiyle ayni esik
        self.declare_parameter("battery_ok", 80.0)
        self.declare_parameter("speed", 1.5)              # m/s
        self.declare_parameter("drain_per_m", 0.25)       # %/m (gercek ajanla ayni)
        self.declare_parameter("charge_per_s", 0.6)       # %/s
        g = lambda k: self.get_parameter(k).value        # noqa: E731
        names, raw_homes = g("robots"), g("homes")
        self.low, self.ok, self.speed = g("battery_low"), g("battery_ok"), g("speed")
        self.drain, self.charge = g("drain_per_m"), g("charge_per_s")
        self.policy = ChargePolicy(g("active_limit"), g("charger_count"))
        homes = list(zip(raw_homes[::2], raw_homes[1::2]))
        self.robots = {}
        for i, name in enumerate(names):
            h = homes[i % len(homes)]
            active = i < self.policy.active_limit
            self.robots[name] = {"name": name, "x": float(h[0]), "y": float(h[1]), "yaw": 0.0,
                                 "battery": 95.0 if active else 45.0 + i, "active": active,
                                 "state": "idle" if active else "reserve", "task": None,
                                 "stage": 0, "loaded": False, "pallet": None}
            self.create_subscription(String, f"/{name}/agent/task",
                                     lambda m, n=name: self.on_task(n, m), 10)
            self.create_subscription(String, f"/{name}/agent/cancel",
                                     lambda m, n=name: self.on_cancel(n, m), 10)
        self.status = self.create_publisher(String, "/fleet/robot_status", 50)
        self.result = self.create_publisher(String, "/fleet/task_result", 20)
        self.policy_pub = self.create_publisher(String, "/fleet/light_status", 10)
        self.split = {}
        self.last = self.get_clock().now()
        self.create_timer(0.1, self.tick)

    def on_task(self, name, msg):
        try:
            task = json.loads(msg.data)
        except (ValueError, TypeError):
            return
        r = self.robots[name]
        if not r["active"]:
            # Yarisma: robot yedege gecerken filo sarja yollamis olabilir; zaten sarj tarafinda.
            self.result.publish(String(data=json.dumps({"id": task["id"], "ok": True,
                                                        "message": "yedek robot sarj alaninda"})))
            return
        r["task"], r["stage"], r["state"] = task, 0, "busy"

    def on_cancel(self, name, msg):
        """Guvenli iptal: robot oldugu yerde durur. Yukluyse sonucu picked=True bildirir ve
        (kinematik simde) paleti operator elle indirmis kabul edilir; filo kurtarma alarmi acar."""
        try:
            tid = json.loads(msg.data).get("id")
        except (ValueError, TypeError, AttributeError):
            return
        r = self.robots[name]
        if not r["task"] or r["task"]["id"] != tid:
            return
        self.result.publish(String(data=json.dumps({
            "id": tid, "ok": False, "cancelled": True, "picked": r["loaded"], "pallet": r["pallet"],
            "message": "operator iptal etti", "robot": name})))
        r["task"], r["loaded"], r["pallet"], r["state"] = None, False, None, "idle"

    def target(self, r):
        task = r["task"]
        if task["kind"] == "goto":
            return task["pose"][:2]
        return task["pick_pose"][:2] if r["stage"] == 0 else task["drop_pose"][:2]

    def tick(self):
        now = self.get_clock().now()
        dt = max(0.0, min(0.2, (now - self.last).nanoseconds * 1e-9))
        self.last = now
        self.split = self.policy.classify(list(self.robots.values()))
        charging_slots = set(self.split["charging"])
        for r in self.robots.values():
            if r["task"]:
                tx, ty = self.target(r)
                dx, dy = tx - r["x"], ty - r["y"]
                dist = math.hypot(dx, dy)
                if dist < 0.12:
                    self.arrived(r)
                else:
                    step = min(dist, self.speed * dt)
                    r["yaw"] = math.atan2(dy, dx)
                    r["x"] += step * dx / dist
                    r["y"] += step * dy / dist
                    r["battery"] = max(0.0, r["battery"] - step * self.drain * (1.4 if r["loaded"] else 1.0))
            elif r["state"] == "charging" or r["name"] in charging_slots:
                r["battery"] = min(100.0, r["battery"] + self.charge * dt)
                if r["active"] and r["battery"] >= 99.5:
                    r["state"] = "idle"
        self.balance_reserves()
        self.publish()

    def arrived(self, r):
        task = r["task"]
        if task["kind"] == "transport" and r["stage"] == 0:
            r["stage"], r["loaded"], r["pallet"] = 1, True, task["pick"]
            return
        self.result.publish(String(data=json.dumps({"id": task["id"], "ok": True,
                                                    "pallet": r["pallet"], "message": "hafif simulasyon"})))
        r["task"], r["loaded"], r["pallet"] = None, False, None
        # Sarj istasyonuna giden (goto) aktif robot gercek ajan gibi sarj olur
        at_charger = task["kind"] == "goto" and str(task.get("target", "")).startswith("CH")
        r["state"] = "charging" if at_charger and r["battery"] < 99.5 else "idle"

    def balance_reserves(self):
        idle_low = [r for r in self.robots.values()
                    if r["active"] and not r["task"] and r["battery"] < self.low]
        for low in idle_low:
            ready = max((r for r in self.robots.values() if not r["active"] and r["battery"] >= self.ok),
                        key=lambda x: x["battery"], default=None)
            if ready is None:
                return
            low["active"], low["state"] = False, "reserve"
            ready["active"], ready["state"] = True, "idle"
            ready["x"], ready["y"] = low["x"], low["y"]   # yedek sahaya cikar, dusen robot sarja
            self.get_logger().info(f"{low['name']} (%{low['battery']:.0f}) yedege, "
                                   f"{ready['name']} (%{ready['battery']:.0f}) aktife gecti")

    def step_text(self, r):
        if r["task"]:
            return "Hafif sim gorevde"
        if r["active"]:
            return f"Sarj oluyor (%{r['battery']:.0f})" if r["state"] == "charging" else "Hazir"
        if r["name"] in self.split.get("charging", []):
            return f"Yedek, sarjda (%{r['battery']:.0f})"
        if r["name"] in self.split.get("charge_queue", []):
            return "Yedek, sarj sirasinda"
        return "Yedek, hazir"

    def publish(self):
        self.policy_pub.publish(String(data=json.dumps(self.split)))
        for r in self.robots.values():
            self.status.publish(String(data=json.dumps({
                "robot": r["name"], "state": r["state"], "step": self.step_text(r),
                "battery": round(r["battery"], 2), "x": r["x"], "y": r["y"], "yaw": r["yaw"],
                "loaded": r["loaded"], "pallet": r["pallet"], "estop": False,
                "task_id": r["task"]["id"] if r["task"] else None,
            })))


def main():
    rclpy.init()
    node = LightFleet()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()
