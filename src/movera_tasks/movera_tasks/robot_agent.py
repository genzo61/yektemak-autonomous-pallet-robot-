"""Filo modunda robot ajani.

Her robotta (namespace icinde) bir tane calisir. Gorevleri filo yoneticisinden
alir, MissionManager'in docking / lift / Nav2 yeteneklerini kullanarak yapar.

  ros2 run movera_tasks robot_agent --ros-args -r __ns:=/robot1 -p robot_name:=robot1

Konular:
  agent/task            (abone, String JSON)  filodan gelen gorev
  agent/estop           (abone, Bool)         acil durdurma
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
from std_msgs.msg import Bool, String

from movera_tasks.approach import BatteryConfig, battery_decision
from movera_tasks.geometry import normalize_angle, transform_point, yaw_from_quaternion
from movera_tasks.mission_manager import MissionError, MissionManager


class RobotAgent(MissionManager):

    def __init__(self):
        super().__init__()
        p = self.declare_parameter
        p("robot_name", self.get_namespace().strip("/") or "robot")
        p("battery_per_meter", 0.25)      # %/m
        p("battery_idle_per_s", 0.004)    # %/s
        p("battery_charge_per_s", 0.6)    # %/s (sarjdayken)
        p("zone_release_distance", 4.0)   # m
        # true (liman, sadece RTK): RTK yokken dur, RTK kalitesine gore yavasla.
        # false (hibrit konumlama): kapali alanda RTK'nin olmamasi normaldir, konumu hakem verir.
        p("rtk_required", True)
        # Robotun kendi pil kurali (filodan bagimsiz, bkz. approach.battery_decision)
        p("battery_critical", 15.0)
        p("battery_resume", 40.0)
        # Sarj temasi: robot sarj noktasina bu kadar yakin degilse sarj olmaz (ince konumlama acikken)
        p("charge_contact_tolerance", 0.05)
        # localizer parametresi (amcl | map_server) MissionManager'da bildirilir
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        self.name = g("robot_name")
        self.bat_m, self.bat_idle, self.bat_charge = g("battery_per_meter"), g("battery_idle_per_s"), g("battery_charge_per_s")
        self.release_dist = g("zone_release_distance")
        self.rtk_required = bool(g("rtk_required"))
        self.bat_cfg = BatteryConfig(critical=float(g("battery_critical")), resume=float(g("battery_resume")))
        self.charge_lock = False   # kritik pil: resume'a kadar gorev alinmaz
        self.contact_tol = float(g("charge_contact_tolerance"))
        self.docked = False        # sarj noktasina ince konumlandi
        self.dock_tried = False    # bu park icin hizalanma denendi (basarisizsa tekrar tekrar deneme)

        self.battery = 100.0
        self.estop = False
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
            self.pending.append(json.loads(msg.data))
        except ValueError:
            pass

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

    def _on_estop(self, msg):
        if msg.data != self.estop:
            self.estop = msg.data
            self.stop()
            self.say("ACIL DURDURMA" if self.estop else "Acil durdurma kaldirildi")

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
                self.battery = max(0.0, self.battery - d * self.bat_m * (1.4 if self.loaded else 1.0))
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
            "loaded": self.loaded, "pallet": self.pallet, "estop": self.estop, "gnss": self.gnss,
            "autopilot": self.autopilot, "task_id": self.task["id"] if self.task else None,
            # Son sonuc 30 s tekrarlanir: filo o sirada yeniden basladiysa kaybolmasin
            "last_result": self.last_result[1] if self.last_result and now - self.last_result[0] < 30.0
            else None})))

    def say(self, text):
        self.step = text
        super().say(text)

    # ------------------------------------------------------------------ kancalar
    def guard(self):
        if not self.estop:
            return self.wait_autonomy(only_manual=True)
        t0 = self.sim_now()
        self.stop()
        while self.estop and rclpy.ok():
            self.stop()
            rclpy.spin_once(self, timeout_sec=0.1)
        self.say("Acil durdurma kaldirildi, kalinan yerden devam ediliyor")
        return self.sim_now() - t0

    def gnss_lost(self):
        return self.rtk_required and self.gnss is not None and self.gnss.get("mode") == "NONE"

    def nav_paused(self):
        return self.estop or self.hold or self.gnss_lost() or bool(self.autonomy_blocked)

    def wait_resume(self):
        """Acil durdurma, trafik beklemesi ya da otonom kilidi (konum kaybi, manuel mod) bitene kadar dur."""
        prev = self.step
        while (self.estop or self.hold or self.gnss_lost() or self.autonomy_blocked) and rclpy.ok():
            if self.gnss_lost() and not self.estop:
                self.step = "RTK sinyali yok, konum guvenilir degil: bekleniyor"
            elif self.hold and not self.estop:
                self.step = "Trafik: diger robota yol veriliyor"
            elif self.autonomy_blocked and not self.estop:
                self.step = f"Otonom surus bekliyor: {self.autonomy_blocked}"
            self.stop()
            rclpy.spin_once(self, timeout_sec=0.1)
        self.step = prev

    def on_nav_tick(self):
        # Park alanina donerken yeni gorev geldiyse donusu yarida kes
        if self.returning and self.pending:
            self.cancelTask()
            raise MissionError("yeni gorev geldi")
        if self.cancel_id and self.task and self.cancel_id == self.task.get("id"):
            self.cancelTask()
            self.check_cancel()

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
            raise MissionError(f"pil kritik (%{self.battery:.0f}), gorev birakildi, sarja gidiliyor")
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
                    "cancelled": cancelled}

    def dock_charger(self):
        """Sarj noktasina ince konumlan; temas toleransi saglanirsa docked."""
        self.docked = False
        if not self.fine:
            return
        self.dock_tried = True
        for attempt in range(2):
            err = self.fine_position(tuple(self.home), "sarj noktasi")
            if err is not None and err[0] <= self.contact_tol:
                self.docked = True
                self.say(f"Sarj temasi var ({err[0] * 100:.1f} cm)")
                return
            self.warn(f"Sarj temasi yok (deneme {attempt + 1}/2)")
        self.say("Sarj noktasina hizalanamadi: operator kontrolu gerekli")

    def do_goto(self, t):
        try:
            self.set_loaded(self.loaded)
            self.check_cancel()
            self.navigate(*t["pose"], t.get("target", "hedef"))
            if self.fine and math.hypot(t["pose"][0] - self.home[0], t["pose"][1] - self.home[1]) < 0.1:
                self.dock_charger()      # filo sarja yolladi
            return {"ok": True, "message": "ulasildi"}
        except MissionError as e:
            cancelled = bool(self.cancel_id and self.cancel_id == t.get("id"))
            return {"ok": False, "message": str(e), "cancelled": cancelled}

    def run(self):
        x, y, yaw = self.home
        loc = self.get_parameter("localizer").value
        if loc == "amcl":
            self.setInitialPose(self.make_pose(x, y, yaw))
        self.waitUntilNav2Active(localizer=loc)
        self.set_loaded(False)
        self.say("Hazir, filodan gorev bekleniyor")
        while rclpy.ok():
            self.guard()
            if self.charge_lock and self.battery >= self.bat_cfg.resume:
                self.charge_lock = False
                self.say(f"Pil %{self.battery:.0f}: tekrar gorev alinabilir")
            if not self.pending:
                home_dist = math.hypot(self.map_pose()[0] - x, self.map_pose()[1] - y) \
                    if self.map_offset is not None else math.inf
                at_home = home_dist < 0.5
                # ince konumlama aciksa sarj sadece temas toleransi icindeyken
                contact = self.docked if self.fine else at_home
                self.state = "charging" if contact and self.battery < 99.5 else "idle"
                if self.state == "charging":
                    self.step = f"Sarj oluyor (%{self.battery:.0f})"
                elif self.charge_lock:
                    self.step = f"Pil kritik (%{self.battery:.0f}): sarj bekleniyor"
                # Is bitti, yeni gorev yok: istasyon sirasini bosaltmak ve sarj olmak
                # icin park alanina don (bolge kilidi robot uzaklasinca birakilir).
                if self.under_pallet:
                    self.leave_pallet_backwards()
                # Palet uzerindeyken (kurtarma bekleniyor) kendiliginden park alanina donulmez
                if (not at_home and not self.loaded and self.idle_since is not None
                        and self.sim_now() - self.idle_since > 3.0):
                    self.returning, self.idle_since = True, None
                    self.step = "Park alanina donuyor"
                    try:
                        self.navigate(x, y, yaw, "park alani")
                        self.dock_charger()
                    except MissionError:
                        pass
                    self.returning = False
                elif at_home and self.fine and not self.docked and not self.dock_tried \
                        and not self.loaded and self.idle_since is None and self.battery < 99.5:
                    # park alanina elle / baska yoldan gelindi: sarj temasi icin hizalan
                    try:
                        self.dock_charger()
                    except MissionError:
                        pass
                self.spin_for(0.2)
                continue
            t = self.pending.pop(0)
            if battery_decision(self.battery, False, False, self.charge_lock, self.bat_cfg) == "refuse":
                self.charge_lock = True
                self.publish_result({"id": t["id"], "ok": False, "picked": False,
                                     "message": f"pil kritik (%{self.battery:.0f}), gorev alinmadi"})
                self.say(f"Gorev {t['id']} reddedildi: pil kritik (%{self.battery:.0f})")
                if self.idle_since is None:
                    self.idle_since = self.sim_now()
                continue
            self.task, self.state, self.docked, self.dock_tried = t, "busy", False, False
            self.say(f"Gorev {t['id']} basladi")
            res = self.do_transport(t) if t.get("kind") == "transport" else self.do_goto(t)
            res["id"] = t["id"]
            self.publish_result(res)
            self.task, self.state, self.cancel_id = None, "idle", None
            self.idle_since = self.sim_now()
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
