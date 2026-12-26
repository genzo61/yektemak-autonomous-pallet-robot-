"""Filo ROS koprusu: ROS 2 konulari <-> filo backend'i (fleet/, FastAPI) WebSocket'i.

Filo mantigi (gorev atama, kilitler, kalicilik, ERP API) ROS'tan bagimsiz `fleet/` surecindedir.
Bu dugum robotlarin ve simulasyonun ROS konularini filoya tasir ve filonun kararlarini ROS'a
yayinlar. Protokol: docs/api/asyncapi.yaml (bridge kanali). Konular eski fleet_manager ile aynidir:

  /fleet/state          (yayin)         filo durumu (filodan, 2 Hz; autopilot/extensions okur)
  /fleet/locks          (yayin, latched) bolge kilit tablosu
  /fleet/command        (abone)         operator komutlari -> filo
  /fleet/robot_status   (abone)         ajan durumlari -> filo
  /fleet/task_result    (abone)         gorev sonuclari -> filo (kopukken tamponlanir)
  /fleet/zone_request   (abone)         kilit istekleri -> filo (kopukken tamponlanir)
  /fleet/metrics|perception|light_status, /<robot>/plan  (abone) -> panel canli verisi
  /<robot>/agent/task, /<robot>/agent/cancel (yayin), /<robot>/agent/estop|hold (Bool, latched)
  /<robot>/agent/restart (Empty, latched DEGIL): acil durdurma sonrasi yeniden baslatma izni
  /gnss/base_station_down (Bool, latched), /environment/weather (latched)

Parametreler: fleet_url (ws://127.0.0.1:8091), bridge_token, robots, expected_world_model.
"""

import asyncio
import collections
import json
import subprocess
import threading
import time

import rclpy
import websockets
from nav_msgs.msg import Path
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool, Empty, String

from movera_fleet_bridge.gz_entities import GzEntities

# Kopukken kaybolmamasi gereken mesajlar (sirali tampon); digerleri (durum, saat, canli) atilir
RELIABLE = {"task_result", "zone_request", "command", "log"}
PENDING_MAX = 1000
LIVE_TOPICS = {"/fleet/metrics": "fleet.metrics", "/fleet/perception": "fleet.perception",
               "/fleet/light_status": "fleet.light_status"}


class FleetBridge(Node):

    def __init__(self):
        super().__init__("fleet_bridge")
        self.declare_parameter("fleet_url", "ws://127.0.0.1:8091")
        self.declare_parameter("bridge_token", "")
        self.declare_parameter("robots", ["robot1", "robot2"])
        self.declare_parameter("expected_world_model", "")
        self.declare_parameter("plan_period", 1.0)
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        self.robots = list(g("robots"))
        url = g("fleet_url").rstrip("/")
        self.url = f"{url}/api/v2/bridge?token={g('bridge_token')}"
        self.plan_period = float(g("plan_period"))

        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.state_pub = self.create_publisher(String, "/fleet/state", 10)
        self.locks_pub = self.create_publisher(String, "/fleet/locks", latched)
        self.task_pubs = {r: self.create_publisher(String, f"/{r}/agent/task", 10) for r in self.robots}
        self.cancel_pubs = {r: self.create_publisher(String, f"/{r}/agent/cancel", 10) for r in self.robots}
        self.estop_pubs = {r: self.create_publisher(Bool, f"/{r}/agent/estop", latched) for r in self.robots}
        self.restart_pubs = {r: self.create_publisher(Empty, f"/{r}/agent/restart", 10) for r in self.robots}
        self.hold_pubs = {r: self.create_publisher(Bool, f"/{r}/agent/hold", latched) for r in self.robots}
        self.base_pub = self.create_publisher(Bool, "/gnss/base_station_down", latched)
        self.environment_pub = self.create_publisher(String, "/environment/weather", latched)

        self.create_subscription(String, "/fleet/command", lambda m: self.forward("command", m), 20)
        self.create_subscription(String, "/fleet/robot_status", lambda m: self.forward("robot_status", m), 50)
        self.create_subscription(String, "/fleet/task_result", lambda m: self.forward("task_result", m), 20)
        self.create_subscription(String, "/fleet/zone_request", lambda m: self.forward("zone_request", m), 50)
        for topic, channel in LIVE_TOPICS.items():
            self.create_subscription(String, topic, lambda m, c=channel: self.forward(c, m), 10)
        self._plan_sent = {}
        for r in self.robots:
            self.create_subscription(Path, f"/{r}/plan", lambda m, r=r: self.on_plan(r, m), 10)

        self.gz = GzEntities(self)
        self.world_name = g("expected_world_model")
        self.world_checked = False
        self.loop = None
        self.outq = None
        self.connected = False
        self.pending = collections.deque(maxlen=PENDING_MAX)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="fleet-bridge-ws", daemon=True)
        self._thread.start()
        self.create_timer(0.1, self.on_timer)
        self.get_logger().info(f"Filo koprusu: {url} ({len(self.robots)} robot)")

    # ------------------------------------------------------------------ ROS -> filo
    def now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    def send(self, msg):
        msg.setdefault("t", round(self.now(), 3))
        with self._lock:
            if not self.connected or self.loop is None:
                if msg["type"] in RELIABLE:
                    self.pending.append(msg)
                return
            loop, q = self.loop, self.outq
        loop.call_soon_threadsafe(q.put_nowait, msg)

    def forward(self, kind, msg):
        try:
            data = json.loads(msg.data)
        except (ValueError, TypeError):
            return
        self.send({"type": kind, "data": data})

    def on_plan(self, robot, msg):
        now = time.monotonic()
        if now - self._plan_sent.get(robot, 0.0) < self.plan_period:
            return
        self._plan_sent[robot] = now
        pts = [[p.pose.position.x, p.pose.position.y] for i, p in enumerate(msg.poses) if i % 4 == 0]
        self.send({"type": "robot.plan", "robot": robot, "data": {"pts": pts}})

    def on_timer(self):
        self.check_world()
        self.send({"type": "clock", "gz_ready": bool(self.gz.ready())})

    def log_to_fleet(self, text, level="info"):
        self.send({"type": "log", "data": {"text": text, "level": level}})

    # ------------------------------------------------------------------ filo -> ROS
    def handle_fleet_msg(self, m):
        kind = m.get("type")
        robot = m.get("robot")
        if kind == "state":
            self.state_pub.publish(String(data=json.dumps(m["data"])))
        elif kind == "locks":
            self.locks_pub.publish(String(data=json.dumps(m["data"], sort_keys=True)))
        elif kind == "agent_task" and robot in self.task_pubs:
            self.task_pubs[robot].publish(String(data=json.dumps(m["data"])))
        elif kind == "agent_cancel" and robot in self.cancel_pubs:
            self.cancel_pubs[robot].publish(String(data=json.dumps(m["data"])))
        elif kind == "estop" and robot in self.estop_pubs:
            self.estop_pubs[robot].publish(Bool(data=bool(m["on"])))
        elif kind == "restart" and robot in self.restart_pubs:
            self.restart_pubs[robot].publish(Empty())
        elif kind == "hold" and robot in self.hold_pubs:
            self.hold_pubs[robot].publish(Bool(data=bool(m["on"])))
        elif kind == "sim":
            cmd = m.get("cmd") or {}
            if cmd.get("cmd") == "base_station":
                self.base_pub.publish(Bool(data=bool(cmd.get("down", True))))
            elif cmd.get("cmd") == "environment" and cmd.get("weather"):
                self.environment_pub.publish(String(data=json.dumps({"mode": cmd["weather"]})))
        elif kind == "sim_action":
            a = m.get("data") or {}
            if a.get("op") == "move_pallet" and self.gz.ready():
                self.gz.set_pose(a["pallet"], a["x"], a["y"], 0.02, yaw=a["yaw"])

    # ------------------------------------------------------------------ WebSocket
    def _run(self):
        asyncio.run(self._main())

    async def _main(self):
        backoff = 0.5
        while not self._stop.is_set():
            try:
                async with websockets.connect(self.url, max_size=None, open_timeout=5,
                                              ping_interval=20, ping_timeout=20) as ws:
                    q = asyncio.Queue()
                    with self._lock:
                        self.loop, self.outq, self.connected = asyncio.get_running_loop(), q, True
                        pending, self.pending = list(self.pending), collections.deque(maxlen=PENDING_MAX)
                    for msg in pending:
                        q.put_nowait(msg)
                    self.get_logger().info("Filo backend'ine baglandi")
                    backoff = 0.5
                    await asyncio.gather(self._sender(ws, q), self._receiver(ws))
            except Exception as e:   # noqa: BLE001 (yeniden baglan)
                if self.connected:
                    self.get_logger().warn(f"Filo baglantisi koptu: {e}")
                else:
                    self.get_logger().warn(f"Filo backend'ine baglanilamiyor ({e}); yeniden denenecek",
                                           throttle_duration_sec=10.0)
            with self._lock:
                self.connected = False
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 5.0)

    async def _sender(self, ws, q):
        while True:
            msg = await q.get()
            await ws.send(json.dumps(msg))

    async def _receiver(self, ws):
        async for text in ws:
            try:
                msg = json.loads(text)
            except ValueError:
                continue
            if isinstance(msg, dict):
                self.handle_fleet_msg(msg)

    # ------------------------------------------------------------------ dunya kontrolu
    def check_world(self):
        """Gazebo'da beklenen dunya gercekten yuklu mu? (Eski bir Gazebo acik kalinca robotlar
        baska dunyaya eklenir; bu durum panelde acikca gosterilir.)"""
        if self.world_checked or not self.world_name or not self.gz.ready():
            return
        self.world_checked = True
        threading.Thread(target=self._check_world_models, args=(self.world_name,), daemon=True).start()

    def _check_world_models(self, name):
        try:
            out = subprocess.run(["gz", "model", "--list"], capture_output=True, text=True, timeout=20).stdout
        except (OSError, subprocess.TimeoutExpired) as e:
            self.get_logger().warn(f"Gazebo dunya kontrolu yapilamadi: {e}")
            return
        models = {ln.strip()[2:] for ln in out.splitlines() if ln.strip().startswith("- ")}
        if not models:
            time.sleep(5.0)          # dunya henuz yuklenmemis olabilir
            self.world_checked = False
            return
        if name not in models:
            self.log_to_fleet(f"UYARI: Gazebo'da '{name}' modeli yok, yanlis dunya acik olabilir. Tum ROS/Gazebo "
                              "sureclerini kapatip (pkill -9 -f 'gz sim') demoyu yeniden baslatin.", "error")
            self.get_logger().error("Gazebo'da beklenen dunya bulunamadi!")
        else:
            self.log_to_fleet("Gazebo dunyasi dogrulandi")

    def destroy_node(self):
        self._stop.set()
        super().destroy_node()


def main():
    rclpy.init()
    node = FleetBridge()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
