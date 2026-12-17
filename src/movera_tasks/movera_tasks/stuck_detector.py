"""Takilma tespiti (ROS'suz, birim testli): Nav2 suruyor ama robot ilerlemiyor.

LiDAR duzleminin altinda kalan engeller (catal ucu, yere dusmus palet, rampa kenari) tarayicida
gorunmez; robot itmeye devam eder. Nav2'nin ilerleme denetcisi bunu fark eder ama sebebini
bilmez: kurtarma davranislari ayni yolu tekrar dener. Burada:

  surus etkin (Nav2 komutu tekerlege gidiyor, guvenlik katmani durdurmuyor) iken toplam stuck_time
  boyunca robot min_progress'ten fazla yer degistirmedi, min_rotation'dan fazla donmedi -> takildi.
  Sadece etkin sure sayilir: Nav2 kurtarma beklemeleri ya da guvenlik durdurmasi sayaci
  ilerletmez; reset_idle'dan uzun bekleme sayaci sifirlar. Engel yolun ilerledigi yonde, govdenin o yondeki kenarinin hemen onunde varsayilir.

Not: komut hizi ile olculen hizi karsilastirmak yetmez. MPPI ornekleri olculen hizdan baslar;
robot itip kalinca kontrolcunun istedigi hiz da ~0.02 m/s'ye duser.
"""

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence, Tuple

Pose = Tuple[float, float, float]


@dataclass
class StuckConfig:
    stuck_time: float = 8.0      # s
    min_progress: float = 0.15   # m
    min_rotation: float = 0.35   # rad
    cooldown: float = 12.0       # s: ayni olay tekrar tekrar bildirilmesin
    reset_idle: float = 10.0     # s: bundan uzun etkin olmayan sure sayaci sifirlar


@dataclass
class StuckDetector:
    cfg: StuckConfig = field(default_factory=StuckConfig)
    anchor: Optional[Pose] = None
    active_time: float = 0.0
    last_t: Optional[float] = None
    idle_since: Optional[float] = None
    last_event: float = -1e9

    def update(self, t: float, pose: Pose, active: bool) -> bool:
        """Takilma olayi varsa True (bir kez; cooldown boyunca tekrar yok)."""
        dt = 0.0 if self.last_t is None else max(0.0, t - self.last_t)
        self.last_t = t
        if not active:
            if self.idle_since is None:
                self.idle_since = t
            if t - self.idle_since > self.cfg.reset_idle:
                self.anchor, self.active_time = None, 0.0
            return False
        self.idle_since = None
        if self.anchor is None:
            self.anchor, self.active_time = pose, 0.0
            return False
        p0 = self.anchor
        moved = math.hypot(pose[0] - p0[0], pose[1] - p0[1])
        turned = abs(math.atan2(math.sin(pose[2] - p0[2]), math.cos(pose[2] - p0[2])))
        if moved > self.cfg.min_progress or turned > self.cfg.min_rotation:
            self.anchor, self.active_time = pose, 0.0
            return False
        self.active_time += dt
        if self.active_time >= self.cfg.stuck_time and t - self.last_event >= self.cfg.cooldown:
            self.last_event = t
            self.anchor, self.active_time = pose, 0.0
            return True
        return False


def path_direction(pose: Pose, path: Sequence[Tuple[float, float]], lookahead: float = 1.5) -> Optional[float]:
    """Yolun robottan lookahead uzaktaki ilk noktasinin govde cercevesindeki yonu (rad)."""
    x, y, yaw = pose
    if not path:
        return None
    # robota en yakin noktadan ileri bak
    k0 = min(range(len(path)), key=lambda k: math.hypot(path[k][0] - x, path[k][1] - y))
    for px, py in list(path[k0:]):
        if math.hypot(px - x, py - y) >= lookahead:
            a = math.atan2(py - y, px - x) - yaw
            return math.atan2(math.sin(a), math.cos(a))
    px, py = path[-1]
    if math.hypot(px - x, py - y) < 0.2:
        return None
    a = math.atan2(py - y, px - x) - yaw
    return math.atan2(math.sin(a), math.cos(a))


def rect_distance(px: float, py: float, half_length: float, half_width: float) -> float:
    """Govde cercevesindeki noktanin dikdortgene (merkezde, yari olculer) uzakligi; icerde 0."""
    dx = max(abs(px) - half_length, 0.0)
    dy = max(abs(py) - half_width, 0.0)
    return math.hypot(dx, dy)


def blocked_point(pose: Pose, direction: float, half_length: float, half_width: float,
                  radius: float, gap: float = 0.10) -> Tuple[float, float]:
    """`direction` (govde cercevesi) isininda, merkezi govdeden (tum dikdortgen, koseler dahil)
    en az radius + gap uzakta olan en yakin daire merkezi (harita cercevesi). Daire govdeye
    degmez: Nav2 geri gitme/carpisma denetimi robotu 'carpismada' saymaz."""
    c, s = math.cos(direction), math.sin(direction)
    need = radius + gap
    lo, hi = 0.0, math.hypot(half_length, half_width) + need
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        if rect_distance(mid * c, mid * s, half_length, half_width) >= need:
            hi = mid
        else:
            lo = mid
    x, y, yaw = pose
    a = yaw + direction
    return x + hi * math.cos(a), y + hi * math.sin(a)
