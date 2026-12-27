"""Movera gorev yoneticisi: al -> tasi -> birak -> eve don.

Her gorev "alma_istasyonu:birakma_istasyonu" seklindedir (config/mission.yaml).
Bir gorevin adimlari:

  1. NAV_PREDOCK  Nav2 ile paletin onundeki hazirlik noktasina git
  2. DETECT       On LiDAR ile paleti olc (birkac scan ortalamasi)
  3. DOCK         Cizgi takip kontrolcusuyle raylarin arasindan paletin altina gir
                  (hizalama kapisi gecilemezse geri cekil, tekrar olc, tekrar dene)
  4. LIFT         Lift'i kaldir, paleti kilitle (Gazebo'da pallet_attacher)
  5. LOADED       Yuklu footprint + hiz limiti
  6. NAV_DROP     Nav2 ile birakma noktasina git
  7. LOWER        Paleti indir, kilidi birak
  8. UNDOCK       Paletin altindan ileri dogru cik, bos moda don

Yuk tipi (load_type):
  pallet  (varsayilan) eski robot: paletin raylari arasina girer. Palet on LiDAR ile raylardan
          bulunur, cizgi takip ile girilir, hizalama kapisinda takilirsa geri cekilip tekrar denenir.
  stand   MOVERA Cart (mecanum): dort ayakli yuk sehpasinin altina girer. Sehpa birlesik
          taramada dort ayagindan bulunur (stand_detection), giris boyunca olcum surer; mecanum
          oldugu icin yanal ve yon hatasi yerinde duzeltilir (kapida durup yana kayar). Sehpanin
          alti doluysa girilmez. Yukluyken load_state=True yayinlanir: scan_merger tasinan
          sehpanin ayaklarini /scan'den cikarir. Birakinca sehpanin altindan geri cikilir.

Durum bilgisi: /mission/status (std_msgs/String)
Ek gorev:      ros2 topic pub --once /mission/request std_msgs/msg/String "{data: 'pick_1:drop_2'}"
"""

import json
import math
import time

import yaml

import rclpy
from geometry_msgs.msg import Point32, Polygon, PoseStamped, PoseWithCovarianceStamped, Twist
from nav2_msgs.msg import SpeedLimit
from nav2_simple_commander.robot_navigator import BasicNavigator, TaskResult
from nav_msgs.msg import Odometry
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
from sensor_msgs.msg import JointState, LaserScan
from std_msgs.msg import Bool, Float64MultiArray, String
from rclpy.time import Time
from std_srvs.srv import SetBool
from tf2_ros import Buffer, TransformException, TransformListener

from movera_tasks.approach import approach_step, target_in_robot
from movera_tasks.geometry import (
    clamp, normalize_angle, quaternion_from_yaw, to_local, transform_point,
    yaw_from_quaternion)
from movera_tasks.motion_gate import HARD_LOCKS
from movera_tasks.pallet_detection import PalletGeometry, average_detections, detect_pallet
from movera_tasks.stand_detection import DetectorParams, StandGeometry, detect_stand, scan_to_points


class MissionError(Exception):
    """code: filoya giden makine okunur hata kodu (fleet_core.FAILURE_CODES); None = filo kendisi secer."""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class MissionManager(BasicNavigator):

    def __init__(self):
        super().__init__(node_name="mission_manager")

        p = self.declare_parameter
        p("home", [0.0, 0.0, 0.0])
        p("station_names", ["pick_1", "pick_2", "drop_1", "drop_2"])
        p("tasks", ["pick_1:drop_1", "pick_2:drop_2"])
        p("return_home", True)
        p("predock_distance", 1.8)
        p("lidar_x", 0.47)
        # Docking taramasi: tek robot / fabrika = on LiDAR (scan_raw, LiDAR 0.47 m onde);
        # liman = 4 LiDAR birlesik scan_dock (robot merkezinde, ofset 0)
        p("dock_scan_topic", "scan_raw")
        p("dock_scan_offset_x", -1.0)   # < 0 ise lidar_x kullanilir
        p("lift_up", 0.17)
        p("lift_release", 0.045)
        p("loaded_speed_percent", 60.0)
        p("footprint_empty", [0.52, 0.25, -0.42, -0.25])
        p("footprint_loaded", [0.62, 0.42, -0.62, -0.42])
        p("dock_speed", 0.12)
        p("dock_gate_lateral", 0.035)
        p("dock_gate_heading", 0.05)
        p("dock_retries", 2)
        p("undock_distance", 1.15)
        # Yuk geometrisi (robot profilinden gelir, bkz. robot_profile.agent_params)
        p("runner_spacing", 0.68)
        p("runner_end_to_center", 0.55)
        p("runner_width", 0.08)
        p("spacing_tolerance", 0.08)
        p("dock_max_range", 3.0)
        # Konum kaynagi: amcl (fabrika, hibrit) ya da map_server (RTK + EKF, AMCL yok).
        # amcl disinda baslangic pozu yayinlanmaz ve AMCL beklenmez.
        p("localizer", "amcl")
        # Yuk tipi ve ona ozgu ayarlar (bkz. modul aciklamasi). Varsayilanlar eski robotun davranisi.
        p("load_type", "pallet")              # pallet | stand
        p("result_file", "")                  # bos degilse her gorevden sonra ozet yaml yazilir
        p("lift_joint", "lift_platform_joint")
        p("escape_distance", -1.0)            # hata sonrasi yukun altindan geri cikis; < 0: paletten hesapla
        p("dock_speed_inside", 0.06)          # yukun altindayken giris hizi (m/s)
        p("stand_leg_dx", 2.70)               # sehpa ayak merkezleri arasi (m)
        p("stand_leg_dy", 1.90)
        p("stand_leg_size", 0.10)
        # Ince konumlama (mecanum araba): Nav2 vardiktan sonra birakma / sarj noktasinda kalan
        # hatayi harita pozuna gore govde hizlariyla kapat. Eski robotta (diferansiyel) kapali.
        p("fine_position", False)
        p("fine_max_start", 0.6)             # m: daha buyuk hata ince konumlamaya birakilmaz
        p("base_frame", "base_footprint")

        g = lambda n: self.get_parameter(n).value  # noqa: E731
        self.home = list(g("home"))
        self.stations = {}
        for name in g("station_names"):
            self.declare_parameter(f"stations.{name}", [0.0, 0.0, 0.0])
            self.stations[name] = list(self.get_parameter(f"stations.{name}").value)
        self.queue = [t for t in g("tasks") if t]
        self.cfg = {n: g(n) for n in (
            "return_home", "predock_distance", "lidar_x", "lift_up", "lift_release",
            "loaded_speed_percent", "footprint_empty", "footprint_loaded", "dock_speed",
            "dock_gate_lateral", "dock_gate_heading", "dock_retries", "undock_distance",
            "runner_end_to_center", "load_type", "escape_distance", "dock_speed_inside", "dock_max_range",
            "fine_max_start")}
        if self.cfg["load_type"] not in ("pallet", "stand"):
            raise ValueError(f"load_type: pallet | stand, gelen: {self.cfg['load_type']}")
        self.lift_joint = g("lift_joint")
        self.stand_geometry = StandGeometry(leg_dx=g("stand_leg_dx"), leg_dy=g("stand_leg_dy"),
                                            leg_size=g("stand_leg_size"))
        self.stand_params = DetectorParams(max_range=max(8.0, g("dock_max_range")))
        self.odom_hist = []      # (zaman, x, y, yaw): taramanin anindaki pozu bulmak icin
        self.pallet_geometry = PalletGeometry(
            runner_spacing=g("runner_spacing"), spacing_tolerance=g("spacing_tolerance"),
            runner_end_to_center=g("runner_end_to_center"), runner_width=g("runner_width"),
            max_range=g("dock_max_range"))
        off = g("dock_scan_offset_x")
        self.cfg["dock_offset"] = self.cfg["lidar_x"] if off < 0 else off

        self.odom = None
        self.scan = None
        self.amcl_yaw = None
        self.lift_pos = 0.0

        self.create_subscription(Odometry, "odom", self._on_odom, 20)
        self.create_subscription(LaserScan, g("dock_scan_topic"), self._on_scan, qos_profile_sensor_data)
        self.create_subscription(JointState, "joint_states", self._on_joints, 20)
        self.create_subscription(PoseWithCovarianceStamped, "amcl_pose", self._on_amcl, 10)
        self.create_subscription(String, "mission/request", self._on_request, 10)
        # command_mux (varsa): otonom surus neden kilitli (acil durdurma, manuel mod, konum kaybi)
        self.autonomy_blocked = None
        self.create_subscription(String, "cmd_mux/status", self._on_mux, 10)

        self.cmd_pub = self.create_publisher(Twist, "cmd_vel", 10)
        self.lift_pub = self.create_publisher(Float64MultiArray, "lift_controller/commands", 10)
        self.status_pub = self.create_publisher(String, "mission/status", 10)
        reliable = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)
        self.fp_pubs = [self.create_publisher(Polygon, "local_costmap/footprint", reliable),
                        self.create_publisher(Polygon, "global_costmap/footprint", reliable)]
        self.speed_pub = self.create_publisher(SpeedLimit, "speed_limit", reliable)
        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.load_pub = self.create_publisher(Bool, "load_state", latched)
        self.attach_cli = self.create_client(SetBool, "pallet_attacher/attach")
        self.fine = bool(g("fine_position"))
        self.base_frame = g("base_frame")
        if self.fine:
            self.tf_buffer = Buffer()
            self.tf_listener = TransformListener(self.tf_buffer, self)

    # ------------------------------------------------------------------ abonelikler
    def _on_odom(self, msg):
        p = msg.pose.pose
        self.odom = (p.position.x, p.position.y, yaw_from_quaternion(p.orientation))
        self.odom_hist.append((msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9, *self.odom))
        if len(self.odom_hist) > 200:
            del self.odom_hist[:50]

    def _on_scan(self, msg):
        self.scan = msg

    def _on_amcl(self, msg):
        self.amcl_yaw = yaw_from_quaternion(msg.pose.pose.orientation)

    def _on_joints(self, msg):
        if self.lift_joint in msg.name:
            self.lift_pos = msg.position[msg.name.index(self.lift_joint)]

    def _on_mux(self, msg):
        try:
            self.autonomy_blocked = json.loads(msg.data).get("autonomy_blocked")
        except (ValueError, AttributeError):
            pass

    def manual_or_estop(self):
        return self.autonomy_blocked in HARD_LOCKS

    def wait_autonomy(self, only_manual=False):
        """command_mux kilidi kalkana kadar dur. only_manual: sadece manuel mod / acil durdurma /
        yeniden baslatma izni
        (goreli manevralar konum kaybindan etkilenmez). Beklenen sim suresini dondurur."""
        t0 = self.sim_now()
        prev, said = getattr(self, "step", None), None
        while rclpy.ok() and (self.manual_or_estop() if only_manual else self.autonomy_blocked):
            if said != self.autonomy_blocked:
                said = self.autonomy_blocked
                self.say(f"Otonom surus bekliyor: {said}")
            self.stop()
            rclpy.spin_once(self, timeout_sec=0.1)
        if said is not None:
            self.say("Otonom surus devam ediyor")
            if prev is not None:
                self.step = prev
        return self.sim_now() - t0

    def _on_request(self, msg):
        task = msg.data.strip()
        if ":" in task:
            self.queue.append(task)
            self.say(f"Yeni gorev kuyruga eklendi: {task}")

    # ------------------------------------------------------------------ kancalar
    # Filo ajani (robot_agent.py) bunlari ezer; tek robot modunda bos.
    def guard(self):
        """Uzun dongulerde cagrilir: acil durdurma vb. icin bekletme noktasi.
        Beklenen sureyi (sim saniye) dondurur; zaman asimlari bu kadar uzatilir."""
        return self.wait_autonomy(only_manual=True)

    def nav_paused(self):
        """True donerse Nav2 hedefi iptal edilir ve tekrar izin gelene kadar beklenir."""
        return bool(self.autonomy_blocked)

    def on_nav_tick(self):
        """Nav2 hedefi izlenirken periyodik cagrilir."""

    def wait_resume(self):
        """nav_paused() True olduktan sonra devam izni gelene kadar bekler."""
        self.wait_autonomy()

    # ------------------------------------------------------------------ yardimcilar
    def say(self, text):
        self.info(text)
        self.status_pub.publish(String(data=text))

    def sim_now(self):
        """ROS saati (use_sim_time ile simulasyon saati). Zaman asimlari bununla olculur;
        simulasyon yavas calistiginda duvar saati yaniltir."""
        return self.get_clock().now().nanoseconds * 1e-9

    def spin_for(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            rclpy.spin_once(self, timeout_sec=0.02)

    def stop(self):
        self.cmd_pub.publish(Twist())

    def make_pose(self, x, y, yaw):
        ps = PoseStamped()
        ps.header.frame_id = "map"
        ps.header.stamp = self.get_clock().now().to_msg()
        ps.pose.position.x, ps.pose.position.y = float(x), float(y)
        _, _, ps.pose.orientation.z, ps.pose.orientation.w = quaternion_from_yaw(yaw)
        return ps

    def navigate(self, x, y, yaw, label):
        self.say(f"Nav2 -> {label} ({x:.2f}, {y:.2f})")
        attempt = 0
        while attempt < 3:
            self.goToPose(self.make_pose(x, y, yaw))
            paused = False
            while not self.isTaskComplete():
                rclpy.spin_once(self, timeout_sec=0.05)
                self.on_nav_tick()
                if self.nav_paused():
                    self.cancelTask()
                    self.stop()
                    self.wait_resume()
                    paused = True
                    break
            if paused:
                continue
            if self.getResult() == TaskResult.SUCCEEDED:
                return
            attempt += 1
            self.warn(f"Nav2 hedefe ulasamadi ({label}), tekrar {attempt}/3")
            self.clearAllCostmaps()
            self.spin_for(1.0)
        raise MissionError(f"{label} noktasina gidilemedi")

    def map_base_pose(self):
        """TF'ten map -> base pozu (x, y, yaw) ya da None."""
        try:
            tr = self.tf_buffer.lookup_transform("map", self.base_frame, Time())
        except TransformException:
            return None
        t = tr.transform
        return t.translation.x, t.translation.y, yaw_from_quaternion(t.rotation)

    def fine_position(self, pose, label, timeout=40.0):
        """Nav2'den sonra hedefe ince yaklasma (bkz. approach.approach_step). fine_position
        kapaliysa hicbir sey yapmaz. Donus: son tahmini hata (m, derece) ya da None."""
        if not self.fine:
            return None
        end = self.sim_now() + timeout
        cur = None
        while self.sim_now() < end and rclpy.ok():
            rclpy.spin_once(self, timeout_sec=0.02)
            end += self.guard() or 0.0
            cur = self.map_base_pose()
            if cur is None:
                continue
            ex, ey, eyaw = target_in_robot(cur, pose)
            if math.hypot(ex, ey) > self.cfg["fine_max_start"]:
                self.warn(f"{label}: ince konumlama icin hata cok buyuk ({math.hypot(ex, ey):.2f} m), atlandi")
                break
            vx, vy, wz, done = approach_step(ex, ey, eyaw)
            if done:
                break
            cmd = Twist()
            cmd.linear.x, cmd.linear.y, cmd.angular.z = vx, vy, wz
            self.cmd_pub.publish(cmd)
        self.stop()
        self.spin_for(0.5)
        cur = self.map_base_pose() or cur
        if cur is None:
            return None
        ex, ey, eyaw = target_in_robot(cur, pose)
        err = (math.hypot(ex, ey), math.degrees(abs(eyaw)))
        self.say(f"{label}: ince konumlama {err[0] * 100:.1f} cm / {err[1]:.1f} derece (tahmini)")
        return err

    def set_footprint(self, rect):
        fx, fy, rx, ry = rect
        poly = Polygon(points=[Point32(x=float(fx), y=float(fy)), Point32(x=float(fx), y=float(ry)),
                               Point32(x=float(rx), y=float(ry)), Point32(x=float(rx), y=float(fy))])
        for pub in self.fp_pubs:
            pub.publish(poly)

    def set_speed(self, percent):
        self.base_speed = percent
        self.publish_speed(percent)

    def publish_speed(self, percent):
        msg = SpeedLimit()
        msg.percentage = True
        msg.speed_limit = float(percent) if percent < 100 else 0.0  # 0 = limitsiz
        self.speed_pub.publish(msg)

    def set_loaded(self, loaded):
        self.set_footprint(self.cfg["footprint_loaded" if loaded else "footprint_empty"])
        self.set_speed(self.cfg["loaded_speed_percent"] if loaded else 100.0)
        self.load_pub.publish(Bool(data=bool(loaded)))
        self.spin_for(0.5)

    def move_lift(self, height, timeout=8.0):
        msg = Float64MultiArray(data=[float(height)])
        end = self.sim_now() + timeout
        settled = None
        while self.sim_now() < end:
            end += self.guard() or 0.0      # acil durdurmada gecen sure sayilmaz
            self.lift_pub.publish(msg)
            self.spin_for(0.1)
            # Hedefi gecmek yetmez: 0.5 s boyunca 1 cm icinde kalmali (asim/salinim olmasin)
            if abs(self.lift_pos - height) < 0.01:
                settled = settled or self.sim_now()
                if self.sim_now() - settled >= 0.5:
                    return
            else:
                settled = None
        raise MissionError(f"Lift {height:.3f} m yuksekligine ulasamadi (su an {self.lift_pos:.3f})")

    def attach(self, on):
        if not self.attach_cli.wait_for_service(timeout_sec=2.0):
            self.warn("pallet_attacher servisi yok (gercek robotta normal)")
            return
        fut = self.attach_cli.call_async(SetBool.Request(data=on))
        rclpy.spin_until_future_complete(self, fut, timeout_sec=5.0)
        res = fut.result()
        if res is None or not res.success:
            raise MissionError("Palet kilitlenemedi: " + (res.message if res else "cevap yok"))
        self.info(res.message)
        return res.message.split(":", 1)[-1].strip() if ":" in res.message else None

    def map_yaw_to_odom(self, yaw_map):
        """Haritadaki bir yonu odom cercevesine cevirir (AMCL ile odom arasindaki fark)."""
        if self.amcl_yaw is None or self.odom is None:
            return yaw_map
        return normalize_angle(yaw_map - (self.amcl_yaw - self.odom[2]))

    # ------------------------------------------------------------------ docking
    def detect(self, expected_yaw_odom):
        s = self.scan
        return detect_pallet(list(s.ranges), s.angle_min, s.angle_increment, s.range_min,
                             geometry=self.pallet_geometry, expected_yaw=normalize_angle(expected_yaw_odom - self.odom[2]))

    def measure_pallet(self, expected_yaw_odom, samples=8):
        """Paleti birkac scan ile olcer; odom cercevesinde (x, y, yaw) dondurur."""
        dets, last = [], None
        end = self.sim_now() + 4.0
        while len(dets) < samples and self.sim_now() < end:
            rclpy.spin_once(self, timeout_sec=0.05)
            if self.scan is None or self.scan is last or self.odom is None:
                continue
            last = self.scan
            d = self.detect(expected_yaw_odom)
            if d is not None:
                dets.append(d)
        if len(dets) < samples // 2:
            return None
        d = average_detections(dets)
        # LiDAR cercevesi -> base_footprint -> odom
        ox, oy = transform_point(self.odom, d.x + self.cfg["dock_offset"], d.y)
        return ox, oy, normalize_angle(self.odom[2] + d.yaw)

    def leave_pallet_backwards(self):
        """Palet altinda bir hata olursa: lift'i indir ve DUZ geri cik.
        Palet altindayken yerinde donmek robotu raylara carpip sikistirir."""
        if not getattr(self, "under_pallet", False):
            return
        try:
            self.move_lift(0.0)
        except MissionError:
            pass
        self.say("Hata sonrasi yukun altindan duz geri cikiliyor")
        esc = self.cfg["escape_distance"]
        if esc < 0:
            esc = self.cfg["lidar_x"] + 2.0 * self.cfg["runner_end_to_center"]
        self.drive_straight(-esc, 0.10)
        self.under_pallet = False

    def drive_straight(self, distance, speed=0.12):
        """Odometriye gore duz git (negatif = geri), baslangic yonunu koruyarak."""
        start = self.odom
        sign = 1.0 if distance >= 0 else -1.0
        while True:
            rclpy.spin_once(self, timeout_sec=0.02)
            self.guard()
            gone, _ = to_local(start, self.odom[0], self.odom[1])
            remaining = abs(distance) - abs(gone)
            if remaining <= 0.005:
                break
            cmd = Twist()
            cmd.linear.x = sign * clamp(0.8 * remaining + 0.03, 0.03, speed)
            cmd.angular.z = clamp(-2.0 * normalize_angle(self.odom[2] - start[2]), -0.3, 0.3)
            self.cmd_pub.publish(cmd)
        self.stop()
        self.spin_for(0.3)

    def dock_at(self, pose_map):
        """Istasyondaki yukun altina gir (robot hazirlik pozunda, yuke bakiyor)."""
        if self.cfg["load_type"] == "stand":
            return self.dock_stand()
        return self.dock(self.map_yaw_to_odom(pose_map[2]))

    def dock(self, expected_yaw_odom):
        """Paletin altina gir. Basari durumunda robot palet merkezinde durur."""
        for attempt in range(self.cfg["dock_retries"] + 1):
            target = self.measure_pallet(expected_yaw_odom)
            if target is None:
                raise MissionError("LiDAR ile palet bulunamadi")
            rel = to_local(target, self.odom[0], self.odom[1])
            self.say(f"Palet olculdu (deneme {attempt + 1}): robot palete gore "
                     f"{-rel[0]:.2f} m geride, {rel[1] * 100:+.1f} cm yanda")
            if self._dock_follow(target):
                return
            self.say("Hizalama kapisi gecilemedi, geri cekilip tekrar olculuyor")
            self.drive_straight(-0.6, 0.12)
        raise MissionError("Palete hizalanilamadi")

    def _dock_follow(self, target):
        """Palet ekseni boyunca cizgi takip. False = hizalama kapisinda takildi."""
        tx, ty, tyaw = target
        lidar_x = self.cfg["lidar_x"]
        half = self.cfg["runner_end_to_center"]
        refine_until = -(lidar_x + half + 0.30)   # LiDAR ray uclarina 30 cm kalana kadar olcum
        gate = -(lidar_x + half + 0.05)           # LiDAR ray uclarina 5 cm kala kapi
        last_refine = 0.0
        while True:
            rclpy.spin_once(self, timeout_sec=0.02)
            self.guard()
            rx, ry, ryaw = self.odom
            # Robotun palet cercevesindeki konumu (palet merkezi 0, giris -x tarafindan)
            px, py = to_local((tx, ty, tyaw), rx, ry)
            heading_err = normalize_angle(ryaw - tyaw)

            # Uzaktayken hedefi yeni olcumlerle hafifce guncelle
            if px < refine_until and self.sim_now() - last_refine > 0.4:
                last_refine = self.sim_now()
                d = self.detect(tyaw)
                if d is not None:
                    nx, ny = transform_point(self.odom, d.x + self.cfg["dock_offset"], d.y)
                    nyaw = normalize_angle(ryaw + d.yaw)
                    if math.hypot(nx - tx, ny - ty) < 0.15:
                        k = 0.3
                        tx, ty = tx + k * (nx - tx), ty + k * (ny - ty)
                        tyaw = normalize_angle(tyaw + k * normalize_angle(nyaw - tyaw))

            # Hizalama kapisi: raylarin arasina girmeden once yeterince duzgun muyuz?
            if gate - 0.03 < px < gate:
                if (abs(py) > self.cfg["dock_gate_lateral"]
                        or abs(heading_err) > self.cfg["dock_gate_heading"]):
                    self.stop()
                    self.warn(f"Kapi: yanal {py * 100:+.1f} cm, aci {math.degrees(heading_err):+.1f} derece")
                    return False

            if px >= -0.005:
                self.stop()
                self.under_pallet = True
                self.spin_for(0.5)
                px, py = to_local((tx, ty, tyaw), self.odom[0], self.odom[1])
                self.say(f"Palet altinda: merkez hatasi {px * 100:+.1f} cm ileri, {py * 100:+.1f} cm yan")
                return True

            inside = px > gate
            cmd = Twist()
            cmd.linear.x = clamp(0.6 * (-px) + 0.02, 0.02, 0.06 if inside else self.cfg["dock_speed"])
            # Stanley benzeri kontrol: yanal hatayi kapatan hedef yon
            desired = clamp(-math.atan((2.0 if inside else 4.0) * py), -0.5, 0.5)
            cmd.angular.z = clamp(2.0 * normalize_angle(desired - heading_err), -0.4, 0.4)
            self.cmd_pub.publish(cmd)

    # ------------------------------------------------------------------ sehpa (MOVERA Cart)
    def odom_at(self, stamp):
        """Tarama anindaki odom pozu (gecmisten en yakin)."""
        t = stamp.sec + stamp.nanosec * 1e-9
        if not self.odom_hist:
            return self.odom
        return min(self.odom_hist, key=lambda h: abs(h[0] - t))[1:]

    def detect_stand_odom(self, scan, prior_odom):
        """Bir taramada sehpayi bulur: (odom'da (x, y, yaw), StandDetection) ya da None."""
        base = self.odom_at(scan.header.stamp)
        prior = (*to_local(base, prior_odom[0], prior_odom[1]), normalize_angle(prior_odom[2] - base[2]))
        pts = scan_to_points(scan.ranges, scan.angle_min, scan.angle_increment, scan.range_min, scan.range_max)
        d = detect_stand(pts, self.stand_geometry, self.stand_params, prior=prior)
        if d is None:
            return None
        x, y = transform_point(base, d.x, d.y)
        return (x, y, normalize_angle(base[2] + d.yaw)), d

    def measure_stand(self, prior_odom, samples=8):
        """Sehpayi birkac taramayla olcer: ((x, y, yaw) odom, en cok engel noktasi, ayak sayisi)."""
        found, last, blocked = [], None, 0
        end = self.sim_now() + 4.0
        while len(found) < samples and self.sim_now() < end:
            rclpy.spin_once(self, timeout_sec=0.05)
            if self.scan is None or self.scan is last or self.odom is None:
                continue
            last = self.scan
            r = self.detect_stand_odom(self.scan, prior_odom)
            if r is not None:
                found.append(r)
                blocked = max(blocked, r[1].obstruction)
        if len(found) < samples // 2:
            return None
        xs = [p[0] for p, _ in found]
        ys = [p[1] for p, _ in found]
        ref = found[0][0][2]
        yaws = [ref + normalize_angle(p[2] - ref) for p, _ in found]
        pose = (sum(xs) / len(xs), sum(ys) / len(ys), normalize_angle(sum(yaws) / len(yaws)))
        return pose, blocked, min(d.legs for _, d in found)

    def dock_stand(self):
        """Sehpanin altina gir (mecanum). Basari: araba sehpa merkezinde, sehpa ekseninde."""
        d = self.cfg["predock_distance"]
        prior = (*transform_point(self.odom, d, 0.0), self.odom[2])   # hazirlik pozunda, sehpa onde
        for attempt in range(self.cfg["dock_retries"] + 1):
            m = self.measure_stand(prior)
            if m is None:
                raise MissionError("LiDAR ile sehpa bulunamadi")
            target, blocked, legs = m
            if blocked > 0:
                raise MissionError(f"Sehpanin alti dolu ({blocked} nokta), girilmedi")
            rel = to_local(target, self.odom[0], self.odom[1])
            self.say(f"Sehpa olculdu (deneme {attempt + 1}, {legs} ayak): araba sehpaya gore "
                     f"{-rel[0]:.2f} m geride, {rel[1] * 100:+.1f} cm yanda, "
                     f"{math.degrees(normalize_angle(self.odom[2] - target[2])):+.1f} derece")
            ok, target = self._dock_holonomic(target)
            if ok:
                return
            self.say("Sehpaya hizalanamadi, geri cekilip tekrar olculuyor")
            if getattr(self, "under_pallet", False):
                self.leave_pallet_backwards()
            else:
                self.drive_straight(-0.5, 0.12)
            prior = target
        raise MissionError("Sehpaya hizalanilamadi")

    def _dock_holonomic(self, target, timeout=90.0):
        """Sehpa ekseni boyunca gir; yanal ve yon hatasini govde hizi (vx, vy, wz) ile kapat.
        Donus: (basari, son hedef)."""
        tx, ty, tyaw = target
        g = self.stand_geometry
        front = self.cfg["footprint_empty"][0]
        gate = -(g.leg_dx / 2 + g.leg_size / 2 + front + 0.05)   # arabanin onu on ayaklara 5 cm kala
        gate_lat, gate_head = self.cfg["dock_gate_lateral"], self.cfg["dock_gate_heading"]
        last_refine, last_scan = 0.0, None
        end = self.sim_now() + timeout
        while self.sim_now() < end:
            rclpy.spin_once(self, timeout_sec=0.02)
            end += self.guard() or 0.0
            rx, ry, ryaw = self.odom
            px, py = to_local((tx, ty, tyaw), rx, ry)
            he = normalize_angle(ryaw - tyaw)

            # Giris boyunca sehpayi olcmeye devam et (ayaklar araba altindayken de gorunur)
            if self.scan is not last_scan and self.sim_now() - last_refine > 0.2:
                last_scan, last_refine = self.scan, self.sim_now()
                r = self.detect_stand_odom(self.scan, (tx, ty, tyaw))
                if r is not None:
                    (nx, ny, nyaw), det = r
                    if det.obstruction > 0 and px < gate:
                        self.stop()
                        raise MissionError(f"Sehpanin alti dolu ({det.obstruction} nokta), girilmedi")
                    if math.hypot(nx - tx, ny - ty) < 0.10 and abs(normalize_angle(nyaw - tyaw)) < 0.05:
                        k = 0.3
                        tx, ty = tx + k * (nx - tx), ty + k * (ny - ty)
                        tyaw = normalize_angle(tyaw + k * normalize_angle(nyaw - tyaw))

            if px >= -0.005:
                self.stop()
                self.spin_for(0.5)
                px, py = to_local((tx, ty, tyaw), self.odom[0], self.odom[1])
                he = normalize_angle(self.odom[2] - tyaw)
                self.say(f"Sehpa altinda: merkez hatasi {px * 100:+.1f} cm ileri, {py * 100:+.1f} cm yan, "
                         f"{math.degrees(he):+.2f} derece")
                return True, (tx, ty, tyaw)

            inside = px > gate
            if inside:
                self.under_pallet = True
            # Kapida (on ayaklara girmeden once) hizali degilsek dur ve yerinde duzelt
            hold = (gate - 0.15 < px <= gate) and (abs(py) > gate_lat or abs(he) > gate_head)
            vxs = 0.0 if hold else clamp(0.6 * (-px) + 0.02, 0.02,
                                         self.cfg["dock_speed_inside"] if inside else self.cfg["dock_speed"])
            vys = clamp(-1.5 * py, -0.10, 0.10)
            wz = clamp(-1.5 * he, -0.20, 0.20)
            c, s = math.cos(he), math.sin(he)
            cmd = Twist()
            cmd.linear.x = c * vxs + s * vys       # sehpa cercevesinden govde cercevesine
            cmd.linear.y = -s * vxs + c * vys
            cmd.angular.z = wz
            self.cmd_pub.publish(cmd)
        self.stop()
        return False, (tx, ty, tyaw)

    # ------------------------------------------------------------------ gorev
    def run_task(self, task):
        pick, drop = task.split(":")
        if pick not in self.stations or drop not in self.stations:
            raise MissionError(f"Bilinmeyen istasyon: {task}")
        sx, sy, syaw = self.stations[pick]
        dx, dy, dyaw = self.stations[drop]
        d = self.cfg["predock_distance"]

        self.say(f"=== GOREV {pick} -> {drop} ===")
        self.set_loaded(False)
        self.navigate(sx - d * math.cos(syaw), sy - d * math.sin(syaw), syaw, f"{pick} hazirlik")
        self.spin_for(1.0)
        self.dock_at((sx, sy, syaw))

        self.say("Lift kalkiyor")
        self.move_lift(self.cfg["lift_up"])
        self.attach(True)
        self.under_pallet = False   # yuk artik robotla birlikte; hata olursa yuk birakilmaz, robot durur
        self.set_loaded(True)
        self.clearAllCostmaps()

        self.navigate(dx, dy, dyaw, f"{drop} birakma")
        self.fine_position((dx, dy, dyaw), f"{drop} birakma")
        self.say("Yuk indiriliyor")
        self.move_lift(self.cfg["lift_release"])
        self.attach(False)
        self.move_lift(0.0)

        self.say("Yukun altindan cikiliyor")
        self.drive_straight(self.cfg["undock_distance"], 0.15)
        self.under_pallet = False
        self.set_loaded(False)
        self.clearAllCostmaps()
        self.say(f"=== GOREV TAMAM {pick} -> {drop} ===")

    def record(self, task, ok, message, duration):
        """Gorev sonucunu result_file'a ekler (bos ise hicbir sey yazmaz)."""
        path = self.get_parameter("result_file").value
        if not path:
            return
        self.results = getattr(self, "results", [])
        self.results.append({"task": task, "ok": bool(ok), "message": message,
                             "sim_time_s": round(float(duration), 1)})
        with open(path, "w") as f:
            yaml.safe_dump({"load_type": self.cfg["load_type"], "tasks": self.results,
                            "done": sum(r["ok"] for r in self.results),
                            "failed": sum(not r["ok"] for r in self.results)}, f, sort_keys=False)

    def run(self):
        loc = self.get_parameter("localizer").value
        if loc == "amcl":
            self.setInitialPose(self.make_pose(*self.home))
        self.waitUntilNav2Active(localizer=loc)
        self.set_loaded(False)
        self.say("Nav2 hazir, gorevler basliyor")
        done, failed, went_home = 0, 0, True
        while rclpy.ok():
            if not self.queue:
                if self.cfg["return_home"] and not went_home:
                    self.set_loaded(False)
                    try:
                        self.navigate(*self.home, "park alani")
                        self.fine_position(tuple(self.home), "park alani")
                    except MissionError as e:
                        self.error(str(e))
                    self.say(f"TUM GOREVLER BITTI: {done} basarili, {failed} basarisiz. "
                             "Yeni gorev bekleniyor.")
                    went_home = True
                self.spin_for(0.5)
                continue
            task = self.queue.pop(0)
            went_home = False
            t0 = self.sim_now()
            try:
                self.run_task(task)
                done += 1
                self.record(task, True, "tamam", self.sim_now() - t0)
            except MissionError as e:
                failed += 1
                self.stop()
                self.error(f"Gorev basarisiz ({task}): {e}")
                self.status_pub.publish(String(data=f"HATA: {e}"))
                if getattr(self, "under_pallet", False):
                    self.leave_pallet_backwards()
                self.record(task, False, str(e), self.sim_now() - t0)


def main():
    rclpy.init()
    node = MissionManager()
    try:
        node.run()
    except KeyboardInterrupt:
        pass
    finally:
        node.stop()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
