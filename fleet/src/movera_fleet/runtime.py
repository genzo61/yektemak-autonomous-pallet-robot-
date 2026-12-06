"""Filo calisma zamani: core + servis + kalicilik + olay gondericisi + periyodik tick.

Eski fleet_manager ROS dugumunun ROS'tan bagimsiz kismi. ROS ile konusma ROS koprusu
(src/.../fleet_bridge) uzerinden `/api/v2/bridge` WebSocket'i ile olur:

  kopru -> filo : clock, robot_status, task_result, zone_request, command, live, log, gz
  filo -> kopru : agent_task, agent_cancel, estop, hold, locks, state, sim, sim_action

Butun core erisimi servis kilidi (svc.lock) altindadir.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

import yaml

from movera_fleet.auth import Sessions, load_api_keys, load_users
from movera_fleet.events import WebhookSender, build_envelope, load_events_config, make_mqtt_transport
from movera_fleet.fleet_core import FleetConfig, FleetCore
from movera_fleet.fleet_service import FleetService
from movera_fleet.fleet_store import FleetStore
from movera_fleet.hub import Hub
from movera_fleet.intelligence import Intelligence
from movera_fleet.locations import LocationMap
from movera_fleet.settings import DEFAULT_EVENTS, ZONES, FleetSettings

log = logging.getLogger("movera_fleet")

SIM_ACTIONS_MAX = 200
INSIGHTS_SAVE_TICKS = 600  # ongoru durumu ~5 dakikada bir diske (tick 0.5 s)
LIVE_CHANNELS = {"robot.plan", "fleet.metrics", "fleet.perception", "fleet.light_status"}


class BridgeClock:
    """Kopruden gelen simulasyon saati; simulasyon yeniden baslarsa (saat geri giderse) filo
    saati monoton kalsin diye ofset eklenir."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.raw = 0.0
        self.offset = 0.0
        self.seen = False

    def update(self, t: float) -> None:
        with self._lock:
            if self.seen and t + 1.0 < self.raw:
                self.offset += self.raw - t
            self.raw, self.seen = float(t), True

    def __call__(self) -> float:
        with self._lock:
            return self.offset + self.raw


class FleetRuntime:
    def __init__(self, settings: FleetSettings):
        self.settings = s = settings
        self.live = Hub()  # panel / mobil WebSocket'i
        self.to_bridge = Hub()  # ROS koprusu
        self.bridge_clock = BridgeClock()
        self.gz_ready = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_seq = 0

        data = yaml.safe_load(open(os.path.expanduser(s.stations_file)))
        cfg = FleetConfig(
            battery_low=s.battery_low,
            battery_ok=s.battery_ok,
            auto_process_time=s.auto_process_time,
            auto_ship_time=s.auto_ship_time,
        )
        waits = {z: list(s.wait_points.get(z, [0.0, 0.0, 0.0])) for z in ZONES}
        waits.update({z: list(v) for z, v in (data.get("wait_points") or {}).items()})
        clock = self.bridge_clock if s.clock == "bridge" else time.time
        robots = dict(zip(s.robots, s.homes, strict=False))
        payload = float(s.payload_kg)

        self.events_cfg = load_events_config(os.path.expanduser(s.events_file or DEFAULT_EVENTS))
        db = self._open_db(s.db_path, s.fresh_db, [x.name for x in self.events_cfg.subscribers])
        self.core = FleetCore(
            data["stations"],
            robots,
            data.get("initial_pallets", {}),
            waits,
            cfg,
            clock,
            wall_clock=time.time,
            capacities={r: payload for r in robots} if payload > 0 else None,
            mode=s.mode,
            store=db,
            resume_dispatch_on_restore=s.resume_dispatch_on_restore,
            resume_timeout=s.resume_timeout,
        )
        if s.auto_start:
            self.core.set_auto(True)
        self.locations = LocationMap.load(s.erp_locations_file, self.core.stations)
        self.svc = FleetService(self.core, self.locations)
        self.lock = self.svc.lock
        self.svc.after_estop = self.flush_estop  # type: ignore[assignment]
        self.svc.sim_hook = self.command  # type: ignore[assignment]
        self.meta: dict[str, Any] = {
            "scenario": data.get("scenario", "factory"),
            "map": data.get("map", "map"),
            "zones": data.get("zones"),
            "base_down": False,
            "has_gnss": bool(data.get("gnss_zones") is not None),
            "environment": {"weather": "clear", "actors": True},
            "dims": s.dims.model_dump(),
            "profile": s.profile,
        }
        if self.core.store is not None:
            self._last_seq = self.core.store.last_event_seq()
        if self.core.restored and s.sync_sim_pallets:
            self.sync_sim_pallets(data.get("initial_pallets", {}))
        self.sender = self._start_sender()
        self.svc.sender = self.sender
        self.keys = load_api_keys(s.api_keys_file or None)
        self.users = load_users(s.users_file or None)
        self.sessions = Sessions(self.core.store)
        self.intel: Intelligence | None = None
        if s.insights:
            state = os.path.expanduser(s.db_path) + ".insights.json" if s.db_path else None
            if state and s.fresh_db and os.path.exists(state):
                os.remove(state)
            self.intel = Intelligence(self.svc, state, s.insights_demo_days)
        with self.lock:
            self.core.log(
                "Filo yoneticisi basladi"
                + (" (otomatik uretim acik)" if self.core.auto else "")
                + f" [mod: {self.core.mode}]"
            )

    # ------------------------------------------------------------------ kurulum
    def _open_db(self, path: str, fresh: bool, subscribers: list[str]) -> FleetStore | None:
        if not path:
            log.warning("db_path bos: kalicilik KAPALI (yeniden baslatmada durum kaybolur)")
            return None
        path = os.path.expanduser(path)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        if fresh:
            for p in (path, path + "-wal", path + "-shm"):
                if os.path.exists(p):
                    os.remove(p)
            log.warning("fresh_db: veritabani silindi (%s)", path)
        store = FleetStore(path, subscribers=subscribers)
        if not store.integrity_ok():
            raise RuntimeError(f"Veritabani bozuk: {path} (yedekten donun ya da fresh_db)")
        log.info("Kalici veri: %s (sema v%s)", path, store.version)
        return store

    def _start_sender(self) -> WebhookSender | None:
        if self.core.store is None or not self.events_cfg.subscribers:
            return None
        subs = list(self.events_cfg.subscribers)
        mqtt_publish = None
        if any(x.kind == "mqtt" for x in subs):
            try:
                mqtt_publish = make_mqtt_transport(self.events_cfg.mqtt)
            except Exception as e:  # noqa: BLE001
                log.error("MQTT devre disi: %s", e)
                subs = [x for x in subs if x.kind != "mqtt"]
        sender = WebhookSender(
            self.core.store.path,
            subs,
            site=self.locations.site,
            erp_of=self.locations.erp_of,
            mqtt_publish=mqtt_publish,
            on_dead=self.on_webhook_dead,
            log=self.thread_log,
        )
        sender.start()
        log.info("Olay bildirimi: %s", [x.name for x in subs])
        return sender

    @staticmethod
    def thread_log(text: str, level: str = "info") -> None:
        {"error": log.error, "warn": log.warning}.get(level, log.info)(text)

    def on_webhook_dead(self, subscriber: str, envelope: dict, err: Any) -> None:
        with self.lock:
            self.core.raise_alarm_once(
                "webhook_dead",
                subscriber,
                f"Webhook {subscriber}: olay teslim edilemedi ({err}); ERP /api/v2/events ile bosluk doldurmali",
            )

    def sync_sim_pallets(self, initial_pallets: dict[str, str] | None = None) -> None:
        """Gazebo bastan acildiysa paletler dunya dosyasindaki yerlerinde; kalici kayda hizala.

        Kayitta istasyonda olan palet o istasyona tasinir. Robotta ya da konumu bilinmeyen palet ise
        Gazebo'da aslinda ilk istasyonunda durur (yeni dunyada robotlar bos baslar): o istasyon kayitta
        bossa palet oraya yazilir; doluysa fiziksel palet sahadan cikarilir. Yoksa filo, uzerinde palet
        duran istasyonu bos sanip oraya birakma gorevi verir (Nav2 hedefi plan edemez).
        """
        c = self.core
        n = 0
        for p in c.pallets.values():
            if p.location.startswith("station:"):
                st = c.stations[p.location.split(":", 1)[1]]
                c.sim_actions.append({"op": "move_pallet", "pallet": p.id, "x": st.x, "y": st.y, "yaw": st.yaw})
                n += 1
        home = {pid: st for st, pid in (initial_pallets or {}).items() if st in c.stations}
        back, parked = [], []
        for p in list(c.pallets.values()):
            if p.location.startswith("station:") or p.id not in home:
                continue
            st = c.stations[home[p.id]]
            if st.pallet is None:
                c._move_pallet(p.id, f"station:{st.name}", reason="sim_sync")
                back.append(p.id)
            else:
                c.sim_actions.append({"op": "move_pallet", "pallet": p.id,
                                      "x": -100.0 - 3.0 * len(parked), "y": -100.0, "yaw": 0.0})
                parked.append(p.id)
        log.info("Gazebo palet senkronu: %d palet kalici konumlarina tasinacak", n)
        if back:
            c.log(f"Gazebo yeniden acildi: {', '.join(back)} ilk istasyonunda kabul edildi", "warn")
        if parked:
            c.log(f"Gazebo yeniden acildi: {', '.join(parked)} istasyonu dolu, sahadan cikarildi", "warn")

    # ------------------------------------------------------------------ kopru
    @property
    def bridge_connected(self) -> bool:
        return len(self.to_bridge) > 0

    def _to_bridge(self, msg: dict[str, Any]) -> None:
        self.to_bridge.publish(msg)

    def on_bridge_connect(self) -> list[dict[str, Any]]:
        """Yeni kopru baglantisina gonderilecek kalici (latched) durum."""
        with self.lock:
            msgs: list[dict[str, Any]] = [
                {"type": "estop", "robot": r, "on": bool(self.core.estop_state.get(r))} for r in self.core.robots
            ]
            msgs += [{"type": "hold", "robot": r, "on": r in self.core.holds} for r in self.core.robots]
            msgs.append({"type": "locks", "data": self.core.locks})
            self.core.estop_changes.clear()
            self.core.log("ROS koprusu baglandi")
        return msgs

    def on_bridge_disconnect(self) -> None:
        self.gz_ready = False
        with self.lock:
            self.core.log("ROS koprusu baglantisi koptu", "warn")

    def handle_bridge(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if "t" in msg and isinstance(msg["t"], (int, float)):
            self.bridge_clock.update(float(msg["t"]))
        if "gz_ready" in msg:
            self.gz_ready = bool(msg["gz_ready"])
        data = msg.get("data")
        if kind == "clock":
            return
        if kind in LIVE_CHANNELS:
            out = {"type": kind, "data": data}
            key = kind
            if kind == "robot.plan":
                out["robot"] = msg.get("robot")
                key = f"robot.plan:{msg.get('robot')}"
            self.live.publish(out, retain=key)
            return
        if not isinstance(data, dict):
            return
        with self.lock:
            if kind == "robot_status":
                self.core.on_robot_status(data)
            elif kind == "task_result":
                self.core.on_task_result(data)
            elif kind == "zone_request":
                self.core.zone_request(data.get("robot"), data.get("zone"), data.get("op"))
                self._to_bridge({"type": "locks", "data": dict(self.core.locks)})
            elif kind == "command":
                self.command(data)
            elif kind == "log":
                self.core.log(str(data.get("text", "")), data.get("level", "info"), data.get("robot"))

    # ------------------------------------------------------------------ komutlar
    def command(self, d: dict[str, Any]) -> None:
        """/fleet/command ve panel simulasyon komutlari (kilit altinda cagrilir)."""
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
                _, rej = c.resolve_alarm(int(d.get("id")), d.get("resolution", ""), "panel")  # type: ignore[arg-type]
            except (TypeError, ValueError):
                rej = "gecersiz alarm id"
            if rej:
                c.log(f"Alarm cozulemedi: {rej}", "warn")
        elif cmd == "base_station":
            down = bool(d.get("down", True))
            self._to_bridge({"type": "sim", "cmd": {"cmd": "base_station", "down": down}})
            self.meta["base_down"] = down
            c.log(
                "RTK baz istasyonu KAPATILDI: robotlar duzeltme alamayacak (FIX -> FLOAT -> SINGLE)"
                if down
                else "RTK baz istasyonu tekrar acildi",
                "warn" if down else "info",
            )
        elif cmd == "auto":
            c.set_auto(bool(d.get("on")))
        elif cmd == "environment":
            weather = d.get("weather")
            if weather in ("clear", "rain", "fog"):
                self.meta["environment"]["weather"] = weather
                self._to_bridge({"type": "sim", "cmd": {"cmd": "environment", "weather": weather}})
                c.log(f"Hava kosulu: {weather}", "warn" if weather != "clear" else "info")
            obstacle = d.get("obstacle")
            if obstacle in ("spawn", "remove"):
                c.log("Guvenlik test engeli " + ("olusturuldu" if obstacle == "spawn" else "kaldirildi"))
            if "actors" in d:
                self.meta["environment"]["actors"] = bool(d["actors"])
                c.log("Hareketli aktorler " + ("acildi" if d["actors"] else "kapatildi"))

    def flush_estop(self) -> None:
        """E-stop degisikliklerini hemen kopruye ilet (HTTP is parcacigindan da cagrilir)."""
        with self.lock:
            if not self.bridge_connected:
                return
            while self.core.estop_changes:
                robot, on = self.core.estop_changes.pop(0)
                self._to_bridge({"type": "estop", "robot": robot, "on": bool(on)})

    # ------------------------------------------------------------------ periyodik
    def snapshot(self) -> dict[str, Any]:
        snap = self.core.snapshot()
        snap.update(self.meta)
        snap["control"] = self.svc.control_view()
        return snap

    def tick(self) -> None:
        envelopes: list[dict[str, Any]] = []
        with self.lock:
            self.core.tick()
            if self.bridge_connected:
                while self.core.outbox:
                    robot, task = self.core.outbox.pop(0)
                    self._to_bridge({"type": "agent_task", "robot": robot, "data": task})
                while self.core.agent_cmds:
                    robot, cmd = self.core.agent_cmds.pop(0)
                    self._to_bridge({"type": "agent_cancel", "robot": robot, "data": cmd})
                self.flush_estop()
                while self.core.hold_changes:
                    robot, on = self.core.hold_changes.pop(0)
                    self._to_bridge({"type": "hold", "robot": robot, "on": bool(on)})
            if self.bridge_connected and self.gz_ready:
                while self.core.sim_actions:
                    self._to_bridge({"type": "sim_action", "data": self.core.sim_actions.pop(0)})
            else:
                del self.core.sim_actions[:-SIM_ACTIONS_MAX]
            snap = self.snapshot()
            if self.bridge_connected:
                self._to_bridge({"type": "locks", "data": dict(self.core.locks)})
                self._to_bridge({"type": "state", "data": snap})
            if self.core.store is not None:
                rows = self.core.store.events_after(self._last_seq, 200)
                if rows:
                    self._last_seq = rows[-1]["seq"]
                    envelopes = [build_envelope(r, self.locations.site, self.locations.erp_of) for r in rows]
        if self.intel is not None:
            self.intel.observe(snap["robots"], time.time())
        self.live.publish({"type": "fleet.state", "data": snap}, retain="fleet.state")
        for env in envelopes:
            self.live.publish({"type": "fleet.event", "data": env})
        if self.sender:
            self.sender.wake()

    def _loop(self) -> None:
        period = self.settings.tick_period
        last = None
        n = 0
        while not self._stop.wait(0.02 if self.settings.clock == "bridge" else period):
            now = self.core.clock()
            if self.settings.clock == "bridge":
                if not self.bridge_clock.seen or (last is not None and now - last < period):
                    continue
            last = now
            try:
                self.tick()
            except Exception:  # noqa: BLE001 (tick dongusu olmemeli)
                log.exception("tick hatasi")
            n += 1
            if n % 7200 == 0:
                self.svc.prune()
            if self.intel is not None and n % INSIGHTS_SAVE_TICKS == 0:
                self.intel.save()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="fleet-tick", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        if self.sender:
            self.sender.stop()
        if self.intel is not None:
            self.intel.save()
        if self.core.store is not None:
            with self.lock:
                self.core.store.close()
