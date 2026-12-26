"""Filo yoneticisinin beyni (ROS bagimsiz, birim testli).

Sorumluluklar
-------------
* Gorev kuyrugu: olustur, ata, iptal et, bitir.
* Robot secimi: bostaki, bataryasi yeterli, palete en yakin robot.
* Palet takibi: hangi istasyonda hangi palet var, hangi istasyon bir goreve ayrildi.
* Bolge kilitleri: ayni anda bir bolgede (ornek depo sirasi) tek robot calisir.
  Robot bolgeye girmeden kilidi ister; kilit doluysa bekleme noktasinda bekler.
  Robot bolgeden uzaklasinca kilidi birakir, siradaki robota verilir (FIFO).
* Koridor trafigi: gorevdeki iki robot birbirine yaklasinca oncelikli olan
  (once yuklu olan, sonra gorevi eski olan) devam eder, digeri yol verir.
* Otomatik uretim modu: mal kabul -> depo -> uretim hatti -> sevkiyat akisini
  kendiliginden gorevlere cevirir; sevk edilen paletler yeni "tir" ile mal kabule doner.
* Batarya: dusuk bataryali robota gorev verilmez, kendi sarj istasyonuna gonderilir. Basarisiz donus
  sinirli sayida ve aralikli denenir (charge_max_attempts), sonra operator alarmi acik kalir.
* Acil durdurma: kaldirildiktan sonra robot, operatorun ayri 'yeniden baslatma izni'ni bekler.
"""

import contextlib
import dataclasses
import functools
import json
import math
import time
from dataclasses import asdict, dataclass, field

ZONE_OF_TYPE = {"inbound": "inbound", "storage": "storage", "production": "production",
                "outbound": "outbound"}

STEP_TEXT = {
    "queued": "Sirada", "assigned": "Atandi", "running": "Calisiyor", "cancelling": "Iptal ediliyor",
    "done": "Tamamlandi", "failed": "Basarisiz", "cancelled": "Iptal edildi",
}

OPEN_STATES = ("queued", "assigned", "running", "cancelling")
FINAL_STATES = ("done", "failed", "cancelled")
MODES = ("manual", "auto", "erp")
PRIORITY_MIN, PRIORITY_MAX, PRIORITY_DEFAULT = 0, 9, 5

# Kodlu ret sebepleri -> HTTP durum kodu (422: istek gecersiz, 409: durum cakismasi)
REJECT_STATUS = {
    "UNKNOWN_STATION": 422, "UNKNOWN_LOCATION": 422, "SAME_STATION": 422,
    "NOT_PALLET_STATION": 422, "UNKNOWN_ROBOT": 422, "INVALID_FIELD": 422,
    "PICK_EMPTY": 409, "DROP_OCCUPIED": 409, "STATION_RESERVED": 409, "PALLET_MISMATCH": 409,
    "OVERWEIGHT": 409, "DUPLICATE_EXTERNAL_REF": 409, "MODE_CONFLICT": 409,
    "ORDER_FINISHED": 409, "ROBOT_STILL_LOADED": 409, "ALARM_RESOLVED": 409, "NOT_FOUND": 404,
    "ESTOP_ACTIVE": 409, "ROBOT_OFFLINE": 409,
    "LOAD_MISMATCH": 422, "LOAD_TYPE_UNSUPPORTED": 422,
}

# Yuk tipleri: palet (eski robot, catal/kaldirma) ve sehpa (MOVERA Cart, 4 ayakli yuk sehpasi).
# Istasyon bir yuk tipine aittir; robot tasiyabildigi tiplerin listesini tasir.
LOAD_TYPES = ("pallet", "stand")
DEFAULT_LOAD = "pallet"

# Gorev hata kodlari (serbest metin yerine)
FAILURE_CODES = ("PICK_FAILED", "DROP_FAILED", "NAV_FAILED", "CANCELLED_BY_OPERATOR",
                 "CANCELLED_BY_ERP", "ROBOT_LOST", "FLEET_RESTART", "UNKNOWN",
                 "BATTERY_CRITICAL", "ENERGY_INSUFFICIENT", "CHARGE_TARGET_UNAUTHORIZED",
                 "DOCK_FAILED", "CHARGE_NOT_CONFIRMED")
# Tekrar denemenin anlami olmayan sarj hatalari: enerji kendiliginden artmaz, hedef ayari yanlis
CHARGE_FATAL = ("ENERGY_INSUFFICIENT", "CHARGE_TARGET_UNAUTHORIZED")


def _uow(fn):
    """Unit of work: en distaki cagrinin sonunda degisenler store'a tek transaction'da yazilir.
    Store yoksa sadece gecici listeler temizlenir (bellek modu)."""
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        self._depth += 1
        try:
            return fn(self, *args, **kwargs)
        finally:
            self._depth -= 1
            if self._depth == 0:
                self._flush()
    return wrapper


@dataclass
class Rejection:
    """Kodlu ret: code makine icin, message operator icin (Turkce)."""
    code: str
    message: str
    field: str | None = None
    details: dict = dataclasses.field(default_factory=dict)

    @property
    def status(self):
        return REJECT_STATUS.get(self.code, 409)

    def __str__(self):
        return self.message


@dataclass
class Station:
    name: str
    x: float
    y: float
    yaw: float
    type: str
    pallet: str | None = None      # istasyondaki palet
    reserved_by: str | None = None  # bu istasyonu kullanacak gorev id
    since: float = 0.0                 # palet bu istasyona ne zaman geldi
    load: str = DEFAULT_LOAD           # istasyondaki yuk tipi (LOAD_TYPES)

    @property
    def zone(self):
        return ZONE_OF_TYPE.get(self.type)


@dataclass
class Task:
    id: str
    kind: str                 # "transport" | "goto"
    pick: str | None = None
    drop: str | None = None
    target: str | None = None     # goto icin istasyon adi
    robot: str | None = None      # atanan robot
    requested_robot: str | None = None
    state: str = "queued"
    step: str = ""
    created: float = 0.0
    started: float = 0.0
    finished: float = 0.0
    message: str = ""
    source: str = "operator"  # operator | auto | system | erp
    # Siparis alanlari (ERP)
    external_ref: str | None = None
    priority: int = PRIORITY_DEFAULT       # 0..9, 9 en acil
    deadline: float | None = None       # duvar saati (epoch s), sim zamani DEGIL
    pallet_id: str | None = None
    picked: bool = False
    failure_code: str | None = None
    metadata: dict = field(default_factory=dict)
    request_hash: str | None = None     # ayni siparisin tekrarini tanimak icin
    # Duvar saati damgalari (ERP/API icin; created/started/finished sim zamanidir)
    created_at: float | None = None
    started_at: float | None = None
    finished_at: float | None = None


@dataclass
class Pallet:
    id: str
    sku: str | None = None
    lot: str | None = None
    weight_kg: float | None = None
    location: str = "unknown"   # "station:<ad>" | "robot:<ad>" | "unknown"
    since: float = 0.0
    updated_at: float | None = None   # duvar saati


@dataclass
class Alarm:
    id: int
    kind: str                  # pallet_recovery | pallet_unknown | webhook_dead
    message: str
    level: str = "error"
    robot: str | None = None
    pallet_id: str | None = None
    task_id: str | None = None
    created: float = 0.0
    resolved: float | None = None
    resolution: str | None = None
    by: str | None = None
    subject: str | None = None   # genel konu anahtari (ornek: webhook abonesi adi)
    created_at: float | None = None    # duvar saati
    resolved_at: float | None = None


@dataclass
class Robot:
    name: str
    home: str
    state: str = "offline"    # offline | idle | busy | charging | estop | error
    step: str = ""
    task_id: str | None = None
    battery: float = 100.0
    x: float = 0.0
    y: float = 0.0
    yaw: float = 0.0
    loaded: bool = False
    pallet: str | None = None
    last_seen: float = 0.0
    estop: bool = False
    tasks_done: int = 0
    gnss: dict | None = None   # RTK durumu (liman senaryosu)
    autopilot: dict | None = None   # Pixhawk modu / arm / EKF (autopilot:=ardupilot)
    payload_kg: float | None = None  # robot profilinden; None = sinirsiz
    load_types: list = field(default_factory=lambda: [DEFAULT_LOAD])  # tasiyabildigi yuk tipleri
    restart_required: bool = False   # acil durdurma kalkti, yeniden baslatma izni bekleniyor
    charge_lock: bool = False        # ajanin kendi pil kilidi (kritik pil -> resume'a kadar gorev yok)
    charge: dict | None = None       # {docked, contact, charging, source: simulated|hardware, fault}
    profile: str | None = None       # robot modeli (small, port_large, movera_cart ...)
    dims: dict | None = None         # {robot_length, robot_width, load_length, load_width} (m)


@dataclass
class FleetConfig:
    battery_low: float = 30.0
    battery_ok: float = 80.0
    auto_process_time: float = 45.0   # uretim hattinda palet isleme suresi (s)
    auto_ship_time: float = 30.0      # sevkiyatta tirin gelip almasi (s)
    robot_timeout: float = 6.0
    traffic_hold_dist: float = 2.4    # bu mesafenin altinda dusuk oncelikli robot durur (m)
    traffic_release_dist: float = 3.2 # bu mesafeyi gecince devam eder (m)
    traffic_max_hold: float = 25.0    # kilitlenmeye karsi en uzun bekletme (s)
    traffic_margin: float = 0.5       # olculeri bilinen iki robotun dis cemberleri arasi en az pay (m)
    restart_confirm_timeout: float = 5.0   # s: robot izni bu surede onaylamazsa izin duser
    charge_max_attempts: int = 3      # ust uste basarisiz sarja donus siniri
    charge_retry_delay: float = 30.0  # basarisiz donusten sonra bekleme (s)
    charger_clearance: float = 1.5    # baska robot sarj noktasina bu kadar yakinsa istasyon dolu (m)
    traffic_cooldown: float = 15.0    # zaman asimindan sonra ayni cift tekrar bekletilmez (s)


class FleetCore:

    def __init__(self, stations: dict[str, dict], robots: dict[str, str],
                 initial_pallets: dict[str, str], wait_points: dict[str, list],
                 config: FleetConfig = FleetConfig(), clock=time.time, wall_clock=time.time,
                 capacities: dict[str, float] | None = None, mode: str = "manual",
                 store=None, resume_dispatch_on_restore: bool = False, resume_timeout: float = 60.0,
                 load_types: dict[str, list[str]] | None = None,
                 dims: dict[str, dict] | None = None, profiles: dict[str, str] | None = None):
        # Kalicilik (opsiyonel): store yoksa bugunku gibi bellekte calisir
        self.store = store
        self._depth = 0
        self._touched_tasks = set()
        self._saved = {}                # (tur, id) -> son yazilan JSON (degisiklik tespiti)
        self._new_logs: list[dict] = []
        self._staged: dict[str, list] = {}
        self.resume_timeout = resume_timeout
        self._resume: dict[str, float] = {}   # geri yuklenen yarim gorev -> son bekleme zamani
        self._restore_t = math.inf            # geri yukleme ani (sim); oncesinde hic robot "gorulmedi"
        self.clock = clock              # sim zamani (ROS saati): zaman asimlari, bekleme sureleri
        self.wall_clock = wall_clock    # duvar saati: ERP teslim saatleri (deadline)
        self.cfg = config
        self.stations = {n: Station(n, s["x"], s["y"], s["yaw"], s["type"], load=s.get("load", DEFAULT_LOAD))
                         for n, s in stations.items()}
        for st in self.stations.values():
            if st.load not in LOAD_TYPES:
                raise ValueError(f"{st.name}: gecersiz yuk tipi {st.load}")
        self.pallets: dict[str, Pallet] = {}
        # Yaml'daki ilk paletler sadece ilk acilista (kalici kayit bossa) gecerli
        if store is None or store.is_empty():
            for st, pallet in initial_pallets.items():
                if st in self.stations:
                    self.pallets[pallet] = Pallet(pallet)
                    self._put_pallet(pallet, st)
        self.robots = {n: Robot(n, home, payload_kg=(capacities or {}).get(n),
                                load_types=list((load_types or {}).get(n) or [DEFAULT_LOAD]),
                                profile=(profiles or {}).get(n), dims=(dims or {}).get(n))
                       for n, home in robots.items()}
        for r in self.robots.values():
            bad = [x for x in r.load_types if x not in LOAD_TYPES]
            if bad:
                raise ValueError(f"{r.name}: gecersiz yuk tipi {bad}")
        self.wait_points = wait_points
        self.tasks: dict[str, Task] = {}
        self.order: list[str] = []
        self.by_ref: dict[str, str] = {}    # external_ref -> gorev id
        self._next_id = 1
        self.locks: dict[str, str | None] = {z: None for z in set(ZONE_OF_TYPE.values())}
        self.lock_queue: dict[str, list[str]] = {z: [] for z in self.locks}
        if mode not in MODES:
            raise ValueError(f"gecersiz mod: {mode}")
        self.mode = mode
        self.auto = mode == "auto"
        self._overdue_warned = set()
        self.stats = {"done": 0, "failed": 0, "shipped": 0, "delivered": 0, "cancelled": 0}
        self.events: list[dict] = []
        self.domain_events: list[dict] = []   # ERP olaylari (order.*, pallet.moved, alarm.*)
        self.alarms: dict[int, Alarm] = {}
        self._next_alarm = 1
        self.outbox: list[tuple] = []   # (robot, message dict) agent'a gidecekler
        self.agent_cmds: list[tuple] = []  # (robot, {"cmd": "cancel", "id": ...}) agent/cancel
        self.sim_actions: list[dict] = []  # Gazebo'ya yapilacaklar (palet tasima vb.)
        self.holds: dict[str, dict] = {}   # bekletilen robot -> {"by": robot, "since": t}
        self.hold_changes: list[tuple] = []  # (robot, True/False) ajanlara gidecek
        self.cooldown: dict[tuple, float] = {}
        self.estop_state: dict[str, bool] = {}   # komut edilen e-stop (kalici, restart kaldirmaz)
        self.estop_changes: list[tuple] = []     # (robot, True/False) ajanlara (latched) gidecek
        self.restart_pending: dict[str, bool] = {}   # e-stop kalkti, izin verilmedi (kalici)
        self.restart_changes: list[str] = []     # yeniden baslatma izni gidecek robotlar (saklanmaz)
        self.restart_granted: dict[str, float] = {}   # izin verildi, robotun onayi bekleniyor (saklanmaz)
        self._relock: set[str] = set()           # kilidini kaybetmis ajana e-stop yeniden gonderildi
        self.charge_attempts: dict[str, dict] = {}   # robot -> {"n": basarisiz donus, "next": saat}
        self.dispatch_enabled = True
        self.dispatch_paused_reason: str | None = None
        self.restored = False
        if store is not None:
            if store.is_empty():
                self._flush(initial=True)
            else:
                self._restore(store.load(), resume_dispatch_on_restore)

    # ------------------------------------------------------------------ olaylar
    def log(self, text, level="info", robot=None):
        e = {"t": round(self.clock(), 1), "text": text, "level": level, "robot": robot}
        self.events.append(e)
        self.events = self.events[-80:]
        if self.store is not None:
            self._new_logs.append(e)

    def _emit(self, type_, **data):
        """ERP'ye gidecek alan olayi. Zarf/teslim katmani (events.py) disarida."""
        self.domain_events.append({"type": type_, "sim_t": round(self.clock(), 3),
                                   "occurred_at": self.wall_clock(), "data": data})

    def pallet_info(self, pallet_id):
        p = self.pallets.get(pallet_id or "")
        if not p:
            return {"id": pallet_id}
        return {"id": p.id, "sku": p.sku, "lot": p.lot, "weight_kg": p.weight_kg}

    def _order_event(self, type_, t):
        if t.kind != "transport":
            return
        self._emit(type_, order_id=t.id, external_ref=t.external_ref, source=t.source,
                   state=t.state, robot=t.robot, pallet=self.pallet_info(t.pallet_id),
                   **{"from": f"station:{t.pick}", "to": f"station:{t.drop}"},
                   failure_code=t.failure_code, message=t.message)

    # ------------------------------------------------------------------ alarmlar
    @_uow
    def raise_alarm(self, kind, message, level="error", robot=None, pallet_id=None, task_id=None,
                    subject=None):
        a = Alarm(self._next_alarm, kind, message, level, robot, pallet_id, task_id,
                  created=self.clock(), subject=subject, created_at=self.wall_clock())
        self._next_alarm += 1
        self.alarms[a.id] = a
        self.log(f"ALARM: {message}", level, robot=robot)
        self._emit("alarm.raised", alarm=asdict(a))
        return a

    @_uow
    def resolve_alarm(self, alarm_id, resolution="", by=None):
        a = self.alarms.get(alarm_id)
        if not a:
            return None, Rejection("NOT_FOUND", f"alarm yok: {alarm_id}")
        if a.resolved is not None:
            return a, Rejection("ALARM_RESOLVED", "alarm zaten cozulmus")
        a.resolved, a.resolution, a.by = self.clock(), resolution or "onaylandi", by
        a.resolved_at = self.wall_clock()
        if a.kind == "charge_failed" and a.robot:
            self.charge_attempts.pop(a.robot, None)      # operator bakti: yeniden denenebilir
        self.log(f"Alarm {a.id} cozuldu: {a.resolution}" + (f" ({by})" if by else ""), robot=a.robot)
        self._emit("alarm.resolved", alarm=asdict(a))
        return a, None

    @_uow
    def raise_alarm_once(self, kind, subject, message, level="error", robot=None, task_id=None):
        """Ayni (tur, konu) icin acik alarm varsa yenisini acma (ornek: webhook kesintisi
        sirasinda her dead olay icin ayri alarm -> alarm olayi -> dead dongusunu onler)."""
        for a in self.open_alarms():
            if a.kind == kind and a.subject == subject:
                return a
        return self.raise_alarm(kind, message, level, robot=robot, task_id=task_id, subject=subject)

    def _clear_alarms(self, robot, kinds, resolution):
        for a in self.open_alarms():
            if a.robot == robot and a.kind in kinds:
                self.resolve_alarm(a.id, resolution, "sistem")

    def open_alarms(self):
        return [a for a in self.alarms.values() if a.resolved is None]

    # ------------------------------------------------------------------ paletler
    def _move_pallet(self, pallet_id, to, reason="order", t=None):
        """Palet defterinde konum degisikligi + pallet.moved olayi.
        to: "station:<ad>" | "robot:<ad>" | "unknown"."""
        p = self.pallets.setdefault(pallet_id, Pallet(pallet_id))
        frm = p.location
        if frm.startswith("station:"):
            st = self.stations.get(frm.split(":", 1)[1])
            if st and st.pallet == pallet_id:
                st.pallet = None
        if to.startswith("station:"):
            self._put_pallet(pallet_id, to.split(":", 1)[1])
        else:
            p.location, p.since, p.updated_at = to, self.clock(), self.wall_clock()
        if frm != to:
            self._emit("pallet.moved", pallet=self.pallet_info(pallet_id), reason=reason,
                       order_id=t.id if t else None, external_ref=t.external_ref if t else None,
                       **{"from": frm, "to": to})

    def robot_pallets(self, robot):
        return [p for p in self.pallets.values() if p.location == f"robot:{robot}"]

    def _put_pallet(self, pallet_id, station):
        """Paleti istasyona koy (istasyon ve palet defteri birlikte guncellenir)."""
        p = self.pallets.setdefault(pallet_id, Pallet(pallet_id))
        s = self.stations[station]
        s.pallet, s.since = pallet_id, self.clock()
        p.location, p.since, p.updated_at = f"station:{station}", self.clock(), self.wall_clock()

    def pallet_weight(self, pallet_id):
        p = self.pallets.get(pallet_id or "")
        return p.weight_kg if p else None

    def _can_carry(self, r: Robot, weight):
        return weight is None or r.payload_kg is None or weight <= r.payload_kg

    @staticmethod
    def _handles(r: Robot, load):
        return load in r.load_types

    # ------------------------------------------------------------------ gorevler
    def create_transport(self, pick, drop, robot=None, source="operator"):
        """Eski arayuz: (gorev, hata metni)."""
        t, rej = self.create_order(pick, drop, robot=robot, source=source)
        return t, (rej.message if rej else None)

    @_uow
    def create_order(self, pick, drop, robot=None, source="operator", external_ref=None,
                     priority=PRIORITY_DEFAULT, deadline=None, pallet=None, metadata=None,
                     request_hash=None):
        """Tasima siparisi: (gorev, None) ya da (None, Rejection). Dogrulama ve istasyon
        rezervasyonu tek adimda yapilir; cagiran kilit altinda cagirmali."""
        rej = self.check_order(pick, drop, robot, source, external_ref, priority, deadline, pallet)
        if rej:
            self.log(f"Gorev reddedildi ({pick} -> {drop}): {rej.message}", "warn")
            return None, rej
        pallet_id = self.stations[pick].pallet
        for k in ("sku", "lot", "weight_kg"):
            if pallet and pallet.get(k) is not None:
                setattr(self.pallets[pallet_id], k, pallet[k])
        t = Task(self._new_task_id(), "transport", pick=pick, drop=drop,
                 requested_robot=robot or None, created=self.clock(), source=source,
                 created_at=self.wall_clock(),
                 external_ref=external_ref, priority=int(priority), deadline=deadline,
                 pallet_id=pallet_id, metadata=dict(metadata or {}), request_hash=request_hash)
        self.stations[pick].reserved_by = t.id
        self.stations[drop].reserved_by = t.id
        self.tasks[t.id] = t
        self.order.append(t.id)
        if external_ref:
            self.by_ref[external_ref] = t.id
        self.log(f"{t.id} olusturuldu: {pick} -> {drop}" + (f" ({robot})" if robot else "")
                 + (f" [{external_ref}]" if external_ref else ""))
        self._order_event("order.accepted", t)
        return t, None

    @_uow
    def create_goto(self, robot, target, source="operator"):
        if robot not in self.robots or target not in self.stations:
            return None, "bilinmeyen robot/istasyon"
        t = Task(self._new_task_id(), "goto", target=target, requested_robot=robot,
                 created=self.clock(), source=source, created_at=self.wall_clock())
        self.tasks[t.id] = t
        self.order.append(t.id)
        self.log(f"{t.id}: {robot} -> {target}")
        return t, None

    def validate_transport(self, pick, drop, robot):
        """Eski arayuz: hata metni ya da None."""
        rej = self.check_transport(pick, drop, robot)
        return rej.message if rej else None

    def check_transport(self, pick, drop, robot=None, pallet=None):
        """Istasyon/palet/robot dogrulamasi -> Rejection ya da None."""
        for key, name in (("pick", pick), ("drop", drop)):
            if name not in self.stations:
                return Rejection("UNKNOWN_STATION", f"bilinmeyen istasyon: {name}", key)
        if pick == drop:
            return Rejection("SAME_STATION", "alma ve birakma ayni", "drop")
        sp, sd = self.stations[pick], self.stations[drop]
        for key, s in (("pick", sp), ("drop", sd)):
            if s.type == "charge":
                return Rejection("NOT_PALLET_STATION", "sarj istasyonu palet istasyonu degil", key)
        if not sp.pallet:
            return Rejection("PICK_EMPTY", f"{pick} istasyonunda palet yok", "pick")
        if sd.pallet:
            return Rejection("DROP_OCCUPIED", f"{drop} istasyonu dolu", "drop")
        if sp.reserved_by or sd.reserved_by:
            return Rejection("STATION_RESERVED", "istasyon baska bir goreve ayrilmis",
                             "pick" if sp.reserved_by else "drop",
                             {"task_id": sp.reserved_by or sd.reserved_by})
        if robot and robot not in self.robots:
            return Rejection("UNKNOWN_ROBOT", f"bilinmeyen robot: {robot}", "robot")
        if sp.load != sd.load:
            return Rejection("LOAD_MISMATCH", f"{pick} {sp.load} istasyonu, {drop} {sd.load} istasyonu",
                             "drop", {"pick_load": sp.load, "drop_load": sd.load})
        fleet = [self.robots[robot]] if robot else list(self.robots.values())
        if not any(self._handles(r, sp.load) for r in fleet):
            return Rejection("LOAD_TYPE_UNSUPPORTED",
                             f"{robot} {sp.load} tasiyamaz" if robot else f"filoda {sp.load} tasiyan robot yok",
                             "robot" if robot else "pick", {"load_type": sp.load})
        pallet = pallet or {}
        if pallet.get("id") and pallet["id"] != sp.pallet:
            return Rejection("PALLET_MISMATCH", f"{pick} istasyonundaki palet {sp.pallet}, "
                             f"siparisteki {pallet['id']}", "pallet.id", {"actual": sp.pallet})
        weight = pallet.get("weight_kg")
        if weight is None:
            weight = self.pallet_weight(sp.pallet)
        if weight is not None:
            fleet = [r for r in fleet if self._handles(r, sp.load)]
            if not any(self._can_carry(r, weight) for r in fleet):
                caps = [r.payload_kg for r in fleet if r.payload_kg is not None]
                return Rejection("OVERWEIGHT", f"palet {weight:.0f} kg, robot kapasitesi yetersiz",
                                 "pallet.weight_kg", {"max_payload_kg": max(caps) if caps else None})
        return None

    def check_order(self, pick, drop, robot=None, source="operator", external_ref=None,
                    priority=PRIORITY_DEFAULT, deadline=None, pallet=None):
        """Siparis seviyesi kontroller + check_transport."""
        if source == "erp" and self.mode == "auto":
            return Rejection("MODE_CONFLICT", "filo otomatik uretim modunda, ERP siparisi kabul edilmiyor")
        if (not isinstance(priority, int) or isinstance(priority, bool)
                or not PRIORITY_MIN <= priority <= PRIORITY_MAX):
            return Rejection("INVALID_FIELD", f"oncelik {PRIORITY_MIN}..{PRIORITY_MAX} arasi tam sayi olmali",
                             "priority")
        if deadline is not None and (isinstance(deadline, bool) or not isinstance(deadline, (int, float))):
            return Rejection("INVALID_FIELD", "teslim saati gecersiz", "deadline")
        if pallet is not None:
            w = pallet.get("weight_kg")
            if w is not None and (isinstance(w, bool) or not isinstance(w, (int, float)) or w < 0):
                return Rejection("INVALID_FIELD", "agirlik gecersiz", "pallet.weight_kg")
        existing = self.find_ref(external_ref) if external_ref else None
        if existing:
            return Rejection("DUPLICATE_EXTERNAL_REF", f"{external_ref} zaten var", "external_ref",
                             {"existing_order_id": existing})
        return self.check_transport(pick, drop, robot, pallet)

    @contextlib.contextmanager
    def transaction(self):
        """Birden fazla cagriyi tek yazima topla (ornek: siparis + idempotency kaydi)."""
        self._depth += 1
        try:
            yield self
        finally:
            self._depth -= 1
            if self._depth == 0:
                self._flush()

    def stage(self, table, row):
        """Core'a ait olmayan bir satiri (idempotency) siradaki commit'e ekle."""
        self._staged.setdefault(table, []).append(row)

    def find_ref(self, external_ref):
        """external_ref -> gorev id (bellekte yoksa kalici kayitta)."""
        tid = self.by_ref.get(external_ref)
        if tid is None and self.store is not None:
            row = self.store.task_by_ref(external_ref)
            tid = row["id"] if row else None
        return tid

    # ------------------------------------------------------------------ e-stop / dispatch
    @_uow
    def set_estop(self, robot, on, by=None):
        """robot: ad ya da 'all'. Durum kalicidir; yeniden baslatma e-stop'u kaldirmaz."""
        targets = list(self.robots) if robot in (None, "all") else [robot]
        if any(r not in self.robots for r in targets):
            return Rejection("UNKNOWN_ROBOT", f"bilinmeyen robot: {robot}", "robot")
        on = bool(on)
        for r in targets:
            self.estop_state[r] = on
            self.robots[r].estop = on
            self.estop_changes.append((r, on))
            if on:
                self.restart_pending[r] = True
                self._drop_grant(r)
            self.robots[r].restart_required = bool(self.restart_pending.get(r))
        self.log(f"ACIL DURDURMA {'AKTIF' if on else 'kaldirildi'}: {', '.join(targets)}"
                 + (f" ({by})" if by else "")
                 + ("" if on else "; hareket icin yeniden baslatma izni gerekli"), "error" if on else "warn")
        return None

    @_uow
    def authorize_restart(self, robot, by=None):
        """Acil durdurma kaldirildiktan sonra harekete acik izin: (izin verilen robotlar, ret).
        'all': acil durdurmasi suren ya da bagli olmayan robotlar atlanir. Izin saklanmaz: robot
        bagli degilse reddedilir (sonradan baglanip habersizce harekete gecmesin). Filo kilidi ancak
        robot izni aldigini bildirince kalkar (_sync_restart_lock); o ana kadar kalici kayitta durur."""
        single = robot not in (None, "all")
        targets = [robot] if single else list(self.robots)
        if single and robot not in self.robots:
            return [], Rejection("UNKNOWN_ROBOT", f"bilinmeyen robot: {robot}", "robot")
        done = []
        for name in targets:
            r = self.robots[name]
            if r.estop or self.estop_state.get(name):
                if single:
                    return [], Rejection("ESTOP_ACTIVE", f"{name}: once acil durdurma kaldirilmali", "robot")
                continue
            if not r.restart_required and not self.restart_pending.get(name):
                continue
            if r.state == "offline":
                if single:
                    return [], Rejection("ROBOT_OFFLINE", f"{name} bagli degil, izin iletilemez", "robot")
                continue
            if name in self.restart_granted:
                continue     # izin yolda, robotun onayi bekleniyor
            self.restart_pending[name] = r.restart_required = True
            self.restart_granted[name] = self.clock()
            self.restart_changes.append(name)
            done.append(name)
        if done:
            self.log(f"YENIDEN BASLATMA izni: {', '.join(done)}" + (f" ({by})" if by else ""), "warn")
        return done, None

    def restart_undelivered(self):
        """Kopru yok: onaylanmamis izinler duser. Kilit zaten kalkmamisti."""
        self.restart_changes.clear()
        self.restart_granted.clear()

    def bridge_reset(self):
        """Kopru baglantisi yenilendi: yolda kalmis komutlara guvenilmez. Bekleyen izinler duser;
        kilidini kaybetmis ajan sonraki durum mesajinda yeniden kilitlenir."""
        self.restart_undelivered()
        self.estop_changes.clear()
        self._relock.clear()

    def _drop_grant(self, name):
        self.restart_granted.pop(name, None)
        if name in self.restart_changes:
            self.restart_changes.remove(name)

    def _expire_grants(self):
        now = self.clock()
        for name, t in list(self.restart_granted.items()):
            if now - t > self.cfg.restart_confirm_timeout:
                self._drop_grant(name)
                self.log(f"{name}: yeniden baslatma izni robotta onaylanmadi, izin dustu; yeniden verin", "error",
                         robot=name)

    @staticmethod
    def _movable(r: Robot):
        return not r.estop and not r.restart_required

    @_uow
    def set_dispatch(self, on, by=None):
        self.dispatch_enabled = bool(on)
        self.dispatch_paused_reason = None if on else "operator"
        self.log(f"Gorev atama {'BASLATILDI' if on else 'DURAKLATILDI'}" + (f" ({by})" if by else ""),
                 "info" if on else "warn")

    # ------------------------------------------------------------------ mod
    @_uow
    def set_mode(self, mode):
        if mode not in MODES:
            return f"gecersiz mod: {mode}"
        self.mode = mode
        self.auto = mode == "auto"
        self.log(f"Calisma modu: {mode}")
        return None

    @_uow
    def set_auto(self, on):
        """Operator otomatik uretim anahtari. erp modunda acilamaz, auto modunda kapanamaz."""
        on = bool(on)
        if self.mode == "erp" and on:
            self.log("Otomatik uretim erp modunda acilamaz", "warn")
            return "erp modunda otomatik uretim acilamaz"
        if self.mode == "auto" and not on:
            self.log("Otomatik uretim auto modunda kapatilamaz (modu degistirin)", "warn")
            return "auto modunda otomatik uretim kapatilamaz"
        self.auto = on
        self.log(f"Otomatik uretim modu {'ACIK' if on else 'KAPALI'}")
        return None

    def cancel(self, task_id, by="operator"):
        """Eski arayuz: hata metni ya da None."""
        _, rej = self.cancel_order(task_id, by)
        return rej.message if rej else None

    @_uow
    def cancel_order(self, task_id, by="operator"):
        """Siradaki gorev hemen iptal; calisan goreve ajana guvenli iptal mesaji gider
        (durum 'cancelling', sonuc ajandan gelince kapanir). by: operator | erp."""
        t = self.tasks.get(task_id)
        if not t:
            return None, Rejection("NOT_FOUND", f"gorev yok: {task_id}")
        if t.state in FINAL_STATES:
            return t, Rejection("ORDER_FINISHED", f"{t.id} zaten bitti ({t.state})")
        code = "CANCELLED_BY_ERP" if by == "erp" else "CANCELLED_BY_OPERATOR"
        who = "ERP" if by == "erp" else "Operator"
        if t.state == "queued":
            t.failure_code = code
            self._close(t, "cancelled", f"{who} iptal etti")
            self.stats["cancelled"] += 1
            self.log(f"{t.id} iptal edildi ({who})")
            self._order_event("order.cancelled", t)
        elif t.state in ("assigned", "running"):
            t.state, t.failure_code = "cancelling", code
            self.agent_cmds.append((t.robot, {"cmd": "cancel", "id": t.id}))
            self.log(f"{t.id} iptal isteniyor ({who}), {t.robot} guvenli noktada duracak", "warn",
                     robot=t.robot)
        return t, None

    @_uow
    def relocate_pallet(self, pallet_id, station, by=None, note=""):
        """Operator paleti elle istasyona koydugunu bildirir (kurtarma)."""
        p = self.pallets.get(pallet_id)
        if not p:
            return None, Rejection("NOT_FOUND", f"palet yok: {pallet_id}")
        if station not in self.stations:
            return None, Rejection("UNKNOWN_STATION", f"bilinmeyen istasyon: {station}", "station")
        st = self.stations[station]
        if st.type == "charge":
            return None, Rejection("NOT_PALLET_STATION", "sarj istasyonu palet istasyonu degil", "station")
        if st.pallet and st.pallet != pallet_id:
            return None, Rejection("DROP_OCCUPIED", f"{station} istasyonu dolu ({st.pallet})", "station")
        if st.reserved_by:
            return None, Rejection("STATION_RESERVED", "istasyon bir goreve ayrilmis", "station",
                                   {"task_id": st.reserved_by})
        busy = [t for t in self._open_tasks() if t.pallet_id == pallet_id]
        if busy:
            return None, Rejection("STATION_RESERVED", "palet acik bir goreve bagli", None,
                                   {"task_id": busy[0].id})
        if p.location.startswith("robot:"):
            r = self.robots.get(p.location.split(":", 1)[1])
            if r and r.loaded:
                return None, Rejection("ROBOT_STILL_LOADED",
                                       f"{r.name} hala yuklu bildiriyor; once paleti indirin")
        self._move_pallet(pallet_id, f"station:{station}", reason="manual")
        self.log(f"{pallet_id} elle {station} istasyonuna kaydedildi" + (f" ({by})" if by else "")
                 + (f": {note}" if note else ""))
        for a in self.open_alarms():
            if a.pallet_id == pallet_id and a.kind in ("pallet_recovery", "pallet_unknown"):
                self.resolve_alarm(a.id, f"palet {station} istasyonuna kaydedildi", by)
        return p, None

    def _new_task_id(self):
        tid = f"T{self._next_id}"
        self._next_id += 1
        return tid

    def _close(self, t, state, msg=""):
        t.state, t.message, t.finished, t.finished_at = state, msg, self.clock(), self.wall_clock()
        self._touched_tasks.add(t.id)
        self._resume.pop(t.id, None)
        for name in (t.pick, t.drop):
            if name and self.stations[name].reserved_by == t.id:
                self.stations[name].reserved_by = None
        if t.robot and self.robots[t.robot].task_id == t.id:
            self.robots[t.robot].task_id = None

    # ------------------------------------------------------------------ atama
    def robot_available(self, r: Robot):
        """Tasima gorevi alabilir mi? Palet tutan (kurtarma bekleyen) robot alamaz."""
        return (r.state in ("idle", "charging") and not r.task_id and self._movable(r)
                and not r.charge_lock and not r.loaded and not self.robot_pallets(r.name)
                and (r.battery >= self.cfg.battery_ok if r.state == "charging"
                     else r.battery >= self.cfg.battery_low))

    def _dispatch_key(self, t, now_wall, seq):
        """Siralama: teslim saati gecmis olanlar once, sonra yuksek oncelik, erken teslim
        saati, eski gorev. Teslim saati duvar saatidir (sim zamani degil)."""
        overdue = t.deadline is not None and t.deadline <= now_wall
        return (0 if overdue else 1, -t.priority,
                t.deadline if t.deadline is not None else math.inf, seq)

    def queued_in_dispatch_order(self):
        now_wall = self.wall_clock()
        queued = [(i, self.tasks[tid]) for i, tid in enumerate(self.order)
                  if self.tasks[tid].state == "queued"]
        queued.sort(key=lambda it: self._dispatch_key(it[1], now_wall, it[0]))
        for t in (t for _, t in queued):
            if (t.deadline is not None and t.deadline <= now_wall
                    and t.id not in self._overdue_warned):
                self._overdue_warned.add(t.id)
                self.log(f"{t.id} teslim saati gecti, one alindi", "warn")
        return [t for _, t in queued]

    @_uow
    def dispatch(self):
        """Siradaki gorevleri uygun robotlara ata. Atanan (robot, gorev) listesi doner."""
        out = []
        if not self.dispatch_enabled:
            return out
        for t in self.queued_in_dispatch_order():
            if t.kind == "goto":
                r = self.robots[t.requested_robot]
                if r.state in ("idle", "charging") and not r.task_id and self._movable(r):
                    out.append(self._assign(t, r))
                continue
            weight = self.pallet_weight(t.pallet_id)
            sp = self.stations[t.pick]
            cands = [r for r in self.robots.values() if self.robot_available(r)
                     and (not t.requested_robot or r.name == t.requested_robot)
                     and self._handles(r, sp.load) and self._can_carry(r, weight)]
            if not cands:
                continue
            r = min(cands, key=lambda r: math.hypot(r.x - sp.x, r.y - sp.y))
            out.append(self._assign(t, r))
        return out

    def _assign(self, t, r):
        t.robot, t.state, t.started, t.started_at = r.name, "assigned", self.clock(), self.wall_clock()
        r.task_id = t.id
        msg = {"id": t.id, "kind": t.kind}
        if t.kind == "transport":
            msg["load_type"] = self.stations[t.pick].load
            for key in ("pick", "drop"):
                s = self.stations[getattr(t, key)]
                msg[key] = s.name
                msg[f"{key}_pose"] = [s.x, s.y, s.yaw]
                msg[f"{key}_zone"] = s.zone
                msg[f"{key}_wait"] = self.wait_points.get(s.zone)
        else:
            s = self.stations[t.target]
            msg.update(target=s.name, pose=[s.x, s.y, s.yaw])
            if self._is_charge(t):
                # Bilgi amacli: ajan yetkiyi hedef pozunu kendi 'home' ayariyla karsilastirarak dogrular
                msg["purpose"] = "charge"
        self.outbox.append((r.name, msg))
        self.log(f"{t.id} -> {r.name} atandi", robot=r.name)
        self._order_event("order.assigned", t)
        return r.name, t.id

    # ------------------------------------------------------------------ ajan mesajlari
    @_uow
    def on_robot_status(self, s: dict):
        r = self.robots.get(s.get("robot"))
        if not r:
            return
        was_offline = r.state == "offline"
        old_fault = (r.charge or {}).get("fault")
        for k in ("state", "step", "battery", "x", "y", "yaw", "loaded", "pallet", "estop", "gnss",
                  "autopilot", "restart_required", "charge_lock", "charge"):
            if k in s:
                setattr(r, k, s[k])
        if self.estop_state.get(r.name):
            r.estop = True     # komut edilen e-stop ajan bildirimiyle kalkmaz
        self._sync_restart_lock(r, s)
        fault = r.charge.get("fault") if isinstance(r.charge, dict) else None
        if fault and fault != old_fault and not r.task_id:
            # gorev disi sarj hatasi (kendiliginden donus, temas kaybi); gorevdeyken sonuc mesaji gelir
            self.raise_alarm_once("charge_failed", r.name, f"{r.name}: sarj hatasi [{fault}], operator gerekli",
                                  robot=r.name)
        r.last_seen = self.clock()
        if was_offline:
            self.log(f"{r.name} baglandi", robot=r.name)
        self._reconcile_status(r, s)
        t = self.tasks.get(r.task_id or "")
        if t and t.state in ("assigned", "running"):
            t.state, t.step = "running", s.get("step", t.step)
        # Palet alindi ani: gorevdeki robot yuklu bildirdi
        if (t and t.kind == "transport" and t.state in ("running", "cancelling")
                and not t.picked and s.get("loaded") is True):
            self._mark_picked(t, s.get("pallet"))

    def _sync_restart_lock(self, r, s):
        """Filo izin beklerken ajan kilidi bilmiyorsa (yeniden baslamis) e-stop'u yeniden uygula:
        once True, ajan True bildirince False. Boylece ajan yine izin bekler duruma gelir."""
        if not self.restart_pending.get(r.name):
            self._relock.discard(r.name)
            return
        self._expire_grants()
        if r.name in self.restart_granted and not s.get("estop") and not s.get("restart_required"):
            # Robot izni aldi (alani bildirmeyen eski ajan icin ilk durum mesaji yeterli)
            self._drop_grant(r.name)
            self._relock.discard(r.name)
            self.restart_pending[r.name] = r.restart_required = False
            self.log(f"{r.name}: yeniden baslatma izni robotta onaylandi", robot=r.name)
            return
        r.restart_required = True
        if r.name in self.restart_granted or self.estop_state.get(r.name) or "restart_required" not in s:
            return
        if r.name in self._relock:
            if s.get("estop"):
                self._relock.discard(r.name)
                self.estop_changes.append((r.name, False))
        elif not s["restart_required"]:
            self._relock.add(r.name)
            self.estop_changes.append((r.name, True))

    def _mark_picked(self, t, pallet=None):
        t.picked = True
        pid = t.pallet_id or pallet or self.stations[t.pick].pallet
        t.pallet_id = pid
        sp = self.stations[t.pick]
        if sp.pallet == pid:
            sp.pallet = None
        if pid:
            self._move_pallet(pid, f"robot:{t.robot}", reason="order", t=t)
        self._order_event("order.picked", t)

    @staticmethod
    def _failure_code(t, res, picked):
        code = res.get("code")
        if code in FAILURE_CODES:
            return code
        if t.kind == "goto":
            return "NAV_FAILED"
        return "DROP_FAILED" if picked else "PICK_FAILED"

    @_uow
    def on_task_result(self, res: dict):
        t = self.tasks.get(res.get("id"))
        if not t or t.state in FINAL_STATES:
            return   # bilinmeyen ya da zaten kapanmis: tekrar gelen sonuc yok sayilir
        r = self.robots.get(t.robot)
        ok = bool(res.get("ok"))
        msg = res.get("message", "")
        if t.kind == "transport" and (res.get("picked") or ok) and not t.picked:
            self._mark_picked(t, res.get("pallet"))   # alindi durumu kacirildiysa
        if ok:
            if t.state == "cancelling":
                self.log(f"{t.id} iptal gec kaldi, gorev zaten tamamlanmisti", "warn", robot=t.robot)
            t.failure_code = None
            if t.kind == "transport":
                pid = t.pallet_id or res.get("pallet")
                if pid:
                    self._move_pallet(pid, f"station:{t.drop}", reason="order", t=t)
                self.stats["done"] += 1
                if r:
                    r.tasks_done += 1
            elif r and self._is_charge(t):
                self.charge_attempts.pop(r.name, None)
                self._clear_alarms(r.name, ("charge_failed", "charger_blocked"), "sarj basladi")
            self._close(t, "done", msg)
            self.log(f"{t.id} tamamlandi", robot=t.robot)
            self._order_event("order.delivered", t)
            return
        cancelled = bool(res.get("cancelled")) or t.state == "cancelling"
        if cancelled:
            t.failure_code = t.failure_code or "CANCELLED_BY_OPERATOR"
        else:
            t.failure_code = self._failure_code(t, res, t.picked)
        if t.kind == "transport":
            self.stats["cancelled" if cancelled else "failed"] += 1
        self._close(t, "cancelled" if cancelled else "failed", msg)
        self.log(f"{t.id} {'iptal edildi' if cancelled else 'BASARISIZ'} [{t.failure_code}]"
                 + (f": {msg}" if msg else ""), "warn" if cancelled else "error", robot=t.robot)
        self._order_event("order.cancelled" if cancelled else "order.failed", t)
        if r and self._is_charge(t):
            self._charge_failed(r, t, cancelled, msg)
        if t.kind == "transport" and t.picked and t.pallet_id:
            # Palet robotta kaldi: operator kurtarmali (relocate) ya da robot bosaltilmali
            self.raise_alarm("pallet_recovery",
                             f"{t.pallet_id} paleti {t.robot} uzerinde kaldi ({t.id}), kurtarma gerekli",
                             robot=t.robot, pallet_id=t.pallet_id, task_id=t.id)

    # ------------------------------------------------------------------ bolge kilitleri
    def zone_request(self, robot, zone, op):
        if zone not in self.locks:
            return
        q = self.lock_queue[zone]
        if op == "acquire":
            if self.locks[zone] in (None, robot):
                self.locks[zone] = robot
                if robot in q:
                    q.remove(robot)
            elif robot not in q:
                q.append(robot)
                self.log(f"{robot}: {zone} bolgesi dolu ({self.locks[zone]}), bekliyor", robot=robot)
        elif op == "release":
            if robot in q:
                q.remove(robot)
            if self.locks[zone] == robot:
                self.locks[zone] = q.pop(0) if q else None
                if self.locks[zone]:
                    self.log(f"{zone} bolgesi {self.locks[zone]} robotuna verildi", robot=self.locks[zone])

    # ------------------------------------------------------------------ periyodik
    @_uow
    def tick(self):
        now = self.clock()
        for r in self.robots.values():
            if r.state != "offline" and now - r.last_seen > self.cfg.robot_timeout:
                r.state = "offline"
                self.log(f"{r.name} ile baglanti koptu", "error", robot=r.name)
                for z, owner in self.locks.items():
                    if owner == r.name:
                        self.zone_request(r.name, z, "release")
        self._expire_resume(now)
        self._expire_grants()
        self._battery_policy()
        self._traffic()
        if self.auto and self.mode != "erp" and self.dispatch_enabled:
            self._auto_production()
        return self.dispatch()

    # ------------------------------------------------------------------ trafik
    def _priority(self, r: Robot):
        t = self.tasks.get(r.task_id or "")
        return (1 if r.loaded else 0, -(t.created if t else self.clock()))

    def _set_hold(self, robot, by=None):
        if by:
            self.holds[robot] = {"by": by, "since": self.clock()}
            self.hold_changes.append((robot, True))
            self.log(f"Trafik: {robot} durdu, {by} gecis yapiyor", robot=robot)
        elif robot in self.holds:
            del self.holds[robot]
            self.hold_changes.append((robot, False))
            self.log(f"Trafik: {robot} yoluna devam ediyor", robot=robot)

    @staticmethod
    def _radius(r: Robot):
        """Robotun (yukluyse yuk dahil) donerken supurdugu dis cemberin yaricapi; olcu yoksa None."""
        d = r.dims
        if not d:
            return None
        length, width = d["robot_length"], d["robot_width"]
        if r.loaded:
            length, width = max(length, d["load_length"]), max(width, d["load_width"])
        return math.hypot(length, width) / 2.0

    def hold_distance(self, a: Robot, b: Robot):
        """Merkezler arasi bekletme mesafesi. Sabit esik buyuk robotta govdeler degdikten sonra
        devreye giriyordu; olculer biliniyorsa dis cemberler + pay altina inmez."""
        ra, rb = self._radius(a), self._radius(b)
        if ra is None or rb is None:
            return self.cfg.traffic_hold_dist
        return max(self.cfg.traffic_hold_dist, ra + rb + self.cfg.traffic_margin)

    def _traffic(self):
        now = self.clock()
        movers = [r for r in self.robots.values() if r.state == "busy" and self._movable(r)]
        # Birakma kosullari
        for name, h in list(self.holds.items()):
            r, by = self.robots[name], self.robots.get(h["by"])
            d = math.hypot(r.x - by.x, r.y - by.y) if by else 1e9
            timeout = now - h["since"] > self.cfg.traffic_max_hold
            release = self.cfg.traffic_release_dist
            if by:
                release += self.hold_distance(r, by) - self.cfg.traffic_hold_dist
            if (d > release or not by or by.state != "busy" or not self._movable(by)
                    or r.state != "busy" or timeout):
                if timeout:
                    self.cooldown[tuple(sorted((name, h["by"])))] = now + self.cfg.traffic_cooldown
                    self.log(f"Trafik: {name} cok bekledi, kendi yolunu bulmasi icin serbest", "warn", robot=name)
                self._set_hold(name)
        # Yeni bekletmeler
        for i, a in enumerate(movers):
            for b in movers[i + 1:]:
                if a.name in self.holds or b.name in self.holds:
                    continue
                if self.cooldown.get(tuple(sorted((a.name, b.name))), 0) > now:
                    continue
                if math.hypot(a.x - b.x, a.y - b.y) < self.hold_distance(a, b):
                    win, lose = (a, b) if self._priority(a) >= self._priority(b) else (b, a)
                    self._set_hold(lose.name, win.name)

    def _is_charge(self, t):
        """Robotun KENDI sarj istasyonuna donus gorevi mi?"""
        r = self.robots.get(t.robot or t.requested_robot or "")
        return t.kind == "goto" and r is not None and t.target == r.home

    def _charge_failed(self, r, t, cancelled, msg):
        """Basarisiz / iptal edilen sarja donus: say, beklet, gerekiyorsa operatoru cagir."""
        a = self.charge_attempts.setdefault(r.name, {"n": 0, "next": 0.0})
        a["n"] = self.cfg.charge_max_attempts if t.failure_code in CHARGE_FATAL else a["n"] + 1
        a["next"] = self.clock() + self.cfg.charge_retry_delay
        if cancelled:
            return
        if t.failure_code != "NAV_FAILED" or a["n"] >= self.cfg.charge_max_attempts:
            self.raise_alarm_once("charge_failed", r.name, f"{r.name} sarj olamadi [{t.failure_code}]: {msg}",
                                  robot=r.name, task_id=t.id)

    def charger_blocker(self, r):
        """r'nin sarj istasyonunu isgal eden baska robot (yoksa None)."""
        s = self.stations.get(r.home)
        return s and next((o.name for o in self.robots.values() if o is not r and o.last_seen > 0
                           and math.hypot(o.x - s.x, o.y - s.y) < self.cfg.charger_clearance), None)

    def _battery_policy(self):
        now = self.clock()
        for r in self.robots.values():
            if r.state == "charging":
                self.charge_attempts.pop(r.name, None)
                self._clear_alarms(r.name, ("charge_failed", "charger_blocked"), "sarj basladi")
                continue
            if r.state != "idle" or r.task_id or not self._movable(r):
                continue
            if r.battery >= self.cfg.battery_low and not r.charge_lock:
                continue
            if any(t.state in OPEN_STATES and t.kind == "goto" and t.requested_robot == r.name
                   for t in self.tasks.values()):
                continue
            if r.loaded or self.robot_pallets(r.name):
                # Yuklu robot kendiliginden sarja yollanmaz: yuk once operatorce kurtarilmali
                self.raise_alarm_once("battery_loaded", r.name, f"{r.name} yuklu ve bataryasi dusuk "
                                      f"(%{r.battery:.0f}): yuku kurtarin, sonra sarja gonderin", robot=r.name)
                continue
            a = self.charge_attempts.get(r.name, {"n": 0, "next": 0.0})
            if a["n"] >= self.cfg.charge_max_attempts or now < a["next"]:
                continue         # sinir doldu: alarm acik, operator cozunce sayac sifirlanir
            other = self.charger_blocker(r)
            if other:
                self.raise_alarm_once("charger_blocked", r.name, f"{r.name} sarja gidemiyor: {r.home} istasyonunda "
                                      f"{other} var", level="warn", robot=r.name)
                continue
            self._clear_alarms(r.name, ("charger_blocked",), "istasyon bosaldi")
            self.log(f"{r.name} bataryasi dusuk (%{r.battery:.0f}), sarja gidiyor", "warn", robot=r.name)
            self.create_goto(r.name, r.home, source="system")

    def _open_tasks(self):
        return [t for t in self.tasks.values() if t.state in OPEN_STATES]

    def _free(self, kind):
        return [s for s in self.stations.values()
                if s.type == kind and not s.pallet and not s.reserved_by]

    def _full(self, kind, min_age=0.0):
        now = self.clock()
        return [s for s in self.stations.values()
                if s.type == kind and s.pallet and not s.reserved_by and now - s.since >= min_age]

    def _auto_production(self):
        now = self.clock()  # noqa: F841
        # Sevkiyat: tir paleti alip goturur, yeni mal ile mal kabule geri getirir
        for s in self._full("outbound", self.cfg.auto_ship_time):
            free_in = [d for d in self._free("inbound") if d.load == s.load]
            if free_in:
                dst = free_in[0]
                self.sim_actions.append({"op": "move_pallet", "pallet": s.pallet,
                                         "x": dst.x, "y": dst.y, "yaw": dst.yaw})
                pid = s.pallet
                self.log(f"Tir {s.name} istasyonundan {pid} paletini sevk etti, "
                         f"{dst.name} istasyonuna yeni mal geldi")
                s.pallet = None
                self._move_pallet(pid, f"station:{dst.name}", reason="auto_ship")
                self.stats["shipped"] += 1
        busy_robots = len(self._open_tasks())
        usable = sum(1 for r in self.robots.values() if r.state != "offline" and self._movable(r))
        if busy_robots >= usable:
            return
        # Oncelik: uretimden sevkiyata > depodan uretime > mal kabulden depoya
        flows = [("production", "outbound", self.cfg.auto_process_time),
                 ("storage", "production", 0.0),
                 ("inbound", "storage", 0.0)]
        for src, dst, age in flows:
            free = self._free(dst)
            for f in self._full(src, age):      # ayni yuk tipindeki bos hedefe
                d = next((d for d in free if d.load == f.load), None)
                if d:
                    self.create_transport(f.name, d.name, source="auto")
                    return

    # ------------------------------------------------------------------ kalicilik
    MEMORY_TASKS_MAX = 1000     # store varken bellekte tutulan en fazla gorev (bitenler budanir)

    def _meta(self):
        return {"next_task_id": self._next_id, "next_alarm_id": self._next_alarm,
                "stats": dict(self.stats), "mode": self.mode, "auto": self.auto,
                "estop": dict(self.estop_state), "restart": dict(self.restart_pending)}

    def _changed(self, kind, key, data, ignore=()):
        fp = json.dumps({k: v for k, v in data.items() if k not in ignore}, sort_keys=True, default=str)
        if self._saved.get((kind, key)) == fp:
            return None
        return fp

    def _flush(self, initial=False):
        events, self.domain_events = self.domain_events, []
        staged, self._staged = self._staged, {}
        if self.store is None:
            self._touched_tasks.clear()
            self.domain_events = events[-200:]   # bellek modu: son olaylar teshis/test icin
            return
        saved = {}
        tasks = []
        ids = self._touched_tasks | {t.id for t in self.tasks.values() if t.state in OPEN_STATES}
        for tid in ids:
            t = self.tasks.get(tid)
            if t is None:
                continue
            d = asdict(t)
            fp = self._changed("t", tid, d, ignore=("step",))
            if fp:
                tasks.append(d)
                saved[("t", tid)] = fp
        pallets, alarms = [], []
        for p in self.pallets.values():
            d = asdict(p)
            fp = self._changed("p", p.id, d)
            if fp:
                pallets.append(d)
                saved[("p", p.id)] = fp
        for a in self.alarms.values():
            d = asdict(a)
            fp = self._changed("a", a.id, d)
            if fp:
                alarms.append(d)
                saved[("a", a.id)] = fp
        meta = self._meta()
        fp = self._changed("m", "meta", meta)
        batch_meta = {}
        if fp:
            batch_meta = dict(meta)
            saved[("m", "meta")] = fp
        if initial:
            batch_meta["initialized"] = self.wall_clock()
        batch = {"now": self.wall_clock(), "tasks": tasks, "pallets": pallets, "alarms": alarms,
                 "meta": batch_meta, "log": self._new_logs, "events": events, **staged}
        if not (tasks or pallets or alarms or batch_meta or self._new_logs or events or staged):
            return
        try:
            self.store.commit(batch)
        except Exception:
            # Yazilamadi: olaylar kaybolmasin, bir sonraki flush'ta tekrar denenir
            self.domain_events = events + self.domain_events
            for k, rows in staged.items():
                self._staged.setdefault(k, [])[:0] = rows
            raise
        self._saved.update(saved)
        self._touched_tasks.clear()
        self._new_logs = []
        self._prune_memory()

    def _prune_memory(self):
        if len(self.tasks) <= self.MEMORY_TASKS_MAX:
            return
        drop = [tid for tid in self.order if self.tasks[tid].state in FINAL_STATES]
        drop = drop[:len(self.tasks) - self.MEMORY_TASKS_MAX // 2]
        for tid in drop:
            t = self.tasks.pop(tid)
            self._saved.pop(("t", tid), None)
            if t.external_ref:
                self.by_ref.pop(t.external_ref, None)
        dropped = set(drop)
        self.order = [tid for tid in self.order if tid not in dropped]

    def _restore(self, data, resume_dispatch):
        """Kalici veriden geri yukleme. Yarim kalan (assigned/running/cancelling) gorevler
        robota bagli kalir; ajan resume_timeout icinde ayni gorevi bildirirse devam eder,
        aksi halde FLEET_RESTART/ROBOT_LOST ile kapanir (bkz. _reconcile_status)."""
        self._depth += 1       # geri yukleme bitene kadar yazma yok
        try:
            m = data["meta"]
            self._next_id = int(m.get("next_task_id", 1))
            self._next_alarm = int(m.get("next_alarm_id", 1))
            self.stats.update(m.get("stats", {}))
            db_mode = m.get("mode")
            if db_mode in MODES and db_mode != self.mode:
                self.log(f"Calisma modu kalici kayittan: {db_mode} (parametre: {self.mode})", "warn")
                self.mode = db_mode
            self.auto = (self.mode == "auto") or (self.mode == "manual" and bool(m.get("auto")))
            self.estop_state = {r: bool(v) for r, v in (m.get("estop") or {}).items() if r in self.robots}
            for r, on in self.estop_state.items():
                self.robots[r].estop = on
                self.estop_changes.append((r, on))
            # Eski kayitta "restart" yok: etkin e-stop kalkinca izin yine istenir
            pending = {**self.estop_state, **(m.get("restart") or {})}
            self.restart_pending = {r: bool(v) for r, v in pending.items() if r in self.robots}
            for r, on in self.restart_pending.items():
                self.robots[r].restart_required = on
            # Paletler: tek dogru kaynak defter; istasyonlar ondan kurulur
            for st in self.stations.values():
                st.pallet = None
            self.pallets = {}
            pfields = {f.name for f in dataclasses.fields(Pallet)}
            lost = []
            for d in data["pallets"]:
                p = Pallet(**{k: v for k, v in d.items() if k in pfields})
                self.pallets[p.id] = p
                if p.location.startswith("station:"):
                    st = self.stations.get(p.location.split(":", 1)[1])
                    if st and not st.pallet:
                        st.pallet, st.since = p.id, self.clock()
                    else:
                        p.location = "unknown"
                        lost.append(p.id)
            # Gorevler
            tfields = {f.name for f in dataclasses.fields(Task)}
            for d in data["tasks"]:
                t = Task(**{k: v for k, v in d.items() if k in tfields})
                self.tasks[t.id] = t
                self.order.append(t.id)
                if t.external_ref:
                    self.by_ref[t.external_ref] = t.id
            self._restore_t = self.clock()
            n_open = 0
            for t in [t for t in self.tasks.values() if t.state in OPEN_STATES]:
                n_open += 1
                if t.kind == "transport":
                    for name in (t.pick, t.drop):
                        if name in self.stations:
                            self.stations[name].reserved_by = t.id
                if t.state != "queued":
                    r = self.robots.get(t.robot)
                    if r:
                        r.task_id = t.id
                        self._resume[t.id] = self.clock() + self.resume_timeout
                    else:
                        self._fail_restored(t, None, "ROBOT_LOST")
            afields = {f.name for f in dataclasses.fields(Alarm)}
            for d in data["alarms"]:
                a = Alarm(**{k: v for k, v in d.items() if k in afields})
                self.alarms[a.id] = a
            self.events = list(data.get("log", []))[-80:]
            for pid in lost:
                self.raise_alarm("pallet_unknown", f"{pid} paletinin istasyonu artik yok, konum bilinmiyor",
                                 level="warn", pallet_id=pid)
            self.restored = True
            if not resume_dispatch:
                self.dispatch_enabled = False
                self.dispatch_paused_reason = "restore"
            self.log(f"Kalici veriden geri yuklendi: {n_open} acik gorev, {len(self.pallets)} palet"
                     + ("" if resume_dispatch else "; gorev atama operator onayina kadar DURAKLATILDI"),
                     "warn")
        finally:
            self._depth -= 1
        self._flush()

    def _reconcile_status(self, r, s):
        """Ajan durum mesajini yarim kalan gorevlerle karsilastir."""
        lr = s.get("last_result")
        if isinstance(lr, dict) and lr.get("id"):
            t = self.tasks.get(lr["id"])
            if t and t.robot == r.name and t.state in OPEN_STATES and t.state != "queued":
                self.on_task_result(lr)    # filo kapaliyken biten gorevin sonucu
        if "task_id" not in s:
            return   # eski ajan: zaman asimi beklenir
        for tid in [tid for tid in self._resume if self.tasks[tid].robot == r.name]:
            t = self.tasks[tid]
            if s.get("task_id") == tid:
                del self._resume[tid]
                self.log(f"{tid}: {r.name} gorevi surduruyor, devam", robot=r.name)
            else:
                self._fail_restored(t, r, "FLEET_RESTART")

    def _expire_resume(self, now):
        for tid, deadline in list(self._resume.items()):
            if now < deadline:
                continue
            t = self.tasks[tid]
            r = self.robots.get(t.robot)
            seen = r is not None and r.last_seen >= self._restore_t
            self._fail_restored(t, r, "FLEET_RESTART" if seen else "ROBOT_LOST")

    def _fail_restored(self, t, r, code):
        """Yeniden baslatmada dogrulanamayan gorevi kapat, paleti en guvenli yere koy."""
        seen = r is not None and r.last_seen >= self._restore_t
        alarm = None
        if t.kind == "transport" and t.pallet_id:
            on_robot = f"robot:{t.robot}"
            if seen and r.loaded:
                self._move_pallet(t.pallet_id, on_robot, reason="restore", t=t)
                t.picked = True
                alarm = "pallet_recovery"
            elif t.picked and seen:
                self._move_pallet(t.pallet_id, "unknown", reason="restore", t=t)
                alarm = "pallet_unknown"
            elif t.picked:
                alarm = "pallet_recovery"     # robot kayip, palet robotta kabul edilir
        t.failure_code = code
        msg = ("filo yeniden baslatildi, gorev durumu dogrulanamadi" if code == "FLEET_RESTART"
               else "robot yeniden baslatmadan sonra baglanmadi")
        self._close(t, "failed", msg)
        if t.kind == "transport":
            self.stats["failed"] += 1
        if r is not None:
            self.agent_cmds.append((r.name, {"cmd": "cancel", "id": t.id}))   # hala calisiyorsa dursun
        self.log(f"{t.id} BASARISIZ [{code}]: {msg}", "error", robot=t.robot)
        self._order_event("order.failed", t)
        if alarm:
            self.raise_alarm(alarm, f"{t.pallet_id} paleti icin kurtarma gerekli ({t.id}, {code})",
                             robot=t.robot, pallet_id=t.pallet_id, task_id=t.id)

    # ------------------------------------------------------------------ durum
    def snapshot(self):
        now = self.clock()
        recent = [self.tasks[i] for i in self.order[-40:]]
        resolved = [a.id for a in self.alarms.values() if a.resolved is not None]
        recent_alarms = set(resolved[-20:])     # acik alarmlar + son 20 cozulmus
        return {
            "t": round(now, 1),
            "auto": self.auto,
            "stats": self.stats,
            "robots": [asdict(r) for r in self.robots.values()],
            "tasks": [dict(asdict(t), state_text=STEP_TEXT.get(t.state, t.state)) for t in recent],
            "stations": [dict(asdict(s), zone=s.zone,
                              age=round(now - s.since, 0) if s.pallet else None)
                         for s in self.stations.values()],
            "locks": self.locks,
            "holds": self.holds,
            "lock_queue": self.lock_queue,
            "events": self.events[-40:],
            # Faz 6 (panel v2 icin, eklemeli; eski panel bunlari yok sayar)
            "mode": self.mode,
            "dispatch_enabled": self.dispatch_enabled,
            "dispatch_paused_reason": self.dispatch_paused_reason,
            "estop": {r: bool(self.estop_state.get(r, False)) for r in self.robots},
            "restart_required": {r.name: bool(r.restart_required) for r in self.robots.values()},
            "alarms": [asdict(a) for a in self.alarms.values()
                       if a.resolved is None or a.id in recent_alarms],
            "pallets": [asdict(p) for p in self.pallets.values()],
        }
