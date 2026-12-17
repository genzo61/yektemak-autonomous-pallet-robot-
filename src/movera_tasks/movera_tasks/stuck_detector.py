"""Takilma tespiti (ROS'suz, birim testli): Nav2 suruyor ama robot ilerlemiyor.

LiDAR duzleminin altinda kalan engeller (catal ucu, yere dusmus palet, rampa kenari) tarayicida
gorunmez; robot itmeye devam eder. Nav2'nin ilerleme denetcisi bunu fark eder ama sebebini
bilmez: kurtarma davranislari ayni yolu tekrar dener. Burada:

  surus etkin (Nav2 komutu tekerlege gidiyor, guvenlik katmani durdurmuyor) ve
  stuck_time boyunca robot min_progress'ten fazla yer degistirmedi, min_rotation'dan fazla donmedi
  -> takildi. Engel yolun ilerledigi yonde, govdenin o yondeki kenarinin hemen onunde varsayilir.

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


@dataclass
class StuckDetector:
    cfg: StuckConfig = field(default_factory=StuckConfig)
    anchor: Optional[Tuple[float, Pose]] = None
    last_event: float = -1e9

    def update(self, t: float, pose: Pose, active: bool) -> bool:
        """Takilma olayi varsa True (bir kez; cooldown boyunca tekrar yok)."""
        if not active:
            self.anchor = None
            return False
        if self.anchor is None:
            self.anchor = (t, pose)
            return False
        t0, p0 = self.anchor
        moved = math.hypot(pose[0] - p0[0], pose[1] - p0[1])
        turned = abs(math.atan2(math.sin(pose[2] - p0[2]), math.cos(pose[2] - p0[2])))
        if moved > self.cfg.min_progress or turned > self.cfg.min_rotation:
            self.anchor = (t, pose)
            return False
        if t - t0 >= self.cfg.stuck_time and t - self.last_event >= self.cfg.cooldown:
            self.last_event = t
            self.anchor = (t, pose)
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


def blocked_point(pose: Pose, direction: float, half_length: float, half_width: float,
                  radius: float, gap: float = 0.05) -> Tuple[float, float]:
    """Govde (dikdortgen, yari olculer) kenarinin `direction` (govde cercevesi) yonundeki
    noktasindan radius + gap ilerideki merkez (harita cercevesi)."""
    c, s = math.cos(direction), math.sin(direction)
    tx = half_length / abs(c) if abs(c) > 1e-9 else math.inf
    ty = half_width / abs(s) if abs(s) > 1e-9 else math.inf
    edge = min(tx, ty)
    d = edge + radius + gap
    x, y, yaw = pose
    a = yaw + direction
    return x + d * math.cos(a), y + d * math.sin(a)

