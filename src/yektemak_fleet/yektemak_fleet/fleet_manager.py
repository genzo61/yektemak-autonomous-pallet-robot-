"""Filo yoneticisi ROS 2 dugumu.

Konular (hepsi std_msgs/String icinde JSON tasir, boylece web paneli rosbridge
ile ek mesaj paketi olmadan konusabilir):

  /fleet/state          (yayin, 2 Hz)   robotlar, gorevler, istasyonlar, kilitler, olaylar
  /fleet/locks          (yayin)         bolge kilit tablosu (ajanlar okur)
  /fleet/command        (abone)         operator komutlari (asagida)
  /fleet/robot_status   (abone)         ajanlarin durum mesajlari
  /fleet/task_result    (abone)         ajanlarin gorev sonuclari
  /fleet/zone_request   (abone)         ajanlarin kilit istekleri
  /<robot>/agent/task   (yayin)         robota atanan gorev
  /<robot>/agent/cancel (yayin)         calisan gorevin guvenli iptali {"cmd": "cancel", "id"}
  /<robot>/agent/estop  (yayin, Bool)   acil durdurma (latched, kalici)

Komut ornekleri:
  {"cmd": "create_task", "pick": "IN_1", "drop": "ST_3", "robot": "auto"}
  {"cmd": "cancel_task", "id": "T4"}
  {"cmd": "goto", "robot": "robot1", "target": "CH_1"}
  {"cmd": "estop", "robot": "all", "on": true}
  {"cmd": "auto", "on": true}
  {"cmd": "dispatch", "on": true}                       (yeniden baslatma sonrasi onay)
  {"cmd": "relocate", "pallet": "pallet_1", "station": "ST_3"}
  {"cmd": "resolve_alarm", "id": 3, "resolution": "kontrol edildi"}

Faz 6: durum sqlite'ta kalici (db_path), ERP icin REST API v2 bu surecte calisir
(api_host:api_port, Bearer anahtar), olaylar webhook/MQTT ile iletilir. Core'a her erisim
servis kilidi altindadir (ROS callback'leri ve HTTP is parcaciklari).
"""

import json
import os
import subprocess
import threading
import time

import rclpy
import yaml
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool, String

from yektemak_fleet.api_v2 import make_server
from yektemak_fleet.auth import Sessions, load_api_keys, load_users
from yektemak_fleet.events import WebhookSender, load_events_config, make_mqtt_transport
from yektemak_fleet.fleet_core import FleetConfig, FleetCore
from yektemak_fleet.fleet_service import FleetService
from yektemak_fleet.fleet_store import FleetStore
from yektemak_fleet.gz_entities import GzEntities
from yektemak_fleet.locations import LocationMap

DEFAULT_DB = os.path.join("~", ".local", "share", "yektemak", "fleet.db")
DEFAULT_EVENTS = os.path.join("~", ".config", "yektemak", "webhooks.yaml")
SIM_ACTIONS_MAX = 200


class FleetManager(Node):

    def __init__(self):
        super().__init__("fleet_manager")
        self.declare_parameter("stations_file", "")
        self.declare_parameter("robots", ["robot1", "robot2"])
        self.declare_parameter("homes", ["CH_1", "CH_2"])
        self.declare_parameter("auto_start", False)
        self.declare_parameter("battery_low", 30.0)
        self.declare_parameter("battery_ok", 80.0)
        self.declare_parameter("auto_process_time", 45.0)
        self.declare_parameter("auto_ship_time", 30.0)
        for z in ("inbound", "storage", "production", "outbound"):
            self.declare_parameter(f"wait_points.{z}", [0.0, 0.0, 0.0])
        # Faz 6: kalicilik, mod, kapasite, ERP API
        self.declare_parameter("db_path", DEFAULT_DB)          # "" = bellek modu (kalicilik yok)
        self.declare_parameter("fresh_db", False)              # demo: acilista veritabanini sil
        self.declare_parameter("mode", "manual")               # manual | auto | erp
        self.declare_parameter("resume_dispatch_on_restore", False)
        self.declare_parameter("resume_timeout", 60.0)
        self.declare_parameter("payload_kg", 0.0)              # robot profili; 0 = sinirsiz
        self.declare_parameter("sync_sim_pallets", False)      # geri yuklemede Gazebo paletlerini hizala
        self.declare_parameter("erp_locations_file", "")
        self.declare_parameter("api_v2", True)
        self.declare_parameter("api_host", "127.0.0.1")
        self.declare_parameter("api_port", 8091)
        self.declare_parameter("cors_origins", "")             # virgulle ayrilmis izinli origin'ler
        self.declare_parameter("api_keys_file", "")            # bos: YEKTEMAK_API_KEYS_FILE / varsayilan
        self.declare_parameter("events_file", "")              # bos: ~/.config/yektemak/webhooks.yaml
        self.declare_parameter("users_file", "")               # panel kullanicilari (bos: varsayilan)
        self.declare_parameter("cookie_secure", False)         # HTTPS arkasinda true

        g = lambda n: self.get_parameter(n).value  # noqa: E731
        data = yaml.safe_load(open(g("stations_file")))
        cfg = FleetConfig(battery_low=g("battery_low"), battery_ok=g("battery_ok"),
                          auto_process_time=g("auto_process_time"), auto_ship_time=g("auto_ship_time"))
        waits = {z: list(g(f"wait_points.{z}")) for z in ("inbound", "storage", "production", "outbound")}
        # Uretilmis istasyon dosyasi bekleme noktalarini da tasiyorsa (liman) onlar gecerli
        waits.update({z: list(v) for z, v in (data.get("wait_points") or {}).items()})
        clock = lambda: self.get_clock().now().nanoseconds * 1e-9  # noqa: E731
        robots = dict(zip(g("robots"), g("homes")))
        payload = float(g("payload_kg"))

        events_cfg = load_events_config(os.path.expanduser(g("events_file") or DEFAULT_EVENTS))
        db = self._open_db(g("db_path"), g("fresh_db"), [s.name for s in events_cfg.subscribers])
        self.core = FleetCore(data["stations"], robots, data.get("initial_pallets", {}), waits, cfg, clock,
                              wall_clock=time.time,
                              capacities={r: payload for r in robots} if payload > 0 else None,
                              mode=g("mode"), store=db,
                              resume_dispatch_on_restore=bool(g("resume_dispatch_on_restore")),
                              resume_timeout=float(g("resume_timeout")))
        if g("auto_start"):
            self.core.set_auto(True)
        self.locations = LocationMap.load(g("erp_locations_file"), self.core.stations)
        self.svc = FleetService(self.core, self.locations)
        self.lock = self.svc.lock
        self.svc.after_estop = self.flush_estop
        self.svc.sim_hook = self._command     # panel: baz istasyonu / hava / engel / aktorler
        # Panel icin senaryo bilgisi: hangi harita, bolge adlari/cerceveleri
        self.meta = {"scenario": data.get("scenario", "factory"), "map": data.get("map", "map"),
                     "zones": data.get("zones"), "base_down": False,
                     "has_gnss": bool(data.get("gnss_zones") is not None),
                     "environment": {"weather": "clear", "actors": True}}
        # Robot ve yuk olculeri (robot profili, launch'ta verilir): panel cizimleri icin
        dims = {"robot_length": 0.80, "robot_width": 0.38, "load_length": 1.20, "load_width": 0.80}
        for k, v in dims.items():
            self.declare_parameter(k, v)
        self.declare_parameter("profile", "small")
        self.meta["dims"] = {k: self.get_parameter(k).value for k in dims}
        self.meta["profile"] = self.get_parameter("profile").value

        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.state_pub = self.create_publisher(String, "/fleet/state", 10)
        self.locks_pub = self.create_publisher(String, "/fleet/locks", latched)
        self.task_pubs = {r: self.create_publisher(String, f"/{r}/agent/task", 10) for r in self.core.robots}
        self.cancel_pubs = {r: self.create_publisher(String, f"/{r}/agent/cancel", 10)
                            for r in self.core.robots}
        self.estop_pubs = {r: self.create_publisher(Bool, f"/{r}/agent/estop", latched)
                           for r in self.core.robots}
        self.hold_pubs = {r: self.create_publisher(Bool, f"/{r}/agent/hold", latched)
                          for r in self.core.robots}
        self.base_pub = self.create_publisher(Bool, "/gnss/base_station_down", latched)
        self.environment_pub = self.create_publisher(String, "/environment/weather", latched)
        self.create_subscription(String, "/fleet/command", self.on_command, 20)
        self.create_subscription(String, "/fleet/robot_status", self.on_status, 50)
        self.create_subscription(String, "/fleet/task_result", self.on_result, 20)
        self.create_subscription(String, "/fleet/zone_request", self.on_zone, 50)
        self.gz = GzEntities(self)
        self.declare_parameter("expected_world_model",
                               "port_yard" if data.get("scenario") == "port" else "factory_building")
        self.world_checked = False

        if self.core.restored and g("sync_sim_pallets"):
            self.sync_sim_pallets()
        self.flush_estop()     # geri yuklenen e-stop'lar latched olarak hemen yayinlanir
        self.sender = self._start_sender(events_cfg)
        self.svc.sender = self.sender
        self.api = self._start_api(g)

        self.create_timer(0.5, self.on_timer)
        self._last_locks = None
        with self.lock:
            self.core.log("Filo yoneticisi basladi" + (" (otomatik uretim acik)" if self.core.auto else "")
                          + f" [mod: {self.core.mode}]")
        self.get_logger().info(f"Filo yoneticisi hazir: {list(self.core.robots)}")

    # ------------------------------------------------------------------ kurulum
    def _open_db(self, path, fresh, subscribers):
        if not path:
            self.get_logger().warn("db_path bos: kalicilik KAPALI (yeniden baslatmada durum kaybolur)")
            return None
        path = os.path.expanduser(path)
        if fresh:
            for p in (path, path + "-wal", path + "-shm"):
                if os.path.exists(p):
                    os.remove(p)
            self.get_logger().warn(f"fresh_db: veritabani silindi ({path})")
        store = FleetStore(path, subscribers=subscribers)
        if not store.integrity_ok():
            raise RuntimeError(f"Veritabani bozuk: {path} (yedekten donun ya da fresh_db:=true)")
        self.get_logger().info(f"Kalici veri: {path} (sema v{store.version})")
        return store

    def _start_sender(self, events_cfg):
        if self.core.store is None or not events_cfg.subscribers:
            return None
        subs = list(events_cfg.subscribers)
        mqtt_publish = None
        if any(s.kind == "mqtt" for s in subs):
            try:
                mqtt_publish = make_mqtt_transport(events_cfg.mqtt)
            except Exception as e:   # noqa: BLE001
                self.get_logger().error(f"MQTT devre disi: {e}")
                subs = [s for s in subs if s.kind != "mqtt"]
        sender = WebhookSender(self.core.store.path, subs, site=self.locations.site,
                               erp_of=self.locations.erp_of, mqtt_publish=mqtt_publish,
                               on_dead=self.on_webhook_dead, log=self._thread_log)
        sender.start()
        self.get_logger().info(f"Olay bildirimi: {[s.name for s in subs]}")
        return sender

    def _start_api(self, g):
        if not g("api_v2"):
            return None
        try:
            keys = load_api_keys(g("api_keys_file") or None)
            users = load_users(g("users_file") or None)
            sessions = Sessions(self.core.store)
            origins = [o.strip() for o in g("cors_origins").split(",") if o.strip()]
            api = make_server(self.svc, keys, g("api_host"), g("api_port"), origins, log=self._thread_log,
                              users=users, sessions=sessions, cookie_secure=bool(g("cookie_secure")))
        except Exception as e:   # noqa: BLE001 (API acilamasa da filo calismaya devam eder)
            self.get_logger().error(f"API v2 KAPALI: {e}")
            return None
        api.start()
        host, port = api.server_address[:2]
        self.get_logger().info(f"Filo REST API v2: http://{host}:{port}/api/v2 ({len(keys)} anahtar, "
                               f"{len(users)} panel kullanicisi)")
        return api

    def _thread_log(self, text, level="info"):
        {"error": self.get_logger().error, "warn": self.get_logger().warn}.get(
            level, self.get_logger().info)(text)

    def on_webhook_dead(self, subscriber, envelope, err):
        with self.lock:
            self.core.raise_alarm_once("webhook_dead", subscriber,
                                       f"Webhook {subscriber}: olay teslim edilemedi ({err}); ERP "
                                       "/api/v2/events ile bosluk doldurmali")

    def sync_sim_pallets(self):
        """Gazebo bastan acildiysa paletler dunya dosyasindaki yerlerinde; kalici kayda hizala."""
        n = 0
        for p in self.core.pallets.values():
            if p.location.startswith("station:"):
                s = self.core.stations[p.location.split(":", 1)[1]]
                self.core.sim_actions.append({"op": "move_pallet", "pallet": p.id,
                                              "x": s.x, "y": s.y, "yaw": s.yaw})
                n += 1
        self.get_logger().info(f"Gazebo palet senkronu: {n} palet kalici konumlarina tasinacak")

    # ------------------------------------------------------------------ gelenler
    @staticmethod
    def _json(msg):
        try:
            return json.loads(msg.data)
        except (ValueError, TypeError):
            return None

    def on_status(self, msg):
        d = self._json(msg)
        if d:
            with self.lock:
                self.core.on_robot_status(d)

    def on_result(self, msg):
        d = self._json(msg)
        if d:
            with self.lock:
                self.core.on_task_result(d)

    def on_zone(self, msg):
        d = self._json(msg)
        if d:
            with self.lock:
                self.core.zone_request(d.get("robot"), d.get("zone"), d.get("op"))
                self.publish_locks(force=True)

    def on_command(self, msg):
        d = self._json(msg)
        if not isinstance(d, dict):
            return
        with self.lock:
            self._command(d)

    def _command(self, d):
        c = self.core
        cmd = d.get("cmd")
        if cmd == "create_task":
            robot = d.get("robot")
            c.create_transport(d.get("pick"), d.get("drop"), None if robot in (None, "", "auto") else robot)
        elif cmd == "cancel_task":
            err = c.cancel(d.get("id"), by="operator")
            if err:
                c.log(f"{d.get('id')} iptal edilemedi: {err}", "warn")
        elif cmd == "goto":
            c.create_goto(d.get("robot"), d.get("target"))
        elif cmd == "estop":
            rej = c.set_estop(d.get("robot", "all"), bool(d.get("on", True)), by="panel")
            if rej:
                c.log(f"Acil durdurma uygulanamadi: {rej}", "warn")
            self.flush_estop()
        elif cmd == "dispatch":
            c.set_dispatch(bool(d.get("on", True)), by="panel")
        elif cmd == "relocate":
            _, rej = c.relocate_pallet(d.get("pallet"), d.get("station"), by="panel", note=d.get("note", ""))
            if rej:
                c.log(f"Palet kaydi yapilamadi: {rej}", "warn")
        elif cmd == "resolve_alarm":
            try:
                _, rej = c.resolve_alarm(int(d.get("id")), d.get("resolution", ""), "panel")
            except (TypeError, ValueError):
                rej = "gecersiz alarm id"
            if rej:
                c.log(f"Alarm cozulemedi: {rej}", "warn")
        elif cmd == "base_station":
            down = bool(d.get("down", True))
            self.base_pub.publish(Bool(data=down))
            self.meta["base_down"] = down
            c.log("RTK baz istasyonu KAPATILDI: robotlar duzeltme alamayacak (FIX -> FLOAT -> SINGLE)"
                  if down else "RTK baz istasyonu tekrar acildi", "warn" if down else "info")
        elif cmd == "auto":
            c.set_auto(bool(d.get("on")))
        elif cmd == "environment":
            weather = d.get("weather")
            if weather in ("clear", "rain", "fog"):
                self.meta["environment"]["weather"] = weather
                self.environment_pub.publish(String(data=json.dumps({"mode": weather})))
                c.log(f"Hava kosulu: {weather}", "warn" if weather != "clear" else "info")
            obstacle = d.get("obstacle")
            if obstacle in ("spawn", "remove"):
                c.log("Guvenlik test engeli " + ("olusturuldu" if obstacle == "spawn" else "kaldirildi"))
            if "actors" in d:
                self.meta["environment"]["actors"] = bool(d["actors"])
                c.log("Hareketli aktorler " + ("acildi" if d["actors"] else "kapatildi"))

    # ------------------------------------------------------------------ periyodik
    def check_world(self):
        """Gazebo'da beklenen dunya gercekten yuklu mu? (Eski bir Gazebo acik kalinca
        robotlar baska dunyaya eklenir; bu durumu panelde acikca goster.)
        Gazebo Harmonic: 'gz model --list' ciktisinda model adina bakilir (arka planda)."""
        if self.world_checked or not self.gz.ready():
            return
        self.world_checked = True
        name = self.get_parameter("expected_world_model").value
        if name:
            threading.Thread(target=self._check_world_models, args=(name,), daemon=True).start()

    def _check_world_models(self, name):
        try:
            out = subprocess.run(["gz", "model", "--list"], capture_output=True, text=True,
                                 timeout=20).stdout
        except (OSError, subprocess.TimeoutExpired) as e:
            self.get_logger().warn(f"Gazebo dunya kontrolu yapilamadi: {e}")
            return
        models = {ln.strip()[2:] for ln in out.splitlines() if ln.strip().startswith("- ")}
        if not models:
            # Kopru hazir ama dunya henuz yuklenmemis olabilir: sahte "yanlis dunya"
            # uyarisi yerine biraz sonra yeniden dene.
            time.sleep(5.0)
            self.world_checked = False
            return
        with self.lock:
            if name not in models:
                self.core.log(f"UYARI: Gazebo'da '{name}' modeli yok, yanlis dunya acik olabilir. "
                              "Tum ROS/Gazebo sureclerini kapatip (pkill -9 -f 'gz sim') "
                              "demoyu yeniden baslatin.", "error")
                self.get_logger().error("Gazebo'da beklenen dunya bulunamadi!")
            else:
                self.core.log("Gazebo dunyasi dogrulandi")

    def flush_estop(self):
        """Core'daki e-stop degisikliklerini hemen (latched) yayinla. HTTP is parcacigindan
        da cagrilir; e-stop zamanlayiciyi beklememeli."""
        with self.lock:
            while self.core.estop_changes:
                robot, on = self.core.estop_changes.pop(0)
                if robot in self.estop_pubs:
                    self.estop_pubs[robot].publish(Bool(data=on))

    def on_timer(self):
        self.check_world()
        with self.lock:
            self.core.tick()
            while self.core.outbox:
                robot, task = self.core.outbox.pop(0)
                self.task_pubs[robot].publish(String(data=json.dumps(task)))
            while self.core.agent_cmds:
                robot, cmd = self.core.agent_cmds.pop(0)
                if robot in self.cancel_pubs:
                    self.cancel_pubs[robot].publish(String(data=json.dumps(cmd)))
            self.flush_estop()
            while self.core.hold_changes:
                robot, on = self.core.hold_changes.pop(0)
                self.hold_pubs[robot].publish(Bool(data=on))
            if self.gz.ready():
                while self.core.sim_actions:
                    self.do_sim_action(self.core.sim_actions.pop(0))
            else:
                # Gazebo yok/hazir degil (hafif filo): bekleyen eylemler sinirli tutulur
                del self.core.sim_actions[:-SIM_ACTIONS_MAX]
            self.publish_locks()
            snap = self.core.snapshot()
            snap.update(self.meta)
            snap["control"] = self.svc.control_view()
            self.state_pub.publish(String(data=json.dumps(snap)))
        if self.sender:
            self.sender.wake()

    def publish_locks(self, force=False):
        s = json.dumps(self.core.locks, sort_keys=True)
        if force or s != self._last_locks or True:
            self.locks_pub.publish(String(data=s))
            self._last_locks = s

    def do_sim_action(self, a):
        if a.get("op") != "move_pallet" or not self.gz.ready():
            return
        self.gz.set_pose(a["pallet"], a["x"], a["y"], 0.02, yaw=a["yaw"])

    def destroy_node(self):
        if self.api:
            self.api.stop()
        if self.sender:
            self.sender.stop()
        if self.core.store is not None:
            with self.lock:
                self.core.store.close()
        super().destroy_node()


def main():
    rclpy.init()
    node = FleetManager()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    except RuntimeError:
        # Humble: SIGINT take_message sirasinda gelirse RuntimeError olarak cikar (kapanis yarisi)
        if rclpy.ok():
            raise
    finally:
        # API/webhook is parcaciklari ve veritabani her durumda duzgun kapanir
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
