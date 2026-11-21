"""Gazebo'suz uctan uca test icin sahte saat, sahte robot ajanlari ve fleet_manager benzeri
duzenek. Ajan protokolu robot_agent.py ile aynidir: durumda loaded/task_id/last_result,
sonucta ok/picked/cancelled, agent/cancel ile guvenli iptal."""

import os

import yaml

from yektemak_fleet.api_v2 import make_server
from yektemak_fleet.auth import ApiKeys
from yektemak_fleet.events import Subscriber, WebhookSender
from yektemak_fleet.fleet_core import FleetConfig, FleetCore
from yektemak_fleet.fleet_service import FleetService
from yektemak_fleet.fleet_store import FleetStore
from yektemak_fleet.locations import LocationMap

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(HERE, "..", "config")


class Clock:
    """Sim ve duvar saati ayni sahte saat (test icin)."""

    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class FakeAgent:
    """robot_agent'in mesaj protokolunu taklit eder; her bacak `legs` tick surer."""

    def __init__(self, name, x, y, legs=6):
        self.name, self.x, self.y, self.legs = name, x, y, legs
        self.task = None
        self.phase = None
        self.ticks = 0
        self.loaded = False
        self.pallet = None
        self.cancel_id = None
        self.fail_drop = set()          # birakmasi basarisiz olacak gorev id'leri
        self.last_result = None
        self.results = []

    def on_task(self, msg):
        self.task, self.ticks = msg, self.legs
        self.phase = "to_pick" if msg["kind"] == "transport" else "goto"

    def on_cancel(self, cmd):
        if self.task and self.task["id"] == cmd["id"]:
            self.cancel_id = cmd["id"]

    def _finish(self, res):
        res.update(id=self.task["id"], robot=self.name)
        self.results.append(res)
        self.last_result = res
        self.task, self.phase, self.cancel_id = None, None, None

    def step(self):
        if not self.task:
            return
        if self.cancel_id:              # guvenli nokta: her tick
            self._finish({"ok": False, "cancelled": True, "picked": self.loaded,
                          "message": "operator iptal etti"})
            return
        self.ticks -= 1
        if self.ticks > 0:
            return
        if self.phase == "goto":
            self.x, self.y = self.task["pose"][:2]
            self._finish({"ok": True, "message": "ulasildi"})
        elif self.phase == "to_pick":
            self.x, self.y = self.task["pick_pose"][:2]
            self.loaded, self.pallet = True, f"pallet@{self.task['pick']}"
            self.phase, self.ticks = "to_drop", self.legs
        else:
            self.x, self.y = self.task["drop_pose"][:2]
            if self.task["id"] in self.fail_drop:
                self._finish({"ok": False, "picked": True, "message": "birakma noktasi engelli"})
                return                   # palet robotta kalir
            self.loaded, self.pallet = False, None
            self._finish({"ok": True, "message": "tamam"})

    def status(self):
        return {"robot": self.name, "state": "busy" if self.task else "idle", "step": "",
                "battery": 100.0, "x": self.x, "y": self.y, "yaw": 0.0, "loaded": self.loaded,
                "pallet": self.pallet, "estop": False,
                "task_id": self.task["id"] if self.task else None, "last_result": self.last_result}


class Harness:
    """fleet_manager'in yaptigini (zamanlayici, ajan mesajlari, API, webhook) ROS'suz yapar."""

    def __init__(self, db, keys, clock, agents, transport, robots=None, stations="stations.yaml",
                 erp_locations="erp_locations.yaml", max_attempts=20):
        self.db, self.keys, self.clock, self.agents = str(db), keys, clock, agents
        self.transport, self.max_attempts = transport, max_attempts
        self.data = yaml.safe_load(open(os.path.join(CFG, stations)))
        self.robots = robots or {a: "CH_1" for a in agents}
        self.erp_locations = os.path.join(CFG, erp_locations)
        self.boots = 0
        self.start()

    def start(self):
        store = FleetStore(self.db, subscribers=["erp"])
        self.core = FleetCore(self.data["stations"], self.robots, self.data["initial_pallets"], {},
                              FleetConfig(), self.clock, wall_clock=self.clock, mode="erp", store=store,
                              resume_timeout=30.0)
        self.locations = LocationMap.load(self.erp_locations, self.core.stations)
        self.sender = WebhookSender(self.db, [Subscriber("erp", "http://erp/hook", "wh-secret",
                                                         max_attempts=self.max_attempts)],
                                    site=self.locations.site, erp_of=self.locations.erp_of,
                                    clock=self.clock, transport=self.transport, jitter=0.0,
                                    on_dead=self.on_dead)
        self.svc = FleetService(self.core, self.locations, sender=self.sender)
        keys = ApiKeys()
        for name, (key, role) in self.keys.items():
            keys.add_key(key, name, role)
        self.server = make_server(self.svc, keys, "127.0.0.1", 0)
        self.server.start()
        self.boots += 1

    @property
    def api(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}/api/v2"

    def on_dead(self, sub, envelope, err):
        with self.svc.lock:
            self.core.raise_alarm_once("webhook_dead", sub, f"webhook {sub}: {err}")

    def stop(self):
        """Filo yoneticisi sureci oldu (ajanlar calismaya devam eder)."""
        self.server.stop()
        self.sender.stop()
        self.core.store.close()

    def restart(self):
        self.stop()
        self.start()

    def tick(self, dt=0.5):
        with self.svc.lock:
            self.core.tick()
            while self.core.outbox:
                robot, msg = self.core.outbox.pop(0)
                self.agents[robot].on_task(msg)
            while self.core.agent_cmds:
                robot, cmd = self.core.agent_cmds.pop(0)
                self.agents[robot].on_cancel(cmd)
            self.core.estop_changes.clear()
            self.core.hold_changes.clear()
            self.core.sim_actions.clear()
            for a in self.agents.values():
                a.step()
                while a.results:
                    self.core.on_task_result(a.results.pop(0))
                self.core.on_robot_status(a.status())
        self.sender.run_once()           # kilit disinda (alici API'yi cagirabilir)
        self.clock.t += dt
