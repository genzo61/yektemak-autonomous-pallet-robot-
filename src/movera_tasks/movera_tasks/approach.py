"""Ince konumlama ve pil kurallari (ROS'suz, birim testli).

approach_step: Nav2 hedef toleransi (xy 0.10 m) bir biraktirma ya da sarj temasi icin genis.
Nav2 hedefe vardiktan sonra mecanum araba kalan hatayi (ileri, yan, yon) govde hizlariyla
dogrudan kapatir. Hata robot cercevesinde verilir: (ex, ey) hedefin robota gore konumu,
eyaw hedef yonu - robot yonu.

battery_decision: robotun filodan bagimsiz pil kurali. Filo dusuk pilde robotu sarja yollar;
filo baglantisi koparsa ya da filo gec kalirsa robot kendisi korunur:
  * pil kritikse yeni gorev kabul edilmez,
  * yuk henuz alinmadiysa gorev birakilir (filo baska robota verir),
  * yuk alindiysa teslim edilir (yuk yolda birakilmaz), sonra sarja gidilir; kalan enerji birakma
    noktasina yetmiyorsa robot oldugu yerde guvenli durur ve operator cagrilir (loaded_decision).

task_admission: kritik pilde TASIMA reddedilir, robotun KENDI sarj istasyonuna donus ise enerji
yetiyorsa kabul edilir. Yetki hedef pozuna bakilarak dogrulanir (is_home_charge); mesajdaki
'source' / 'purpose' alani tek basina hareket izni vermez.
"""

import math
from dataclasses import dataclass
from typing import Optional, Tuple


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
    reserve: float = 2.0         # %: varista kalmasi gereken en az pil
    path_factor: float = 1.3     # gercek yol / kus ucusu mesafe payi
    loaded_factor: float = 1.4   # yukluyken metre basina tuketim carpani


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


def energy_needed(distance: float, per_meter: float, loaded: bool = False,
                  cfg: BatteryConfig = BatteryConfig()) -> float:
    """Kus ucusu distance (m) icin tahmini pil (%), yol payi dahil, yedek haric."""
    return distance * cfg.path_factor * per_meter * (cfg.loaded_factor if loaded else 1.0)


def energy_ok(battery: float, distance: float, per_meter: float, loaded: bool = False,
              cfg: BatteryConfig = BatteryConfig()) -> bool:
    if not (math.isfinite(battery) and math.isfinite(distance)):
        return False
    return battery - energy_needed(distance, per_meter, loaded, cfg) >= cfg.reserve


def transport_need(xy, pick, drop, home, per_meter: float, cfg: BatteryConfig = BatteryConfig()) -> float:
    """xy'den pick'e bos, pick'ten drop'a yuklu, oradan sarj istasyonuna bos: gereken pil (%), yedek dahil."""
    return (energy_needed(math.hypot(pick[0] - xy[0], pick[1] - xy[1]), per_meter, False, cfg)
            + energy_needed(math.hypot(drop[0] - pick[0], drop[1] - pick[1]), per_meter, True, cfg)
            + energy_needed(math.hypot(home[0] - drop[0], home[1] - drop[1]), per_meter, False, cfg) + cfg.reserve)


def is_home_charge(task: dict, home, pos_tol: float = 0.10, yaw_tol: float = 0.10) -> bool:
    """Gorev, robotun kendi yetkili sarj istasyonuna donus mu? Hedef POZU robotun kendi ayarindaki
    home ile karsilastirilir; gorevi kimin verdigine bakilmaz."""
    if task.get("kind") != "goto":
        return False
    try:
        x, y, yaw = (float(v) for v in task["pose"])
    except (KeyError, TypeError, ValueError):
        return False
    if not all(math.isfinite(v) for v in (x, y, yaw)):
        return False
    dyaw = math.atan2(math.sin(yaw - home[2]), math.cos(yaw - home[2]))
    return math.hypot(x - home[0], y - home[1]) <= pos_tol and abs(dyaw) <= yaw_tol


def task_admission(task: dict, battery: float, charge_lock: bool, home, distance_home: float,
                   per_meter: float, loaded: bool = False,
                   cfg: BatteryConfig = BatteryConfig(), xy=None) -> Tuple[Optional[str], str]:
    """Yeni gorev kabul edilsin mi: (None, "") ya da (hata kodu, aciklama).
    xy: robotun yeri; verilirse tasimada alma + teslim + sarja donus enerjisi de denetlenir."""
    if is_home_charge(task, home):
        if energy_ok(battery, distance_home, per_meter, loaded, cfg):
            return None, ""
        need = energy_needed(distance_home, per_meter, loaded, cfg) + cfg.reserve
        return "ENERGY_INSUFFICIENT", (f"enerji sarj istasyonuna yetmiyor (%{battery:.0f}, gereken "
                                       f"%{need:.0f}): robot yerinde duruyor, operator gerekli")
    if task.get("purpose") == "charge":
        return "CHARGE_TARGET_UNAUTHORIZED", "sarj gorevinin hedefi bu robotun yetkili istasyonu degil"
    if battery_decision(battery, False, False, charge_lock, cfg) == "refuse":
        return "BATTERY_CRITICAL", f"pil kritik (%{battery:.0f}), gorev alinmadi"
    if xy is not None and task.get("pick_pose") and task.get("drop_pose"):
        need = transport_need(xy, task["pick_pose"], task["drop_pose"], home, per_meter, cfg)
        if not battery >= need:
            return "ENERGY_INSUFFICIENT", (f"pil (%{battery:.0f}) tasima ve sarja donuse yetmiyor "
                                           f"(gereken %{need:.0f}): gorev alinmadi, sarj gerekli")
    return None, ""


def loaded_decision(battery: float, distance_drop: float, per_meter: float, charge_lock: bool,
                    cfg: BatteryConfig = BatteryConfig()) -> str:
    """Yuk robottayken: ok | finish (teslim et, sonra sarj) | hold (enerji yetmez: guvenli dur).
    Yeterlilik kritik esikten bagimsizdir: uzak teslimde %15'in cok ustunde de yetmeyebilir."""
    if not energy_ok(battery, distance_drop, per_meter, True, cfg):
        return "hold"
    return battery_decision(battery, True, True, charge_lock, cfg)
