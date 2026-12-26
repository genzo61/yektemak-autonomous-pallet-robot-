"""Filo servis cephesi (ROS bagimsiz): API v2 ile core arasindaki tek giris.

Butun core erisimi `self.lock` altindadir. runtime tick is parcacigi da ayni kilidi
kullanir; boylece HTTP is parcaciklari ile ROS zamanlayicisi core'u ayni anda degistiremez.

Metotlar (durum_kodu, govde, basliklar) doner; HTTP katmani (api/app.py) sadece tasir.
"""

import dataclasses
import hashlib
import json
import threading
import time
from dataclasses import asdict

from movera_fleet.events import build_envelope, iso, location_ref, parse_iso
from movera_fleet.fleet_core import FINAL_STATES, PRIORITY_DEFAULT, Task
from movera_fleet.locations import LocationMap

VERSION = "2.0.0"
MAX_REF = 64
MAX_TEXT = 64
MAX_METADATA = 2048


def error(status, code, message, field=None, details=None):
    return status, {"error": {"code": code, "message": message, "field": field,
                              "details": details or {}}}, {}


def rejection(rej):
    return error(rej.status, rej.code, rej.message, rej.field, rej.details)


def request_hash(body):
    canon = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canon.encode()).hexdigest()


class FleetService:

    def __init__(self, core, locations: LocationMap | None = None, sender=None, lock=None,
                 idempotency_ttl=7 * 86400):
        self.core = core
        self.store = core.store
        self.locations = locations or LocationMap()
        self.sender = sender
        self.lock = lock or threading.RLock()
        self.idempotency_ttl = idempotency_ttl
        self._idem_mem = {}          # store yoksa (bellek modu)
        self.after_estop = None      # ROS kabugu: e-stop'u zamanlayiciyi beklemeden yayinla
        self.sim_hook = None         # ROS kabugu: simulasyon komutlari (baz istasyonu, hava, engel)

    @property
    def site(self):
        return self.locations.site

    # ------------------------------------------------------------------ gorunumler
    def loc(self, loc):
        return location_ref(loc, self.locations.erp_of)

    def pallet_view(self, pallet_id):
        p = self.core.pallets.get(pallet_id or "")
        if p is None:
            return {"id": pallet_id, "sku": None, "lot": None, "weight_kg": None,
                    "location": self.loc("unknown"), "since": None}
        return {"id": p.id, "sku": p.sku, "lot": p.lot, "weight_kg": p.weight_kg,
                "location": self.loc(p.location), "since": iso(p.updated_at)}

    def order_view(self, t: Task):
        return {
            "id": t.id, "external_ref": t.external_ref, "source": t.source, "state": t.state,
            "picked": t.picked, "priority": t.priority, "deadline": iso(t.deadline), "robot": t.robot,
            "pick": self.loc(f"station:{t.pick}"), "drop": self.loc(f"station:{t.drop}"),
            "pallet": self.pallet_view(t.pallet_id) if t.pallet_id else None,
            "failure_code": t.failure_code, "message": t.message, "metadata": t.metadata,
            "created": iso(t.created_at), "started": iso(t.started_at), "finished": iso(t.finished_at),
        }

    def alarm_view(self, a):
        d = asdict(a)
        for k in ("created", "resolved"):
            d.pop(k, None)
        d["created"], d["resolved"] = iso(a.created_at), iso(a.resolved_at)
        d.pop("created_at", None)
        d.pop("resolved_at", None)
        return d

    def control_view(self):
        c = self.core
        return {"mode": c.mode, "auto": c.auto, "dispatch_enabled": c.dispatch_enabled,
                "dispatch_paused_reason": c.dispatch_paused_reason}

    def _task(self, task_id):
        t = self.core.tasks.get(task_id)
        if t is None and self.store is not None:
            d = self.store.get_task(task_id)
            if d:
                names = {f.name for f in dataclasses.fields(Task)}
                t = Task(**{k: v for k, v in d.items() if k in names})
        return t if (t is not None and t.kind == "transport") else None

    # ------------------------------------------------------------------ siparis dogrulama
    def _station_arg(self, body, key):
        """pick|pick_location -> istasyon adi ya da hata sonucu."""
        name, code = body.get(key), body.get(f"{key}_location")
        for k, v in ((key, name), (f"{key}_location", code)):
            if v is not None and (not isinstance(v, str) or not v or len(v) > MAX_TEXT):
                return None, error(422, "INVALID_FIELD", f"{k} gecersiz", k)
        if name is None and code is None:
            return None, error(422, "INVALID_FIELD", f"{key} ya da {key}_location zorunlu", key)
        if code is not None:
            st = self.locations.station_of(code)
            if st is None:
                return None, error(422, "UNKNOWN_LOCATION", f"bilinmeyen ERP lokasyonu: {code}",
                                   f"{key}_location")
            if name is not None and name != st:
                return None, error(422, "INVALID_FIELD", f"{key} ({name}) ile {key}_location ({code}) "
                                   "celisiyor", key)
            return st, None
        return name, None

    def _parse_order(self, body, require_ref=True):
        if not isinstance(body, dict):
            return None, error(422, "INVALID_FIELD", "govde JSON nesnesi olmali")
        ref = body.get("external_ref")
        if not require_ref and ref is None:
            pass
        elif not isinstance(ref, str) or not ref.strip() or len(ref) > MAX_REF:
            return None, error(422, "INVALID_FIELD", f"external_ref zorunlu (1-{MAX_REF} karakter)",
                               "external_ref")
        pick, err = self._station_arg(body, "pick")
        if err:
            return None, err
        drop, err = self._station_arg(body, "drop")
        if err:
            return None, err
        priority = body.get("priority", PRIORITY_DEFAULT)
        if isinstance(priority, bool) or not isinstance(priority, int):
            return None, error(422, "INVALID_FIELD", "priority tam sayi olmali (0-9)", "priority")
        deadline = body.get("deadline")
        if deadline is not None:
            try:
                deadline = parse_iso(deadline) if isinstance(deadline, str) else None
            except ValueError:
                deadline = None
            if deadline is None:
                return None, error(422, "INVALID_FIELD", "deadline ISO 8601 olmali", "deadline")
        pallet = body.get("pallet")
        if pallet is not None:
            if not isinstance(pallet, dict):
                return None, error(422, "INVALID_FIELD", "pallet nesne olmali", "pallet")
            for k in ("id", "sku", "lot"):
                v = pallet.get(k)
                if v is not None and (not isinstance(v, str) or len(v) > MAX_TEXT):
                    return None, error(422, "INVALID_FIELD", f"pallet.{k} gecersiz", f"pallet.{k}")
        robot = body.get("robot")
        if robot is not None and not isinstance(robot, str):
            return None, error(422, "INVALID_FIELD", "robot metin olmali", "robot")
        metadata = body.get("metadata") or {}
        if not isinstance(metadata, dict) or len(json.dumps(metadata)) > MAX_METADATA:
            return None, error(422, "INVALID_FIELD", f"metadata en fazla {MAX_METADATA} bayt nesne",
                               "metadata")
        return {"pick": pick, "drop": drop, "robot": robot or None, "external_ref": ref,
                "priority": priority, "deadline": deadline, "pallet": pallet,
                "metadata": metadata}, None

    # ------------------------------------------------------------------ idempotency
    def _idem_get(self, principal, key):
        if self.store is not None:
            return self.store.get_idempotency(principal, key)
        return self._idem_mem.get((principal, key))

    def _idem_put(self, principal, key, h, status, payload):
        rec = {"key": key, "principal": principal, "request_hash": h, "status": status,
               "response": payload, "created": self.core.wall_clock()}
        if self.store is not None:
            self.core.stage("idempotency", rec)
        else:
            self._idem_mem[(principal, key)] = rec

    # ------------------------------------------------------------------ siparisler
    def create_order(self, principal, body, idem_key=None):
        """201 yeni, 200 tekrar (Idempotent-Replayed), 409/422 kodlu red.
        Idempotency kurallari: docs/api/openapi.yaml POST /orders."""
        if idem_key is not None and not (8 <= len(idem_key) <= 128):
            return error(422, "INVALID_FIELD", "Idempotency-Key 8-128 karakter olmali", "Idempotency-Key")
        h = request_hash(body)
        with self.lock:
            if idem_key:
                rec = self._idem_get(principal.name, idem_key)
                if rec:
                    if rec["request_hash"] != h:
                        return error(409, "IDEMPOTENCY_KEY_REUSED",
                                     "Bu Idempotency-Key farkli bir istekle kullanilmis", "Idempotency-Key")
                    return rec["status"], rec["response"], {"Idempotent-Replayed": "true"}
            parsed, err = self._parse_order(body)
            if err:
                if idem_key:
                    with self.core.transaction():
                        self._idem_put(principal.name, idem_key, h, err[0], err[1])
                return err
            existing_id = self.core.find_ref(parsed["external_ref"])
            if existing_id:
                t = self._task(existing_id)
                if t is not None and t.request_hash == h:
                    # Ayni siparisin tekrari (anahtarsiz ya da yeni anahtarla): mevcut siparis
                    return 200, self.order_view(t), {"Idempotent-Replayed": "true"}
                return error(409, "DUPLICATE_EXTERNAL_REF",
                             "Bu external_ref ile farkli bir siparis var", "external_ref",
                             {"existing_order_id": existing_id})
            with self.core.transaction():
                t, rej = self.core.create_order(
                    parsed["pick"], parsed["drop"], robot=parsed["robot"], source="erp",
                    external_ref=parsed["external_ref"], priority=parsed["priority"],
                    deadline=parsed["deadline"], pallet=parsed["pallet"],
                    metadata=parsed["metadata"], request_hash=h)
                if rej:
                    status, payload, headers = rejection(rej)
                    # 409 durum cakismalari gecicidir (palet gelir, istasyon bosalir): saklanmaz
                    if idem_key and status == 422:
                        self._idem_put(principal.name, idem_key, h, status, payload)
                    return status, payload, headers
                payload = self.order_view(t)
                if idem_key:
                    self._idem_put(principal.name, idem_key, h, 201, payload)
            if self.sender:
                self.sender.wake()
            return 201, payload, {"Location": f"/api/v2/orders/{t.id}"}

    def get_order(self, order_id):
        with self.lock:
            t = self._task(order_id)
            if t is None:
                return error(404, "NOT_FOUND", f"siparis yok: {order_id}")
            return 200, self.order_view(t), {}

    def list_orders(self, external_ref=None, state=None, limit=100, after=None):
        limit = max(1, min(int(limit), 500))
        with self.lock:
            if self.store is not None:
                before = int(after[1:]) if after and after[1:].isdigit() else None
                names = {f.name for f in dataclasses.fields(Task)}
                rows = self.store.list_tasks(state, external_ref, limit, before)
                tasks = [self.core.tasks.get(d["id"]) or Task(**{k: v for k, v in d.items() if k in names})
                         for d in rows]
            else:
                tasks = [t for t in reversed([self.core.tasks[i] for i in self.core.order])
                         if t.kind == "transport" and (not state or t.state == state)
                         and (not external_ref or t.external_ref == external_ref)]
                if after:
                    ids = [t.id for t in tasks]
                    tasks = tasks[ids.index(after) + 1:] if after in ids else []
                tasks = tasks[:limit]
            items = [self.order_view(t) for t in tasks]
        nxt = items[-1]["id"] if len(items) == limit else None
        return 200, {"items": items, "next": nxt}, {}

    def cancel_order(self, principal, order_id):
        with self.lock:
            if self._task(order_id) is None:
                return error(404, "NOT_FOUND", f"siparis yok: {order_id}")
            by = "erp" if principal.role == "erp" else "operator"
            t, rej = self.core.cancel_order(order_id, by=by)
            if rej:
                return rejection(rej)
            view = self.order_view(t)
        if self.sender:
            self.sender.wake()
        return (202 if t.state == "cancelling" else 200), view, {}

    def create_operator_order(self, principal, body):
        """Panelden elle siparis: external_ref istege bagli, kaynak 'operator' (auto modunda da acik)."""
        parsed, err = self._parse_order(body, require_ref=False)
        if err:
            return err
        with self.lock:
            t, rej = self.core.create_order(
                parsed["pick"], parsed["drop"], robot=parsed["robot"], source="operator",
                external_ref=parsed["external_ref"], priority=parsed["priority"],
                deadline=parsed["deadline"], pallet=parsed["pallet"],
                metadata=dict(parsed["metadata"], created_by=principal.name),
                request_hash=request_hash(body))
            if rej:
                return rejection(rej)
            payload = self.order_view(t)
        if self.sender:
            self.sender.wake()
        return 201, payload, {"Location": f"/api/v2/orders/{t.id}"}

    def order_timeline(self, order_id):
        """Siparisin olaylari (kabul -> atandi -> alindi -> teslim / hata / iptal) zaman sirasiyla."""
        with self.lock:
            if self._task(order_id) is None:
                return error(404, "NOT_FOUND", f"siparis yok: {order_id}")
            if self.store is None:
                return 200, {"items": []}, {}
            rows = self.store.events_for_order(order_id)
        items = [build_envelope(r, self.site, self.locations.erp_of) for r in rows]
        return 200, {"items": items}, {}

    def analytics(self, hours=24):
        """Son N saat: saatlik verim, robot kullanimi, ortalama sure, hata kodu dagilimi."""
        hours = max(1, min(int(hours), 24 * 14))
        now = self.core.wall_clock()
        since = now - hours * 3600
        with self.lock:
            if self.store is not None:
                tasks = self.store.tasks_updated_since(since)
            else:
                tasks = [asdict(t) for t in self.core.tasks.values()]
            robots = list(self.core.robots)
        tasks = [t for t in tasks if t.get("kind") == "transport" and (t.get("finished_at") or 0) >= since]
        start_hour = int(since // 3600) * 3600
        buckets = {start_hour + i * 3600: 0 for i in range(hours + 1)}
        durations, failures, per_robot = [], {}, {r: {"done": 0, "busy_s": 0.0} for r in robots}
        for t in tasks:
            fin = t["finished_at"]
            if t["state"] == "done":
                h = int(fin // 3600) * 3600
                if h in buckets:
                    buckets[h] += 1
                if t.get("created_at"):
                    durations.append(fin - t["created_at"])
            elif t.get("failure_code"):
                failures[t["failure_code"]] = failures.get(t["failure_code"], 0) + 1
            r = per_robot.get(t.get("robot"))
            if r is not None:
                if t["state"] == "done":
                    r["done"] += 1
                if t.get("started_at"):
                    r["busy_s"] += max(0.0, fin - max(t["started_at"], since))
        window = now - since
        durations.sort()
        pct = lambda p: durations[min(len(durations) - 1, int(p * len(durations)))] if durations else None  # noqa: E731
        return 200, {
            "hours": hours, "since": iso(since), "until": iso(now),
            "throughput": [{"hour": iso(h), "done": n} for h, n in sorted(buckets.items())],
            "done": sum(buckets.values()),
            "failed": sum(1 for t in tasks if t["state"] == "failed"),
            "cancelled": sum(1 for t in tasks if t["state"] == "cancelled"),
            "duration_s": {"mean": round(sum(durations) / len(durations), 1) if durations else None,
                           "p50": round(pct(0.5), 1) if durations else None,
                           "p90": round(pct(0.9), 1) if durations else None},
            "failure_codes": dict(sorted(failures.items(), key=lambda kv: -kv[1])),
            "robots": [{"name": n, "done": v["done"],
                        "utilization": round(min(1.0, v["busy_s"] / window), 3) if window else 0.0}
                       for n, v in per_robot.items()],
        }, {}

    # ------------------------------------------------------------------ envanter / filo
    def goto(self, principal, robot, body):
        """Robotu istasyona (bos: kendi sarj istasyonuna) gonder."""
        target = (body or {}).get("target")
        with self.lock:
            r = self.core.robots.get(robot)
            if r is None:
                return error(404, "NOT_FOUND", f"robot yok: {robot}")
            target = target or r.home
            if target not in self.core.stations:
                return error(422, "UNKNOWN_STATION", f"bilinmeyen istasyon: {target}", "target")
            t, err = self.core.create_goto(robot, target)
            if err:
                return error(422, "INVALID_FIELD", err)
            self.core.log(f"{robot} -> {target} gonderildi ({principal.name})", robot=robot)
            return 201, {"id": t.id, "robot": robot, "target": target, "state": t.state}, {}

    def sim(self, principal, kind, body):
        """Simulasyon kontrolleri: baz istasyonu (RTK) ve ortam (hava, test engeli, aktorler)."""
        if self.sim_hook is None:
            return error(409, "SIM_UNAVAILABLE", "simulasyon kontrolleri bu kurulumda yok")
        body = body or {}
        if kind == "base_station":
            if not isinstance(body.get("down"), bool):
                return error(422, "INVALID_FIELD", "down (true/false) zorunlu", "down")
            cmd = {"cmd": "base_station", "down": body["down"]}
        else:
            cmd = {"cmd": "environment"}
            if "weather" in body:
                if body["weather"] not in ("clear", "rain", "fog"):
                    return error(422, "INVALID_FIELD", "weather: clear | rain | fog", "weather")
                cmd["weather"] = body["weather"]
            if "obstacle" in body:
                if body["obstacle"] not in ("spawn", "remove"):
                    return error(422, "INVALID_FIELD", "obstacle: spawn | remove", "obstacle")
                cmd["obstacle"] = body["obstacle"]
                for k in ("x", "y"):
                    if isinstance(body.get(k), (int, float)) and not isinstance(body.get(k), bool):
                        cmd[k] = float(body[k])
            if "actors" in body:
                if not isinstance(body["actors"], bool):
                    return error(422, "INVALID_FIELD", "actors (true/false)", "actors")
                cmd["actors"] = body["actors"]
            if len(cmd) == 1:
                return error(422, "INVALID_FIELD", "weather, obstacle ya da actors gerekli")
        with self.lock:
            self.sim_hook(cmd)
        return 200, {"ok": True, "command": cmd}, {}

    def robots(self):
        with self.lock:
            items = [{k: v for k, v in asdict(r).items()} for r in self.core.robots.values()]
        return 200, {"items": items}, {}

    def stations(self):
        with self.lock:
            items = [{"name": s.name, "erp_location": self.locations.erp_of(s.name), "type": s.type,
                      "zone": s.zone, "load": s.load, "x": s.x, "y": s.y, "yaw": s.yaw, "pallet": s.pallet,
                      "reserved_by": s.reserved_by} for s in self.core.stations.values()]
        return 200, {"items": items}, {}

    def pallets(self, location=None):
        with self.lock:
            if location and not location.startswith(("station:", "robot:")) and location != "unknown":
                st = self.locations.station_of(location)
                location = f"station:{st}" if st else location
            items = [self.pallet_view(p.id) for p in self.core.pallets.values()
                     if not location or p.location == location]
        return 200, {"items": items}, {}

    def pallet(self, pallet_id):
        with self.lock:
            if pallet_id not in self.core.pallets:
                return error(404, "NOT_FOUND", f"palet yok: {pallet_id}")
            return 200, self.pallet_view(pallet_id), {}

    def relocate(self, principal, pallet_id, body):
        body = body or {}
        station = body.get("station")
        if station is None and body.get("location"):
            station = self.locations.station_of(body["location"])
            if station is None:
                return error(422, "UNKNOWN_LOCATION", f"bilinmeyen ERP lokasyonu: {body['location']}",
                             "location")
        if not isinstance(station, str):
            return error(422, "INVALID_FIELD", "station ya da location zorunlu", "station")
        note = str(body.get("note") or "")[:200]
        with self.lock:
            p, rej = self.core.relocate_pallet(pallet_id, station, by=principal.name, note=note)
            if rej:
                return rejection(rej)
            view = self.pallet_view(p.id)
        if self.sender:
            self.sender.wake()
        return 200, view, {}

    def alarms(self, state="open"):
        with self.lock:
            al = list(self.core.alarms.values())
            if state == "open":
                al = [a for a in al if a.resolved is None]
            elif state == "resolved":
                al = [a for a in al if a.resolved is not None]
            items = [self.alarm_view(a) for a in al]
        return 200, {"items": items}, {}

    def resolve_alarm(self, principal, alarm_id, body):
        try:
            alarm_id = int(alarm_id)
        except ValueError:
            return error(404, "NOT_FOUND", f"alarm yok: {alarm_id}")
        with self.lock:
            a, rej = self.core.resolve_alarm(alarm_id, str((body or {}).get("resolution") or "")[:200],
                                             principal.name)
            if rej:
                return rejection(rej)
            return 200, self.alarm_view(a), {}

    def estop(self, principal, body):
        body = body or {}
        on = body.get("on")
        robot = body.get("robot", "all")
        if not isinstance(on, bool):
            return error(422, "INVALID_FIELD", "on (true/false) zorunlu", "on")
        if not isinstance(robot, str):
            return error(422, "INVALID_FIELD", "robot metin olmali", "robot")
        with self.lock:
            rej = self.core.set_estop(robot, on, by=principal.name)
            if rej:
                return rejection(rej)
            if self.after_estop:
                self.after_estop()
            return 200, {"estop": {r.name: r.estop for r in self.core.robots.values()}}, {}

    def restart(self, principal, body):
        """Acil durdurma kaldirildiktan sonra yeniden baslatma izni (ayri operator eylemi)."""
        robot = (body or {}).get("robot")
        if not isinstance(robot, str) or not robot:
            return error(422, "INVALID_FIELD", "robot (ad ya da 'all') zorunlu", "robot")
        with self.lock:
            done, rej = self.core.authorize_restart(robot, by=principal.name)
            if rej:
                return rejection(rej)
            if self.after_estop:
                self.after_estop()
            sent = [n for n in done if n in self.core.restart_granted]
            if done and not sent:
                return error(409, "ROBOT_OFFLINE", "ROS koprusu bagli degil, izin iletilemedi", "robot")
            return 200, {"authorized": sent, "restart_required": {
                r.name: r.restart_required for r in self.core.robots.values()}}, {}

    # ------------------------------------------------------------------ yonetim
    def set_dispatch(self, principal, body):
        on = (body or {}).get("on")
        if not isinstance(on, bool):
            return error(422, "INVALID_FIELD", "on (true/false) zorunlu", "on")
        with self.lock:
            self.core.set_dispatch(on, by=principal.name)
            return 200, self.control_view(), {}

    def set_mode(self, principal, body):
        mode = (body or {}).get("mode")
        with self.lock:
            err = self.core.set_mode(mode) if isinstance(mode, str) else "mod metin olmali"
            if err:
                return error(422, "INVALID_FIELD", err, "mode")
            return 200, self.control_view(), {}

    def set_auto(self, principal, body):
        on = (body or {}).get("on")
        if not isinstance(on, bool):
            return error(422, "INVALID_FIELD", "on (true/false) zorunlu", "on")
        with self.lock:
            err = self.core.set_auto(on)
            if err:
                return error(409, "MODE_CONFLICT", err, "on")
            return 200, self.control_view(), {}

    def events(self, after_seq=0, limit=200, type_=None):
        if self.store is None:
            return 200, {"items": [], "last_seq": 0}, {}
        limit = max(1, min(int(limit), 1000))
        rows = self.store.events_after(int(after_seq), limit, type_)
        items = [build_envelope(r, self.site, self.locations.erp_of) for r in rows]
        return 200, {"items": items, "last_seq": self.store.last_event_seq()}, {}

    def outbox(self, status=None, limit=100):
        if self.sender is None:
            return 200, {"subscribers": [], "items": []}, {}
        return 200, self.sender.status(status, max(1, min(int(limit), 1000))), {}

    def outbox_retry(self, outbox_id):
        if self.sender is None or not self.sender.retry(int(outbox_id)):
            return error(404, "NOT_FOUND", f"dead/skipped outbox satiri yok: {outbox_id}")
        return 200, {"id": int(outbox_id), "status": "pending"}, {}

    def healthz(self):
        db = True
        if self.store is not None:
            try:
                with self.lock:
                    self.store.conn.execute("SELECT 1").fetchone()
            except Exception:   # noqa: BLE001
                db = False
        return (200 if db else 503), {"ok": db, "db": db, "version": VERSION}, {}

    # ------------------------------------------------------------------ bakim
    def prune(self):
        if self.store is not None:
            with self.lock:
                self.store.prune(self.idempotency_ttl, now=time.time())


__all__ = ["FleetService", "FINAL_STATES", "error", "request_hash"]
