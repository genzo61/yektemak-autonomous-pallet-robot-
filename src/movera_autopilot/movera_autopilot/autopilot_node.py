"""Robot basina ArduPilot Rover SITL baglantisi (autopilot:=ardupilot).

  Nav2 / robot_agent --cmd_vel--> [bu dugum] --MAVROS setpoint_raw (GUIDED hiz)--> SITL
  SITL --servo (UDP 9002+10*I)--> [bu dugum: fizik koprusu] --sitl_cmd_vel--> Gazebo surus
  Gazebo odom + IMU --------------> [fizik koprusu] --JSON--> SITL (IMU, GPS, EKF3)
  EKF3 konumu (MAVROS) -----------> [bu dugum] --TF map -> robotX/odom

Gorevleri:
  * JSON fizik koprusu (ayri is parcacigi, kilitli adim: her yeni Gazebo
    durumunda SITL bir adim ilerler; sim zamani damgasi)
  * cmd_vel -> GUIDED hiz + donus hizi setpoint'i, 20 Hz. Komut kesilirse once
    1 s sifir hiz, sonra sessizlik: ArduPilot 3 s sonra kendisi durdurur.
  * EKF3 -> map -> odom TF. EKF orijini datumdan farkli olsa bile hizalanir:
    global (enlem/boylam) -> harita donusumu ile yerel konum arasindaki ofset.
  * Denetci: EKF orijini, geofence cokgeni, GUIDED, arm; acil durdurmada HOLD.
  * GNSS bozulma surucusu: gnss/quality -> SITL GPS parametreleri.
  * Durum: autopilot/status (JSON) panel icin.
"""

import bisect
import json
import math
import socket
import threading

import rclpy
from geographic_msgs.msg import GeoPointStamped
from geometry_msgs.msg import PoseStamped, TransformStamped, Twist
from mavros_msgs.msg import PositionTarget, State, StatusText, Waypoint
from mavros_msgs.srv import CommandBool, MessageInterval, ParamSetV2, SetMode, StreamRate, WaypointPush
from nav_msgs.msg import Odometry
from rcl_interfaces.msg import ParameterType, ParameterValue
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
from sensor_msgs.msg import Imu, NavSatFix
from std_msgs.msg import Bool, Empty, String
from tf2_ros import TransformBroadcaster

from movera_autopilot.gnss_degrader import GnssDegrader
from movera_autopilot.sitl_protocol import SkidConfig, VehicleState, parse_servo_packet, servo_to_twist, state_json
from movera_gnss.utm import LocalFrame


def yaw_of(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


def wrap(a):
    return math.atan2(math.sin(a), math.cos(a))


def compose(a, b):
    """2B poz bilesimi a * b, (x, y, yaw)."""
    c, s = math.cos(a[2]), math.sin(a[2])
    return (a[0] + c * b[0] - s * b[1], a[1] + s * b[0] + c * b[1], wrap(a[2] + b[2]))


def inverse(a):
    c, s = math.cos(a[2]), math.sin(a[2])
    return (-c * a[0] - s * a[1], s * a[0] - c * a[1], wrap(-a[2]))


class AutopilotNode(Node):

    def __init__(self):
        super().__init__("autopilot")
        p = self.declare_parameter
        p("instance", 0)
        p("datum_lat", 40.965)
        p("datum_lon", 27.0)
        p("wheel_speed_max", 2.0)
        p("track", 0.78)
        p("setpoint_rate", 20.0)
        p("cmd_timeout", 0.5)
        p("fence", [-3.5, -19.5, 59.5, 19.0])     # xmin ymin xmax ymax (harita, m)
        p("degrade_gnss", True)
        g = lambda n: self.get_parameter(n).value  # noqa: E731
        self.ns = self.get_namespace().strip("/")
        self.instance = int(g("instance"))
        self.frame = LocalFrame(g("datum_lat"), g("datum_lon"))
        self.datum = (g("datum_lat"), g("datum_lon"))
        self.skid = SkidConfig(wheel_speed_max=g("wheel_speed_max"), track=g("track"))
        self.cmd_timeout = g("cmd_timeout")
        self.fence_rect = list(g("fence"))
        self.degrader = GnssDegrader(self.datum[0], seed=self.instance) if g("degrade_gnss") else None

        self.lock = threading.Lock()
        self.vstate = None              # son Gazebo durumu (VehicleState)
        self.imu = None
        self.sent_t = -1.0
        self.pending_addr = None
        self.sock = None
        self.servo_frames = 0

        self.odom_hist = []             # (t, x, y, yaw) son ~2 s
        self.vel_body = (0.0, 0.0)
        self.cmd = Twist()
        self.cmd_t = -1e9
        self.zero_until = -1e9
        self.mav = State()
        self.ekf_offset = None          # harita - EKF yerel (x, y)
        self.ekf_offset_candidate = None
        self.ekf_offset_candidate_count = 0
        self.ekf_pose = None
        self.map_odom = None
        self.map_odom_t = None
        self.tau_fix, self.tau_degraded, self.snap_dist = 0.5, 30.0, 2.0
        self.global_fix = None
        self.err_hist = []
        self.odom_lag = []
        self.estop = False
        self.restart_required = False   # estop kalkinca GUIDED'a donmek icin ayri izin gerekir
        self.estop_applied = None
        self.guided_once = False
        # EKF failsafe -> ArduPilot HOLD. Failsafe temizlenip EKF bu kadar sure
        # saglikli kalirsa GUIDED'a geri donulur (geofence/e-stop HOLD'u bozulmaz).
        self.ekf_failsafe = False
        self.ekf_cleared_t = None
        self.ekf_resume_after = 3.0
        self.fence_ok = False
        self.fence_busy = False
        self.last_arm_try = -1e9
        self.last_mode_try = -1e9
        self.origin_sent = 0
        self.gnss = None
        self.params_inflight = 0
        self.connected_t = None
        self.last_rate_set = -1e9
        self.rate_configured = False

        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(Twist, "cmd_vel", self.on_cmd, 20)
        # Derinlik 1: yuk altinda geride kalinirsa SITL'e bayat durum (eski konum/gyro)
        # gitmesin. Derinlik 50'de kuyruk dolunca ~1 s gecikmeli lockstep, ArduPilot
        # donus hizi kontrolunde 2 kat asim ve salinim olculdu (3 robot, RTF 0.5).
        fresh = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(Odometry, "odom", self.on_odom, fresh)
        self.create_subscription(Imu, "imu/data", self.on_imu, fresh)
        self.create_subscription(Bool, "agent/estop", self.on_estop, latched)
        self.create_subscription(Empty, "agent/restart", self.on_restart, 10)
        self.create_subscription(String, "gnss/quality", self.on_gnss, 10)
        self.create_subscription(State, "mavros/state", self.on_state, 10)
        # MAVROS statustext BEST_EFFORT yayinlar; RELIABLE abone hic mesaj almaz
        self.create_subscription(StatusText, "mavros/statustext/recv", self.on_statustext,
                                 QoSProfile(depth=20, reliability=ReliabilityPolicy.BEST_EFFORT))
        self.create_subscription(PoseStamped, "mavros/local_position/pose", self.on_ekf_pose,
                                 qos_profile_sensor_data)
        self.create_subscription(NavSatFix, "mavros/global_position/global", self.on_global,
                                 qos_profile_sensor_data)
        self.drive_pub = self.create_publisher(Twist, "sitl_cmd_vel", 10)
        self.sp_pub = self.create_publisher(PositionTarget, "mavros/setpoint_raw/local", 10)
        self.origin_pub = self.create_publisher(GeoPointStamped, "mavros/global_position/set_gp_origin", 10)
        self.status_pub = self.create_publisher(String, "autopilot/status", 10)
        self.tf = TransformBroadcaster(self)
        self.mode_cli = self.create_client(SetMode, "mavros/set_mode")
        self.arm_cli = self.create_client(CommandBool, "mavros/cmd/arming")
        self.param_cli = self.create_client(ParamSetV2, "mavros/param/set")
        self.interval_cli = self.create_client(MessageInterval, "mavros/set_message_interval")
        self.fence_cli = self.create_client(WaypointPush, "mavros/geofence/push")
        self.rate_cli = self.create_client(StreamRate, "mavros/set_stream_rate")

        self.create_timer(1.0 / g("setpoint_rate"), self.on_setpoint_timer)
        self.create_timer(0.5, self.supervise)
        self.create_timer(0.05, self.publish_tf)
        threading.Thread(target=self.physics_loop, daemon=True).start()
        self.get_logger().info(
            f"Autopilot koprusu: SITL -I{self.instance}, fizik UDP {9002 + 10 * self.instance}")

    # ------------------------------------------------------------------ zaman
    def now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    # ------------------------------------------------------------------ fizik koprusu
    def physics_loop(self):
        port = 9002 + 10 * self.instance
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", port))
        self.sock.settimeout(0.5)
        while rclpy.ok():
            try:
                data, addr = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            pkt = parse_servo_packet(data)
            if pkt is None:
                continue
            self.servo_frames += 1
            v, w = servo_to_twist(pkt[2], self.skid)
            t = Twist()
            t.linear.x, t.angular.z = v, w
            self.drive_pub.publish(t)
            with self.lock:
                s = self.vstate
                if s is not None and s.t > self.sent_t:
                    self._send(s, addr)
                else:
                    self.pending_addr = addr      # yeni Gazebo durumu gelince gonderilir

    def _send(self, s, addr):
        """kilit tutulurken cagrilir"""
        try:
            self.sock.sendto(state_json(s), addr)
            self.sent_t = s.t
            self.pending_addr = None
        except OSError:
            pass

    def on_imu(self, msg):
        self.imu = msg

    def on_odom(self, msg):
        t = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        p, tw = msg.pose.pose, msg.twist.twist
        if self.odom_hist and t <= self.odom_hist[-1][0]:
            return
        self.odom_lag.append(self.now() - t)
        del self.odom_lag[:-50]
        yaw = yaw_of(p.orientation)
        accel, gyro = (0.0, 0.0, 9.81), None
        if self.imu is not None:
            a, g = self.imu.linear_acceleration, self.imu.angular_velocity
            accel, gyro = (a.x, a.y, a.z), (g.x, g.y, g.z)
        # Hiz: konumun turevi (gercek hareket). planar_drive'in odom twist'i komut
        # hizidir; robot bir engele dayaninca konum durur ama twist komutu gosterir
        # ve SITL'e celiskili veri gider (EKF dagildi, olculdu).
        vxb, vyb = 0.0, 0.0
        if self.odom_hist:
            t0, x0, y0, _ = self.odom_hist[-1]
            dt = t - t0
            if 1e-4 < dt < 0.2:
                vxw, vyw = (p.position.x - x0) / dt, (p.position.y - y0) / dt
                c, sn = math.cos(yaw), math.sin(yaw)
                a = 0.5                                    # hafif suzgec (50 Hz)
                vxb = a * (c * vxw + sn * vyw) + (1 - a) * self.vel_body[0]
                vyb = a * (-sn * vxw + c * vyw) + (1 - a) * self.vel_body[1]
        self.vel_body = (vxb, vyb)
        s = VehicleState(t=t, x=p.position.x, y=p.position.y, yaw=yaw, vx_body=vxb,
                         vy_body=vyb, wz=tw.angular.z, accel_flu=accel, gyro_flu=gyro)
        with self.lock:
            self.vstate = s
            if self.pending_addr is not None and s.t > self.sent_t:
                self._send(s, self.pending_addr)
        self.odom_hist.append((t, p.position.x, p.position.y, yaw))
        while self.odom_hist and self.odom_hist[0][0] < t - 2.0:
            self.odom_hist.pop(0)

    def odom_at(self, t):
        h = self.odom_hist
        if not h:
            return None
        i = bisect.bisect_left([e[0] for e in h], t)
        if i <= 0:
            return h[0][1:]
        if i >= len(h):
            return h[-1][1:]
        a, b = h[i - 1], h[i]
        k = (t - a[0]) / max(1e-6, b[0] - a[0])
        return (a[1] + k * (b[1] - a[1]), a[2] + k * (b[2] - a[2]), wrap(a[3] + k * wrap(b[3] - a[3])))

    # ------------------------------------------------------------------ hiz komutlari
    def on_cmd(self, msg):
        if not all(map(math.isfinite, (msg.linear.x, msg.linear.y, msg.angular.z))):
            self.get_logger().error("Gecersiz hiz komutu (NaN / sonsuz): durduruluyor", throttle_duration_sec=2.0)
            msg = Twist()
        self.cmd = msg
        self.cmd_t = self.now()

    def on_setpoint_timer(self):
        if not (self.mav.connected and self.mav.armed and self.mav.mode == "GUIDED"):
            return
        now = self.now()
        fresh = now - self.cmd_t <= self.cmd_timeout
        if fresh:
            v, w = self.cmd.linear.x, self.cmd.angular.z
            self.zero_until = now + 1.0
        elif now < self.zero_until:
            v, w = 0.0, 0.0
        else:
            return                        # sessizlik: ArduPilot zaman asimi (3 s) devreye girer
        sp = PositionTarget()
        sp.header.stamp = self.get_clock().now().to_msg()
        sp.coordinate_frame = PositionTarget.FRAME_BODY_NED
        sp.type_mask = (PositionTarget.IGNORE_PX | PositionTarget.IGNORE_PY | PositionTarget.IGNORE_PZ
                        | PositionTarget.IGNORE_AFX | PositionTarget.IGNORE_AFY | PositionTarget.IGNORE_AFZ
                        | PositionTarget.IGNORE_YAW)
        sp.velocity.x, sp.velocity.y, sp.velocity.z = float(v), 0.0, 0.0
        sp.yaw_rate = float(w)           # FLU (saat yonu tersi +); MAVROS NED'e cevirir
        self.sp_pub.publish(sp)

    # ------------------------------------------------------------------ EKF3 -> TF
    def on_global(self, msg):
        if msg.status.status < 0:
            return
        self.global_fix = (self.now(), msg.latitude, msg.longitude)

    def on_ekf_pose(self, msg):
        # Varis zamani (sim saati): MAVROS damgasi FCU zaman esitlemesine bagli,
        # MAVLink gecikmesi ise ihmal edilebilir
        t = self.now()
        lx, ly = msg.pose.position.x, msg.pose.position.y
        yaw = yaw_of(msg.pose.orientation)
        if self.global_fix is not None and self.now() - self.global_fix[0] < 0.5:
            gx, gy = self.frame.to_local(self.global_fix[1], self.global_fix[2])
            off = (gx - lx, gy - ly)
            # Global/local topicleri ayri MAVLink mesajlaridir. Hareket sirasinda
            # varis zamanlari kayarsa off anlik olarak hiz x gecikme kadar farkli
            # gorunur; bunu origin reseti sanmak map TF'ini sicratiyordu. Yeni
            # ofseti yalniz robot dururken 8 kararlı ornekten sonra kabul et.
            delta = (0.0 if self.ekf_offset is None else
                     math.hypot(off[0] - self.ekf_offset[0], off[1] - self.ekf_offset[1]))
            if self.ekf_offset is None:
                self.ekf_offset = off
            elif delta <= 0.5:   # global konum 1e-7 derece (~1 cm): yavas ortala
                k = 0.02
                self.ekf_offset = (self.ekf_offset[0] + k * (off[0] - self.ekf_offset[0]),
                                   self.ekf_offset[1] + k * (off[1] - self.ekf_offset[1]))
                self.ekf_offset_candidate = None
                self.ekf_offset_candidate_count = 0
            elif math.hypot(*self.vel_body) < 0.08:
                if (self.ekf_offset_candidate is not None and
                        math.hypot(off[0] - self.ekf_offset_candidate[0],
                                   off[1] - self.ekf_offset_candidate[1]) < 0.15):
                    self.ekf_offset_candidate_count += 1
                else:
                    self.ekf_offset_candidate = off
                    self.ekf_offset_candidate_count = 1
                if self.ekf_offset_candidate_count >= 8:
                    self.ekf_offset = self.ekf_offset_candidate
                    self.ekf_offset_candidate = None
                    self.ekf_offset_candidate_count = 0
                    self.get_logger().warn("EKF orijini degisti, harita hizalamasi yenilendi")
            else:
                self.ekf_offset_candidate = None
                self.ekf_offset_candidate_count = 0
        if self.ekf_offset is None:
            return
        base_map = (lx + self.ekf_offset[0], ly + self.ekf_offset[1], yaw)
        self.ekf_pose = base_map
        odom_base = self.odom_at(t)
        if odom_base is None:
            return
        target = compose(base_map, inverse(odom_base))
        self.map_odom = self.blend_map_odom(target, t)
        # Gazebo odom cercevesi = dunya (gercek konum): Nav2'nin gordugu konumun hatasi
        eff = compose(self.map_odom, odom_base)
        err = math.hypot(eff[0] - odom_base[0], eff[1] - odom_base[1])
        self.err_hist.append(err)
        del self.err_hist[:-40]

    def blend_map_odom(self, target, t):
        """map->odom duzeltmesini GNSS kalitesine gore suzer.

        RTK FLOAT/SINGLE'da EKF3 konumu alicinin yavas gezinen hatasini (onlarca cm)
        tasir; dogrudan uygulanirsa Nav2 hedefi kovalar, 8 cm'lik hedef toleransi
        hic saglanamaz. FIX'te duzeltme hemen (tau_fix), digerlerinde yavas
        (tau_degraded) uygulanir: kisa manevrada konum odometriyle olu hesap
        ilerler, uzun vadede yine EKF'i izler. Buyuk sicramada (EKF reseti) atlar.
        """
        prev, last_t = self.map_odom, self.map_odom_t
        self.map_odom_t = t
        if prev is None or last_t is None:
            return target
        if math.hypot(target[0] - prev[0], target[1] - prev[1]) > self.snap_dist:
            return target
        mode = (self.gnss or {}).get("mode", "FIX")
        tau = self.tau_fix if mode == "FIX" else self.tau_degraded
        k = min(1.0, max(0.0, t - last_t) / tau)
        return (prev[0] + k * (target[0] - prev[0]), prev[1] + k * (target[1] - prev[1]),
                wrap(prev[2] + k * wrap(target[2] - prev[2])))

    def publish_tf(self):
        """map -> odom, AMCL gibi: son donusum zamanlayicida, 0.1 s ileri tarihli."""
        if self.map_odom is None:
            return
        m_o = self.map_odom
        tf = TransformStamped()
        tf.header.stamp = (self.get_clock().now() + Duration(seconds=0.1)).to_msg()
        tf.header.frame_id = "map"
        tf.child_frame_id = f"{self.ns}/odom"
        tf.transform.translation.x, tf.transform.translation.y = m_o[0], m_o[1]
        tf.transform.rotation.z, tf.transform.rotation.w = math.sin(m_o[2] / 2), math.cos(m_o[2] / 2)
        self.tf.sendTransform(tf)

    # ------------------------------------------------------------------ denetci
    def on_state(self, msg):
        if msg.connected and not self.mav.connected:
            self.get_logger().info("MAVROS FCU'ya baglandi")
        self.mav = msg

    def on_statustext(self, msg):
        text = msg.text.strip()
        if text.startswith("EKF failsafe cleared"):
            # Tekrarlanan "cleared" mesajlari (ya da onceki failsafe'i gormedigimiz
            # durum) sonradan olusan geofence HOLD'unu bozmasin.
            if self.ekf_failsafe:
                self.get_logger().info("EKF failsafe temizlendi")
                self.ekf_failsafe, self.ekf_cleared_t = False, self.now()
        elif text.startswith("EKF failsafe"):
            if not self.ekf_failsafe:
                self.get_logger().warn("EKF failsafe: ArduPilot HOLD'a gecti")
            self.ekf_failsafe, self.ekf_cleared_t = True, None

    def on_estop(self, msg):
        self.estop = bool(msg.data)
        if self.estop:
            self.restart_required = True

    def on_restart(self, _msg):
        if self.estop:
            self.get_logger().error("Yeniden baslatma izni gecersiz: acil durdurma etkin")
            return
        self.restart_required = False

    def on_gnss(self, msg):
        try:
            self.gnss = json.loads(msg.data)
        except ValueError:
            return
        if self.degrader is None or not self.mav.connected:
            return
        for k, v in self.degrader.update(self.gnss, self.now()).items():
            self.set_param(k, v)
            # Moving baseline ikinci anten ayni ortamda: ayni bozulma
            self.set_param(k.replace("SIM_GPS1_", "SIM_GPS2_"), v)

    def set_param(self, name, value):
        if not self.param_cli.service_is_ready() or self.params_inflight > 20:
            return
        req = ParamSetV2.Request()
        req.force_set = True
        req.param_id = name
        pv = ParameterValue()
        if isinstance(value, int):
            pv.type, pv.integer_value = ParameterType.PARAMETER_INTEGER, int(value)
        else:
            pv.type, pv.double_value = ParameterType.PARAMETER_DOUBLE, float(value)
        req.value = pv
        self.params_inflight += 1
        fut = self.param_cli.call_async(req)
        fut.add_done_callback(lambda f: setattr(self, "params_inflight", self.params_inflight - 1))

    def send_origin(self):
        m = GeoPointStamped()
        m.header.stamp = self.get_clock().now().to_msg()
        m.position.latitude, m.position.longitude, m.position.altitude = self.datum[0], self.datum[1], 0.0
        self.origin_pub.publish(m)

    def push_fence(self):
        if self.fence_busy or not self.fence_cli.service_is_ready():
            return
        x0, y0, x1, y1 = self.fence_rect
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        req = WaypointPush.Request()
        for x, y in pts:
            lat, lon = self.frame.to_geo(x, y)
            wp = Waypoint()
            wp.frame = Waypoint.FRAME_GLOBAL
            wp.command = 5001            # MAV_CMD_NAV_FENCE_POLYGON_VERTEX_INCLUSION
            wp.autocontinue = True
            wp.param1 = float(len(pts))
            wp.x_lat, wp.y_long, wp.z_alt = lat, lon, 0.0
            req.waypoints.append(wp)
        self.fence_busy = True

        def done(f):
            self.fence_busy = False
            r = f.result()
            if r is not None and r.success:
                self.fence_ok = True
                self.get_logger().info(f"Geofence yuklendi ({r.wp_transfered} kose)")
            else:
                self.get_logger().warn("Geofence yuklenemedi, tekrar denenecek")
        self.fence_cli.call_async(req).add_done_callback(done)

    def set_mode(self, mode):
        if self.mode_cli.service_is_ready():
            self.mode_cli.call_async(SetMode.Request(custom_mode=mode))

    # Akis hizlari: defaults dosyasindaki MAV1_* baglantidan sonra 1 Hz'e donuyor
    # (olculdu: konum/yon 1 Hz geliyor, harita TF'i 1-2 s'de bir sicriyordu).
    # MAVn_* parametreleri calisma aninda uygulanmiyor; REQUEST_DATA_STREAM (MAVROS
    # set_stream_rate) aninda uyguluyor (olculdu: 1 Hz -> 24 Hz).
    # MAV_DATA_STREAM: 2 EXTENDED_STATUS, 6 POSITION, 10 EXTRA1 (ATTITUDE), 12 EXTRA3
    STREAM_RATES = {6: 25, 10: 25, 12: 2, 2: 2}
    # MAV_CMD_SET_MESSAGE_INTERVAL baglantiya ozel ve parametre/seri-port
    # eslemesinden bagimsizdir. MAVROS veya bir GCS REQUEST_DATA_STREAM gonderse
    # bile kritik mesajlari tekrar kesin hizlarina getirir.
    MESSAGE_RATES = {
        1: 2.0,       # SYS_STATUS
        24: 10.0,     # GPS_RAW_INT
        30: 25.0,     # ATTITUDE
        32: 25.0,     # LOCAL_POSITION_NED
        33: 25.0,     # GLOBAL_POSITION_INT
        193: 2.0,     # EKF_STATUS_REPORT
    }

    def set_message_rate(self, message_id, rate):
        if not self.interval_cli.service_is_ready():
            return False
        fut = self.interval_cli.call_async(
            MessageInterval.Request(message_id=message_id, message_rate=rate))

        def done(f):
            result = f.result()
            if result is None or not result.success:
                self.get_logger().warn(f"MAVLink mesaj hizi ayarlanamadi: id={message_id}")
        fut.add_done_callback(done)
        return True

    def supervise(self):
        now = self.now()
        if self.mav.connected and self.connected_t is None:
            self.connected_t = now
        if self.mav.connected and now - self.connected_t > 8.0 and now - self.last_rate_set > 30.0:
            self.last_rate_set = now
            if self.rate_cli.service_is_ready():
                for sid, hz in self.STREAM_RATES.items():
                    self.rate_cli.call_async(StreamRate.Request(stream_id=sid, message_rate=hz, on_off=True))
            ready = all(self.set_message_rate(mid, rate) for mid, rate in self.MESSAGE_RATES.items())
            if ready and not self.rate_configured:
                self.rate_configured = True
                self.get_logger().info("MAVLink akis hizlari ayarlandi (POSITION/ATTITUDE 25 Hz)")
        if self.mav.connected:
            if self.ekf_pose is None and self.origin_sent < 20:
                self.send_origin()          # GPS kilidinden once (SIM_GPS1_LCKTIME) ulasmali
                self.origin_sent += 1
            if not self.fence_ok:
                self.push_fence()
            if self.estop or self.restart_required:
                if self.mav.mode != "HOLD" and now - self.last_mode_try > 1.0:
                    self.set_mode("HOLD")
                    self.last_mode_try = now
                    if self.estop_applied is not True:
                        self.get_logger().warn("Acil durdurma: Pixhawk HOLD")
                self.estop_applied = True
            elif self.ekf_pose is not None and self.fence_ok:
                # Ilk kurulumda veya panel e-stop'u kalkarken GUIDED'a gec.
                # Sonradan ArduPilot'un geofence/EKF/GCS failsafe nedeniyle
                # sectigi HOLD'u otomatik bozma.
                if self.mav.mode == "GUIDED":
                    self.guided_once = True
                    if self.estop_applied:
                        self.get_logger().info("Acil durdurma kalkti: GUIDED")
                    self.estop_applied = False
                elif ((not self.guided_once or self.estop_applied is True)
                      and now - self.last_mode_try > 1.0):
                    self.set_mode("GUIDED")
                    self.last_mode_try = now
                elif (self.mav.mode == "HOLD" and not self.ekf_failsafe
                      and self.ekf_cleared_t is not None
                      and now - self.ekf_cleared_t > self.ekf_resume_after
                      and now - self.last_mode_try > 1.0):
                    # Sadece EKF failsafe kaynakli HOLD: EKF toparlandi, goreve devam
                    self.get_logger().info("EKF saglikli, HOLD'dan GUIDED'a donuluyor")
                    self.set_mode("GUIDED")
                    self.last_mode_try = now
                    self.ekf_cleared_t = None
                if not self.mav.armed and self.mav.mode == "GUIDED" and now - self.last_arm_try > 3.0:
                    self.last_arm_try = now
                    if self.arm_cli.service_is_ready():
                        self.arm_cli.call_async(CommandBool.Request(value=True))
        err = sum(self.err_hist) / len(self.err_hist) if self.err_hist else None
        self.status_pub.publish(String(data=json.dumps({
            "connected": self.mav.connected, "armed": self.mav.armed, "mode": self.mav.mode or "-",
            "ekf_ok": self.ekf_pose is not None, "fence": self.fence_ok,
            "pos_err": None if err is None else round(err, 3),
            "gps_acc": (self.degrader.last_sent.get("SIM_GPS1_ACC") if self.degrader else None),
            "frames": self.servo_frames, "estop": self.estop,
            "restart_required": self.restart_required,
            "odom_lag_ms": (round(1000 * sorted(self.odom_lag)[len(self.odom_lag) // 2])
                            if self.odom_lag else None),
            "rates_ok": self.rate_configured})))


def main():
    rclpy.init()
    node = AutopilotNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
