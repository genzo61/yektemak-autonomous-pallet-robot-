"""Filo modunda robot ajani.

Her robotta (namespace icinde) bir tane calisir. Gorevleri filo yoneticisinden
alir, MissionManager'in docking / lift / Nav2 yeteneklerini kullanarak yapar.

  ros2 run movera_tasks robot_agent --ros-args -r __ns:=/robot1 -p robot_name:=robot1

Konular:
  agent/task            (abone, String JSON)  filodan gelen gorev
  agent/estop           (abone, Bool)         acil durdurma
  agent/restart         (abone, Empty)        yeniden baslatma izni: acil durdurma kaldirildiktan sonra
                                              gorev ancak bu izinle surer (bkz. motion_gate)
  charger/feedback      (abone, String JSON)  sarj cihazi / BMS olcumu (charge_feedback:=hardware, bkz. charging)
  agent/cancel          (abone, String JSON)  {"cmd": "cancel", "id": ...} guvenli iptal
  /fleet/locks          (abone, String JSON)  bolge kilit tablosu
  /fleet/robot_status   (yayin, 2 Hz)         durum, konum (map), batarya
  /fleet/task_result    (yayin)               gorev sonucu
  /fleet/zone_request   (yayin)               kilit iste / birak
"""

import json
import math
import time

import rclpy
from nav2_msgs.msg import SpeedLimit
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool, Empty, Float64MultiArray, String

from movera_tasks.approach import (BatteryConfig, battery_decision, energy_ok, is_home_charge, loaded_decision,
                                   task_admission, transport_need)
from movera_tasks.charging import FULL, ChargeMonitor, charge_outcome, parse_feedback
from movera_tasks.geometry import normalize_angle, transform_point, yaw_from_quaternion
from movera_tasks.mission_manager import MissionError, MissionManager
from movera_tasks.motion_gate import RestartGate


class RobotAgent(MissionManager):

    def __init__(self):
        self.lift_seen = False     # joint_states'te lift goruldu mu
        super().__init__()
        p = self.declare_parameter
        p("robot_name", self.get_namespace().strip("/") or "robot")
        p("battery_per_meter", 0.25)      # %/m
        p("battery_idle_per_s", 0.004)    # %/s
        p("battery_start", 100.0)         # % (pil simule: gercek robotta BMS olcumu gelmeli)
        p("battery_charge_per_s", 0.6)    # %/s (sarjdayken)
        p("zone_release_distance", 4.0)   # m
        # true (liman, sadece RTK): RTK yokken dur, RTK kalitesine gore yavasla.
        # false (hibrit konumlama): kapali alanda RTK'nin olmamasi normaldir, konumu hakem verir.
        p("rtk_required", True)
        # Robotun kendi pil kurali (filodan bagimsiz, bkz. approach.battery_decision)
        p("battery_critical", 15.0)
        p("battery_resume", 40.0)
        # Sarj temasi: robot sarj noktasina bu kadar yakin degilse sarj olmaz (ince konumlama acikken)
        p("charge_min_current", 0.5)          # A: donanim olcumunde sarj sayilacak en az akim
        p("charge_contact_tolerance", 0.05)
        p("charge_feedback", "simulated")      # simulated | hardware (charger/feedback olcumu)
        p("charge_dock_attempts", 2)           # hizalama denemesi siniri
        p("charge_confirm_timeout", 5.0)       # s: hizalandiktan sonra sarj dogrulamasi icin en cok
        p("battery_reserve", 2.0)              # %: varista kalmasi gereken en az pil
        # localizer parametresi (amcl | map_server) MissionManager'da bildirilir
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        self.name = g("robot_name")
        self.bat_m, self.bat_idle, self.bat_charge = g("battery_per_meter"), g("battery_idle_per_s"), g("battery_charge_per_s")
        self.release_dist = g("zone_release_distance")
        self.rtk_required = bool(g("rtk_required"))
        self.bat_cfg = BatteryConfig(critical=float(g("battery_critical")), resume=float(g("battery_resume")),
                                     reserve=float(g("battery_reserve")))
        self.charge_lock = False   # kritik pil: resume'a kadar gorev alinmaz
        self.contact_tol = float(g("charge_contact_tolerance"))
        # ince konumlama yoksa (eski robot) park alanina 0.5 m yakinlik temas sayilir (simulasyon)
        self.charge = ChargeMonitor(source=str(g("charge_feedback")), slip_tolerance=0.10 if self.fine else 0.5,
                                    min_current=float(g("charge_min_current")))
        self.dock_attempts = max(1, int(g("charge_dock_attempts")))
        self.confirm_timeout = float(g("charge_confirm_timeout"))
        self.charge_fault = None   # son sarj / enerji hatasi (kod); sarj baslayinca temizlenir
        self.contact_losses = 0    # bu parkta sarj temasi kac kez koptu (yeniden hizalanma sinirli)
        self.dock_tried = False    # bu park icin hizalanma denendi (basarisizsa tekrar tekrar deneme)

        self.battery = float(g("battery_start"))
        self.gate = RestartGate()  # acil durdurma + yeniden baslatma izni
        self.hold = False          # filo trafik yonetimi: yol ver
        self.state = "idle"
        self.step = "Hazir"
        self.task = None
        self.pending = []
        self.loaded = False
        self.pallet = None
        self.locks = {}
        self.held = {}             # zone -> [x, y, sticky]
        self.map_offset = None     # odom -> map (dx, dy, dyaw)
        self.last_odom_xy = None
        self.last_t = time.time()
        self.returning = False
        self.idle_since = None
        self.under_pallet = False
        self.last_energy_check = 0.0
        self.cancel_id = None      # iptal istenen calisan gorev
        self.last_result = None    # (zaman, sonuc): filo yeniden baslarsa tekrar bildirilir
        self.gnss = None           # RTK durumu (liman senaryosu); None = GNSS yok
        self.base_speed = 100.0
        self.gnss_factor = 1.0

        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(String, "agent/task", self._on_task, 10)
        self.create_subscription(String, "agent/cancel", self._on_cancel, 10)
        self.create_subscription(Bool, "agent/estop", self._on_estop, latched)
        self.create_subscription(Empty, "agent/restart", self._on_restart, 10)
        self.create_subscription(String, "charger/feedback", self._on_charger, 10)
        self.create_subscription(Bool, "agent/hold", self._on_hold, latched)
        self.create_subscription(String, "gnss/quality", self._on_gnss, 10)
        # Costmap SpeedFilter cikisi (port_filters.launch.py); Nav2'ye dogrudan gitmez
        self.zone_limit = None
        self.create_subscription(SpeedLimit, "speed_limit_zone", self._on_zone_limit, 10)
        # Pixhawk (ArduPilot SITL) durumu: mod, arm, EKF; autopilot:=none iken gelmez
        self.autopilot = None
        self.create_subscription(String, "autopilot/status", self._on_autopilot, 10)
        self.create_subscription(String, "/fleet/locks", self._on_locks, latched)
        self.status_pub = self.create_publisher(String, "/fleet/robot_status", 10)
        self.result_pub = self.create_publisher(String, "/fleet/task_result", 10)
        self.zone_pub = self.create_publisher(String, "/fleet/zone_request", 10)
        self.create_timer(0.5, self._on_timer)

    # ------------------------------------------------------------------ abonelikler
    def _on_task(self, msg):
        try:
            t = json.loads(msg.data)
        except ValueError:
            return
        if isinstance(t, dict) and t.get("id"):
            self.pending.append(t)

    def _on_cancel(self, msg):
        try:
            tid = json.loads(msg.data).get("id")
        except (ValueError, AttributeError):
            return
        waiting = [t for t in self.pending if t.get("id") == tid]
        if waiting:
            # Henuz baslamamis: kuyruktan cikar, hareket yok
            self.pending = [t for t in self.pending if t.get("id") != tid]
            self.publish_result({"id": tid, "ok": False, "cancelled": True, "picked": False,
                                 "message": "baslamadan iptal edildi"})
        elif self.task and self.task.get("id") == tid:
            self.cancel_id = tid
            self.say(f"Gorev {tid}: iptal istendi, guvenli noktada durulacak")

    def check_cancel(self):
        """Guvenli iptal noktasi (navigasyon tick'i ve adim aralari)."""
        if self.cancel_id and self.task and self.cancel_id == self.task.get("id"):
            raise MissionError("operator iptal etti")

    def publish_result(self, res):
        res["robot"] = self.name
        self.last_result = (time.time(), res)
        self.result_pub.publish(String(data=json.dumps(res)))

    @property
    def estop(self):
        return self.gate.estop

    def _on_estop(self, msg):
        if msg.data != self.gate.estop:
            self.gate.set_estop(msg.data)
            self.stop()
            if msg.data and self.lift_seen:
                # lift konum komutuyla calisir: hareket halindeyse oldugu yukseklikte dursun
                self.lift_pub.publish(Float64MultiArray(data=[float(self.lift_pos)]))
            self.say("ACIL DURDURMA" if msg.data
                     else "Acil durdurma kaldirildi: yeniden baslatma izni bekleniyor")

    def _on_restart(self, _msg):
        was = self.gate.restart_required
        ok, why = self.gate.authorize()
        if was or not ok:
            self.say(f"Yeniden baslatma: {why}")

    def _on_charger(self, msg):
        fb = parse_feedback(msg.data)
        if fb is None:
            self.warn("charger/feedback mesaji gecersiz: temas yok sayiliyor")
        self.charge.on_feedback(self.sim_now(), fb)

    def _on_joints(self, msg):
        super()._on_joints(msg)
        self.lift_seen = self.lift_seen or self.lift_joint in msg.name

    def _on_autopilot(self, msg):
        try:
            self.autopilot = json.loads(msg.data)
        except ValueError:
            pass

    def _on_hold(self, msg):
        self.hold = msg.data

    # RTK kalitesine gore hiz katsayisi (config: gnss_speed_factors = FIX FLOAT SINGLE NONE)
    GNSS_MODES = ("FIX", "FLOAT", "SINGLE", "NONE")

    @property
    def GNSS_SPEED(self):  # noqa: N802
        if not hasattr(self, "_gnss_speed"):
            if not self.has_parameter("gnss_speed_factors"):
                self.declare_parameter("gnss_speed_factors", [1.0, 0.35, 0.15, 0.0])
            f = list(self.get_parameter("gnss_speed_factors").value)
            self._gnss_speed = dict(zip(self.GNSS_MODES, f))
        return self._gnss_speed

    def _on_gnss(self, msg):
        try:
            q = json.loads(msg.data)
        except ValueError:
            return
        prev = self.gnss["mode"] if self.gnss else None
        self.gnss = q
        f = self.GNSS_SPEED.get(q.get("mode"), 0.0) if self.rtk_required else 1.0
        if f != self.gnss_factor:
            self.gnss_factor = f
            self.publish_speed(self.base_speed)
        if prev and prev != q.get("mode"):
            self.info(f"RTK: {prev} -> {q.get('mode')}" + (f" ({q['zone']})" if q.get("zone") else ""))

    def publish_speed(self, percent):
        eff = percent * self.gnss_factor if self.gnss is not None else percent
        # Costmap hiz bolgesi (istasyon cevresi, kren alti...): en kucuk sinir gecerli
        if self.zone_limit is not None:
            eff = min(eff, self.zone_limit)
        super().publish_speed(max(1.0, eff) if eff < 100 else 100.0)

    def _on_zone_limit(self, msg):
        z = msg.speed_limit if (msg.percentage and 0.0 < msg.speed_limit < 100.0) else None
        if z != self.zone_limit:
            self.zone_limit = z
            self.publish_speed(self.base_speed)

    def _on_locks(self, msg):
        try:
            self.locks = json.loads(msg.data)
        except ValueError:
            pass

    def _on_amcl(self, msg):
        super()._on_amcl(msg)
        if self.odom is None:
            return
        p = msg.pose.pose
        ayaw = yaw_from_quaternion(p.orientation)
        ox, oy, oyaw = self.odom
        dyaw = normalize_angle(ayaw - oyaw)
        c, s = math.cos(dyaw), math.sin(dyaw)
        self.map_offset = (p.position.x - (c * ox - s * oy), p.position.y - (s * ox + c * oy), dyaw)

    def _on_odom(self, msg):
        super()._on_odom(msg)
        xy = self.odom[:2]
        if self.last_odom_xy is not None:
            d = math.hypot(xy[0] - self.last_odom_xy[0], xy[1] - self.last_odom_xy[1])
            if d < 1.0:
                self.battery = max(0.0, self.battery - d * self.bat_m * (self.bat_cfg.loaded_factor if self.loaded else 1.0))
        self.last_odom_xy = xy

    # ------------------------------------------------------------------ durum
    def map_pose(self):
        if self.odom is None:
            return 0.0, 0.0, 0.0
        if self.map_offset is None:
            return self.odom
        dx, dy, dyaw = self.map_offset
        x, y = transform_point((dx, dy, dyaw), self.odom[0], self.odom[1])
        return x, y, normalize_angle(self.odom[2] + dyaw)

    def distance_to(self, xy):
        x, y, _ = self.map_pose()
        return math.hypot(xy[0] - x, xy[1] - y)

    def odom_xy(self):
        return self.odom[:2] if self.odom is not None else (0.0, 0.0)

    def _on_timer(self):
        now = time.time()
        dt, self.last_t = now - self.last_t, now
        if self.state == "charging":
            self.battery = min(100.0, self.battery + self.bat_charge * dt)
        else:
            self.battery = max(0.0, self.battery - self.bat_idle * dt)
        self._release_far_zones()
        x, y, yaw = self.map_pose()
        state = "estop" if self.estop else self.state
        self.status_pub.publish(String(data=json.dumps({
            "robot": self.name, "state": state, "step": self.step,
            "battery": round(self.battery, 1), "x": round(x, 3), "y": round(y, 3), "yaw": round(yaw, 3),
            "loaded": self.loaded, "pallet": self.pallet, "estop": self.estop,
            "restart_required": self.gate.restart_required, "gnss": self.gnss, "charge_lock": self.charge_lock,
            "charge": self.charge.view(self.sim_now(), self.odom_xy(), self.battery, self.charge_fault),
            "autopilot": self.autopilot, "task_id": self.task["id"] if self.task else None,
            # Son sonuc 30 s tekrarlanir: filo o sirada yeniden basladiysa kaybolmasin
            "last_result": self.last_result[1] if self.last_result and now - self.last_result[0] < 30.0
            else None})))

    def say(self, text):
        self.step = text
        super().say(text)

    # ------------------------------------------------------------------ kancalar
    def guard(self):
        if not self.gate.locked:
            return self.wait_autonomy(only_manual=True)
        t0 = self.sim_now()
        self.stop()
        while self.gate.locked and rclpy.ok():
            self.stop()
            rclpy.spin_once(self, timeout_sec=0.1)
        self.say("Yeniden baslatma izni verildi, kalinan yerden devam ediliyor")
        return self.sim_now() - t0

    def gnss_lost(self):
        return self.rtk_required and self.gnss is not None and self.gnss.get("mode") == "NONE"

    def nav_paused(self):
        return self.gate.locked or self.hold or self.gnss_lost() or bool(self.autonomy_blocked)

    def wait_resume(self):
        """Acil durdurma, trafik beklemesi ya da otonom kilidi (konum kaybi, manuel mod) bitene kadar dur."""
        prev = self.step
        while self.nav_paused() and rclpy.ok():
            if self.gate.locked:
                self.step = f"Bekliyor: {self.gate.reason}"
            elif self.gnss_lost():
                self.step = "RTK sinyali yok, konum guvenilir degil: bekleniyor"
            elif self.hold:
                self.step = "Trafik: diger robota yol veriliyor"
            elif self.autonomy_blocked:
                self.step = f"Otonom surus bekliyor: {self.autonomy_blocked}"
            self.stop()
            rclpy.spin_once(self, timeout_sec=0.1)
        self.step = prev

    def on_nav_tick(self):
        # Park alanina donerken yeni gorev geldiyse donusu yarida kes. Filonun sarja donus emri ise
        # ayni hedeftir: donus kesilmez, varinca emir oradan tamamlanir (iki donus cakismaz).
        if self.returning and any(not is_home_charge(t, self.home) for t in self.pending):
            self.cancelTask()
            raise MissionError("yeni gorev geldi")
        if self.cancel_id and self.task and self.cancel_id == self.task.get("id"):
            self.cancelTask()
            self.check_cancel()
        if self.loaded and self.task and self.task.get("drop_pose") and time.time() - self.last_energy_check > 5.0:
            self.last_energy_check = time.time()
            try:
                self.loaded_check(self.task["drop_pose"])
            except MissionError:
                self.cancelTask()
                raise

    # ------------------------------------------------------------------ bolge kilitleri
    def zone_msg(self, zone, op):
        self.zone_pub.publish(String(data=json.dumps({"robot": self.name, "zone": zone, "op": op})))

    def acquire_zone(self, zone, station_xy, wait_pose):
        """Bolge kilidini al; doluysa bekleme noktasina git ve sira bekle."""
        if not zone:
            return
        self.zone_msg(zone, "acquire")
        self.spin_for(1.0)
        if self.locks.get(zone) != self.name:
            self.say(f"{zone} bolgesi dolu, bekleme noktasina gidiliyor")
            if wait_pose:
                self.navigate(*wait_pose, f"{zone} bekleme")
            last = 0.0
            while self.locks.get(zone) != self.name and rclpy.ok():
                self.check_cancel()
                if time.time() - last > 2.0:
                    self.zone_msg(zone, "acquire")
                    last = time.time()
                self.say(f"{zone} bolgesi icin sira bekleniyor")
                self.spin_for(0.5)
        self.held[zone] = [station_xy[0], station_xy[1], True]

    def finish_zone(self, zone):
        """Bolgedeki is bitti; robot uzaklasinca kilit otomatik birakilir."""
        if zone in self.held:
            self.held[zone][2] = False

    def _release_far_zones(self):
        x, y, _ = self.map_pose()
        for zone, (zx, zy, sticky) in list(self.held.items()):
            if not sticky and math.hypot(x - zx, y - zy) > self.release_dist:
                self.zone_msg(zone, "release")
                del self.held[zone]

    # ------------------------------------------------------------------ gorevler
    def predock(self, pose):
        x, y, yaw = pose
        d = self.cfg["predock_distance"]
        return x - d * math.cos(yaw), y - d * math.sin(yaw), yaw

    def battery_check(self, picked):
        """Gorev icindeki pil kontrol noktasi: alinmamis gorev kritik pilde birakilir."""
        d = battery_decision(self.battery, True, picked, self.charge_lock, self.bat_cfg)
        if d == "abort":
            self.charge_lock = True
            raise MissionError(f"pil kritik (%{self.battery:.0f}), gorev birakildi, sarja gidiliyor",
                               "BATTERY_CRITICAL")
        if d == "finish" and not self.charge_lock:
            self.charge_lock = True
            self.warn(f"Pil kritik (%{self.battery:.0f}): yuk teslim edilip sarja gidilecek")

    def pick_energy_check(self, t):
        """Yuku kaldirmadan once: teslim ve sarja donuse yetmeyecekse hic alma (yol uzamis olabilir)."""
        need = transport_need(t["pick_pose"], t["pick_pose"], t["drop_pose"], self.home, self.bat_m, self.bat_cfg)
        if self.battery < need:
            self.charge_lock = True
            raise MissionError(f"pil (%{self.battery:.0f}) teslim ve donuse yetmiyor (gereken %{need:.0f}): yuk alinmadi, "
                               "sarja gidiliyor", "ENERGY_INSUFFICIENT")

    def loaded_check(self, drop):
        """Yuk robottayken pil kurali: teslime yetiyorsa bitir; yetmiyorsa oldugu yerde guvenli dur.
        Yuk robotta kalir, filo operator alarmi acar (pallet_recovery)."""
        d = loaded_decision(self.battery, self.distance_to(drop), self.bat_m, self.charge_lock, self.bat_cfg)
        if d == "hold":
            self.charge_lock, self.charge_fault = True, "ENERGY_INSUFFICIENT"
            raise MissionError(f"pil (%{self.battery:.0f}) teslim noktasina yetmiyor: yuklu guvenli durus, "
                               "operator gerekli", "ENERGY_INSUFFICIENT")
        if d == "finish" and not self.charge_lock:
            self.charge_lock = True
            self.warn(f"Pil kritik (%{self.battery:.0f}): yuk teslim edilip sarja gidilecek")

    def do_transport(self, t):
        picked = False
        pallet = None
        try:
            px, py, pyaw = t["pick_pose"]
            self.set_loaded(False)
            self.acquire_zone(t.get("pick_zone"), (px, py), t.get("pick_wait"))
            self.battery_check(False)
            self.navigate(*self.predock(t["pick_pose"]), f"{t['pick']} hazirlik")
            self.spin_for(1.0)
            self.check_cancel()
            self.battery_check(False)
            self.pick_energy_check(t)
            self.say(f"{t['pick']}: palet olculuyor")
            self.dock_at(t["pick_pose"])
            self.check_cancel()        # palet altinda, lift asagida: geri cikilir
            self.say(f"{t['pick']}: lift kalkiyor")
            self.move_lift(self.cfg["lift_up"])
            pallet = self.attach(True)
            picked, self.loaded, self.pallet = True, True, pallet
            self.under_pallet = False   # palet artik robotla birlikte; tasimada donebilir
            self.set_loaded(True)
            self.clearAllCostmaps()
            self.finish_zone(t.get("pick_zone"))

            self.check_cancel()
            dx, dy, dyaw = t["drop_pose"]
            self.loaded_check((dx, dy))
            self.acquire_zone(t.get("drop_zone"), (dx, dy), t.get("drop_wait"))
            self.navigate(dx, dy, dyaw, f"{t['drop']} birakma ({pallet or 'palet'})")
            self.fine_position((dx, dy, dyaw), f"{t['drop']} birakma")
            self.check_cancel()
            self.say(f"{t['drop']}: palet indiriliyor")
            self.move_lift(self.cfg["lift_release"])
            self.attach(False)
            self.move_lift(0.0)
            self.loaded, self.pallet = False, None
            self.say(f"{t['drop']}: paletin altindan cikiliyor")
            self.drive_straight(self.cfg["undock_distance"], 0.15)
            self.under_pallet = False
            self.set_loaded(False)
            self.clearAllCostmaps()
            self.finish_zone(t.get("drop_zone"))
            return {"ok": True, "pallet": pallet, "message": "tamam"}
        except MissionError as e:
            self.stop()
            if not picked:
                # Palet kilitlenmeden hata: lift'i indir ve palet altindaysa duz geri cik
                if self.under_pallet:
                    self.leave_pallet_backwards()
                else:
                    try:
                        self.move_lift(0.0)
                    except MissionError:
                        pass
            for z in (t.get("pick_zone"), t.get("drop_zone")):
                self.finish_zone(z)
            cancelled = bool(self.cancel_id and self.cancel_id == t.get("id"))
            return {"ok": False, "picked": picked, "pallet": pallet, "message": str(e),
                    "cancelled": cancelled, "code": e.code}

    def dock_charger(self):
        """Sarj noktasina ince konumlan; temas toleransi saglanirsa docked. Deneme sayisi sinirli."""
        self.charge.undock()
        self.dock_tried = True
        if not self.fine:
            if self.distance_to(self.home) < 0.5:
                self.charge.set_docked(self.odom_xy())
            return self.charge.docked
        for attempt in range(self.dock_attempts):
            err = self.fine_position(tuple(self.home), "sarj noktasi")
            if err is not None and err[0] <= self.contact_tol:
                self.charge.set_docked(self.odom_xy())
                self.say(f"Sarj noktasina hizalandi ({err[0] * 100:.1f} cm, tahmini)")
                return True
            self.warn(f"Sarj noktasina hizalanamadi (deneme {attempt + 1}/{self.dock_attempts})")
        self.charge_fault = "DOCK_FAILED"
        self.say("Sarj noktasina hizalanamadi: operator kontrolu gerekli")
        return False

    def charge_state(self):
        """(temas var mi, sarj oluyor mu)"""
        now, xy = self.sim_now(), self.odom_xy()
        return self.charge.contact(now, xy), self.charge.charging(now, xy, self.battery)

    def do_charge(self, t):
        """Kendi sarj istasyonuna git, hizalan ve sarjin basladigini dogrula (basari: bkz. charging)."""
        if not (self.charge.docked and self.charge_state()[0]):
            self.navigate(*t["pose"], t.get("target", "sarj istasyonu"))
            self.dock_charger()
        end = self.sim_now() + self.confirm_timeout
        contact, charging = self.charge_state()
        while self.charge.docked and not charging and self.battery < FULL and self.sim_now() < end and rclpy.ok():
            self.check_cancel()
            self.spin_for(0.1)
            contact, charging = self.charge_state()
        code, msg = charge_outcome(self.charge.docked, contact, charging, self.battery)
        self.charge_fault = code
        return {"ok": code is None, "message": msg, "code": code, "arrived": True, "docked": self.charge.docked,
                "contact": contact, "charging": charging, "feedback": self.charge.source}

    def do_goto(self, t):
        try:
            self.set_loaded(self.loaded)
            self.check_cancel()
            if is_home_charge(t, self.home):
                return self.do_charge(t)
            self.navigate(*t["pose"], t.get("target", "hedef"))
            return {"ok": True, "message": "ulasildi", "arrived": True}
        except MissionError as e:
            cancelled = bool(self.cancel_id and self.cancel_id == t.get("id"))
            return {"ok": False, "message": str(e), "cancelled": cancelled, "code": e.code}

    def refuse(self, t, code, message):
        """Gorevi hareket etmeden reddet."""
        if code == "BATTERY_CRITICAL":
            self.charge_lock = True
        elif code == "ENERGY_INSUFFICIENT":
            self.charge_lock = True
            if is_home_charge(t, self.home):      # istasyona bile yetmiyor: operator gerekli
                self.charge_fault = code
        self.publish_result({"id": t["id"], "ok": False, "picked": False, "code": code, "message": message})
        self.say(f"Gorev {t['id']} reddedildi: {message}")

    def return_home(self):
        """Is yokken kendiliginden park / sarj alanina don (filodan bagimsiz)."""
        self.idle_since = None
        if not energy_ok(self.battery, self.distance_to(self.home), self.bat_m, False, self.bat_cfg):
            self.charge_lock, self.charge_fault = True, "ENERGY_INSUFFICIENT"
            self.say(f"Enerji (%{self.battery:.0f}) sarj istasyonuna yetmiyor: yerinde bekleniyor, operator gerekli")
            return
        self.returning = True
        self.step = "Park alanina donuyor"
        try:
            self.navigate(*self.home, "park alani")
            self.dock_charger()
        except MissionError as e:
            self.warn(f"Park alanina donulemedi: {e}")
        self.returning = False

    def idle_tick(self):
        """Gorev yokken: sarj durumu, temas kaybi, park alanina donus."""
        if self.under_pallet:
            self.leave_pallet_backwards()
        # map_offset ilk poz gelene kadar yok: o zamana kadar evde sayilmaz (AMCL'siz modda odom = map)
        at_home = self.map_offset is not None and self.distance_to(self.home) < 0.5
        if not self.fine and at_home and not self.charge.docked:
            self.charge.set_docked(self.odom_xy())
        _, charging = self.charge_state()
        if self.charge.lost(self.sim_now(), self.odom_xy()):
            self.charge.undock()
            self.contact_losses += 1
            self.charge_fault = "CONTACT_LOST"
            self.dock_tried = self.contact_losses >= self.dock_attempts     # yeniden hizalanma sinirli
            self.say(f"Sarj temasi koptu ({self.contact_losses}. kez)")
        self.state = "charging" if charging else "idle"
        if charging:
            self.charge_fault = None
            self.step = f"Sarj oluyor (%{self.battery:.0f})"
        elif self.charge_lock:
            self.step = f"Pil kritik (%{self.battery:.0f}): sarj bekleniyor" + (
                f" [{self.charge_fault}]" if self.charge_fault else "")
        # Is bitti, yeni gorev yok: istasyon sirasini bosaltmak ve sarj olmak icin park alanina don
        # (bolge kilidi robot uzaklasinca birakilir). Palet uzerindeyken kendiliginden donulmez.
        if self.loaded:
            return
        if not at_home and self.idle_since is not None and self.sim_now() - self.idle_since > 3.0:
            self.return_home()
        elif (at_home and self.fine and not self.charge.docked and not self.dock_tried
              and self.idle_since is None and self.battery < FULL):
            # park alanina elle / baska yoldan gelindi ya da temas koptu: hizalan
            try:
                self.dock_charger()
            except MissionError:
                pass

    def run(self):
        loc = self.get_parameter("localizer").value
        if loc == "amcl":
            self.setInitialPose(self.make_pose(*self.home))
        self.waitUntilNav2Active(localizer=loc)
        self.set_loaded(False)
        self.say("Hazir, filodan gorev bekleniyor")
        while rclpy.ok():
            self.guard()
            if self.charge_lock and self.battery >= self.bat_cfg.resume:
                self.charge_lock = False
                self.say(f"Pil %{self.battery:.0f}: tekrar gorev alinabilir")
            if not self.pending:
                self.idle_tick()
                self.spin_for(0.2)
                continue
            t = self.pending.pop(0)
            code, why = task_admission(t, self.battery, self.charge_lock, self.home, self.distance_to(self.home),
                                       self.bat_m, self.loaded, self.bat_cfg, self.map_pose()[:2])
            if code:
                self.refuse(t, code, why)
                if (self.idle_since is None and not is_home_charge(t, self.home)
                        and code in ("BATTERY_CRITICAL", "ENERGY_INSUFFICIENT")):   # sarja kendisi doner
                    self.idle_since = self.sim_now()
                continue
            self.task, self.state = t, "busy"
            self.contact_losses, self.charge_fault = 0, None
            if not is_home_charge(t, self.home):
                self.charge.undock()
                self.dock_tried = False
            self.say(f"Gorev {t['id']} basladi")
            res = self.do_transport(t) if t.get("kind") == "transport" else self.do_goto(t)
            res["id"] = t["id"]
            self.publish_result(res)
            self.task, self.state, self.cancel_id = None, "idle", None
            # sarj gorevi bittiyse (basarisiz bile olsa) robot kendiliginden yeniden denemez: tekrar
            # karari sinirli sayida filonundur
            self.idle_since = None if is_home_charge(t, self.home) else self.sim_now()
            self.say(f"Gorev {t['id']} {'tamamlandi' if res['ok'] else 'basarisiz: ' + res['message']}")


def main():
    rclpy.init()
    node = RobotAgent()
    try:
        node.run()
    except KeyboardInterrupt:
        pass
    finally:
        # launch SIGINT aldiginda rclpy context'i bizden once kapanabilir;
        # kapanmis publisher'a sifir hiz basmak RCLError uretiyordu.
        if rclpy.ok():
            node.stop()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
