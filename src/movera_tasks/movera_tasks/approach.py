"""Ince konumlama ve pil kurallari (ROS'suz, birim testli).

approach_step: Nav2 hedef toleransi (xy 0.10 m) bir biraktirma ya da sarj temasi icin genis.
Nav2 hedefe vardiktan sonra mecanum araba kalan hatayi (ileri, yan, yon) govde hizlariyla
dogrudan kapatir. Hata robot cercevesinde verilir: (ex, ey) hedefin robota gore konumu,
eyaw hedef yonu - robot yonu.

battery_decision: robotun filodan bagimsiz pil kurali. Filo dusuk pilde robotu sarja yollar;
filo baglantisi koparsa ya da filo gec kalirsa robot kendisi korunur:
  * pil kritikse yeni gorev kabul edilmez,
  * yuk henuz alinmadiysa gorev birakilir (filo baska robota verir),
  * yuk alindiysa teslim edilir (yuk yolda birakilmaz), sonra sarja gidilir.
"""

import math
from dataclasses import dataclass
from typing import Tuple


@dataclass
class ApproachConfig:
    k_lin: float = 1.0
    k_ang: float = 1.5
    max_v: float = 0.10          # m/s
    max_w: float = 0.20          # rad/s
    min_v: float = 0.012         # m/s: surtunmeyi yenmek icin en kucuk hiz (hata tolerans ustundeyse)
    pos_tol: float = 0.015       # m
    yaw_tol: float = math.radians(0.8)


def approach_step(ex: float, ey: float, eyaw: float, cfg: ApproachConfig = ApproachConfig()
                  ) -> Tuple[float, float, float, bool]:
    """(vx, vy, wz, bitti). Konum ve yon ayni anda kapatilir; hiz vektoru hata yonunde."""
    d = math.hypot(ex, ey)
    eyaw = math.atan2(math.sin(eyaw), math.cos(eyaw))
    if d <= cfg.pos_tol and abs(eyaw) <= cfg.yaw_tol:
        return 0.0, 0.0, 0.0, True
    vx = vy = 0.0
    if d > cfg.pos_tol:
        v = min(cfg.max_v, max(cfg.min_v, cfg.k_lin * d))
        vx, vy = v * ex / d, v * ey / d
    wz = 0.0
    if abs(eyaw) > cfg.yaw_tol:
        wz = max(-cfg.max_w, min(cfg.max_w, cfg.k_ang * eyaw))
        if abs(wz) < 0.02:
            wz = math.copysign(0.02, eyaw)
    return vx, vy, wz, False


def target_in_robot(robot: Tuple[float, float, float], target: Tuple[float, float, float]):
    """Ayni cercevedeki robot ve hedef pozundan hedefin robot cercevesindeki (ex, ey, eyaw)'i."""
    rx, ry, ryaw = robot
    tx, ty, tyaw = target
    dx, dy = tx - rx, ty - ry
    c, s = math.cos(ryaw), math.sin(ryaw)
    return c * dx + s * dy, -s * dx + c * dy, math.atan2(math.sin(tyaw - ryaw), math.cos(tyaw - ryaw))


@dataclass
class BatteryConfig:
    critical: float = 15.0       # %: yeni gorev yok, alinmamis gorev birakilir
    resume: float = 40.0         # %: kritikten sonra tekrar gorev almak icin en az bu kadar sarj


def battery_decision(battery: float, has_task: bool, picked: bool, charging_lock: bool,
                     cfg: BatteryConfig = BatteryConfig()) -> str:
    """ok | refuse (yeni gorevi alma) | abort (gorevi birak, sarja git) | finish (teslim et, sonra sarj)

    charging_lock: daha once kritik olundu ve resume'a kadar sarj edilmedi.
    """
    low = battery <= cfg.critical or (charging_lock and battery < cfg.resume)
    if not low:
        return "ok"
    if not has_task:
        return "refuse"
    return "finish" if picked else "abort"
