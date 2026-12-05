"""ArduPilot SITL JSON fizik arayuzu: paket cozme, cerceve donusumleri, skid-steer.

ROS'tan bagimsizdir (birim testi var). Protokol (libraries/SITL/SIM_JSON.*):
  SITL -> fizik:  UDP 9002 + 10*I, ikili servo paketi
                  <HHI16H : magic(18458), frame_rate, frame_count, pwm[16]
                  (32 kanalli surum: magic 29569, pwm[32])
  fizik -> SITL:  ayni sokete JSON metni + "\\n"
                  timestamp (s), imu.gyro [rad/s, FRD], imu.accel_body [m/s2, FRD,
                  durgunken (0, 0, -9.81)], position [m, NED], attitude [roll,
                  pitch, yaw, NED], velocity [m/s, NED]
  Kilitli adim: SITL her servo paketinden sonra yeni zaman damgali durum
  bekler; ayni damga gelirse zamani ilerletmez.

Cerceveler: Gazebo dunyasi ENU (x dogu, y kuzey), govde FLU. ArduPilot NED ve FRD.
  NED = (y, x, -z),  FRD = (x, -y, -z),  yaw_ned = pi/2 - yaw_enu
"""

import json
import math
import struct
from dataclasses import dataclass

MAGIC_16 = 18458
MAGIC_32 = 29569
FMT_16 = "<HHI16H"
FMT_32 = "<HHI32H"


def parse_servo_packet(data: bytes):
    """(frame_rate, frame_count, pwm listesi) ya da None."""
    if len(data) >= struct.calcsize(FMT_32):
        magic = struct.unpack_from("<H", data)[0]
        if magic == MAGIC_32:
            v = struct.unpack_from(FMT_32, data)
            return v[1], v[2], list(v[3:])
    if len(data) >= struct.calcsize(FMT_16):
        v = struct.unpack_from(FMT_16, data)
        if v[0] == MAGIC_16:
            return v[1], v[2], list(v[3:])
    return None


def wrap_pi(a):
    return math.atan2(math.sin(a), math.cos(a))


def enu_to_ned(x, y, z=0.0):
    return (y, x, -z)


def flu_to_frd(x, y, z):
    return (x, -y, -z)


def yaw_enu_to_ned(yaw):
    return wrap_pi(math.pi / 2.0 - yaw)


@dataclass
class VehicleState:
    """Gazebo gercek durumu (dunya ENU, govde FLU)."""
    t: float
    x: float
    y: float
    yaw: float
    vx_body: float = 0.0        # ileri hiz (m/s)
    vy_body: float = 0.0
    wz: float = 0.0             # FLU, saat yonu tersi +
    roll: float = 0.0
    pitch: float = 0.0
    accel_flu: tuple = (0.0, 0.0, 9.81)   # IMU olcumu (yercekimi tepkisi dahil)
    gyro_flu: tuple = None                # None ise (0, 0, wz)


def state_json(s: VehicleState) -> bytes:
    """SITL'e gidecek JSON satiri."""
    c, sn = math.cos(s.yaw), math.sin(s.yaw)
    vx_w = s.vx_body * c - s.vy_body * sn          # ENU dunya hizi
    vy_w = s.vx_body * sn + s.vy_body * c
    gyro = s.gyro_flu if s.gyro_flu is not None else (0.0, 0.0, s.wz)
    d = {
        "timestamp": round(s.t, 6),
        "imu": {"gyro": [round(v, 6) for v in flu_to_frd(*gyro)],
                "accel_body": [round(v, 5) for v in flu_to_frd(*s.accel_flu)]},
        "position": [round(v, 5) for v in enu_to_ned(s.x, s.y, 0.0)],
        # FLU->FRD: roll ayni, pitch ters
        "attitude": [round(s.roll, 6), round(-s.pitch, 6), round(yaw_enu_to_ned(s.yaw), 6)],
        "velocity": [round(v, 5) for v in enu_to_ned(vx_w, vy_w, 0.0)],
    }
    return (json.dumps(d, separators=(",", ":")) + "\n").encode()


@dataclass
class SkidConfig:
    """Skid-steer cikislari: SERVOn_FUNCTION 73 (sol gaz) / 74 (sag gaz)."""
    left_channel: int = 0          # pwm listesindeki indeks (SERVO1 -> 0)
    right_channel: int = 2         # SERVO3 -> 2
    wheel_speed_max: float = 2.0   # tam gazda teker hizi (m/s)
    track: float = 0.78            # etkin iz genisligi (m)
    pwm_min: int = 1000
    pwm_max: int = 2000
    deadband: int = 5


def pwm_to_unit(pwm, cfg: SkidConfig):
    mid = 0.5 * (cfg.pwm_min + cfg.pwm_max)
    half = 0.5 * (cfg.pwm_max - cfg.pwm_min)
    if pwm <= 0 or abs(pwm - mid) <= cfg.deadband:
        return 0.0
    return max(-1.0, min(1.0, (pwm - mid) / half))


def servo_to_twist(pwm, cfg: SkidConfig):
    """Sol/sag gaz -> (v ileri m/s, w rad/s)."""
    vl = pwm_to_unit(pwm[cfg.left_channel], cfg) * cfg.wheel_speed_max
    vr = pwm_to_unit(pwm[cfg.right_channel], cfg) * cfg.wheel_speed_max
    return 0.5 * (vl + vr), (vr - vl) / cfg.track


def twist_to_servo(v, w, cfg: SkidConfig):
    """Ters donusum (test ve gercek robot notlari icin)."""
    vl, vr = v - w * cfg.track / 2.0, v + w * cfg.track / 2.0
    mid = 0.5 * (cfg.pwm_min + cfg.pwm_max)
    half = 0.5 * (cfg.pwm_max - cfg.pwm_min)
    f = lambda s: int(round(mid + max(-1.0, min(1.0, s / cfg.wheel_speed_max)) * half))  # noqa: E731
    return f(vl), f(vr)
