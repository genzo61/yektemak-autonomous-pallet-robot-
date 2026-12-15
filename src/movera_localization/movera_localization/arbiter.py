"""Konum kaynagi hakemi (ROS bagimsiz, birim testli).

Iki mutlak konum kaynagi var ve ikisi de her yerde guvenilir degil:

  LIDAR  AMCL (2D LiDAR + kayitli harita). Kapali alanda duvar/raf bol, cok iyi.
         Acik avluda nirengi seyrek: kovaryans buyur, yanlis eslesmeye kayabilir.
  GNSS   RTK. Acik gokte FIX ~1.5 cm. Bina yaninda/konteyner golgesinde FLOAT,
         cati altinda yok ya da cok yollu yansima ile yanlis.

Hakem her olcumu EKF'ye (robot_localization) gondermeden once suzgecten gecirir:

  * Bolge (indoor / transition / outdoor) kaynaga on agirlik verir.
  * GNSS sadece FIX (her yerde) ve FLOAT (indoor disinda, buyutulmus kovaryansla) gecer.
  * Her olcum fuzyon tahminine gore yenilik (innovation) kapisindan gecer. Kapiyi
    surekli asan RTK FIX, EKF'nin kaydigini gosterir: bir sure sonra kabul edilir.
  * AMCL, guvenilir RTK FIX'ten uzaklasirsa (kacirilmis robot / yanlis esleme) fuzyon
    pozuyla yeniden tohumlanir. Kapiya donerken AMCL boylece dogru yerden baslar.
  * Iki kaynak da yoksa robot olu hesapla (tekerlek + IMU) gider; hiz kisilir.

Bu modul sadece karar verir; mesajlar localization_arbiter dugumundedir.
"""

import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

INDOOR, TRANSITION, OUTDOOR = "indoor", "transition", "outdoor"

# Kaynak durumu (panel / log)
FUSED, LIDAR, GNSS, DEAD_RECKONING, LOST = "LIDAR+GNSS", "LIDAR", "GNSS", "DEAD_RECKONING", "LOST"


@dataclass
class ArbiterConfig:
    # AMCL kabul: konum std (m) ve yon std (rad) bu degerlerin altinda olmali
    lidar_max_std: float = 0.35
    lidar_max_yaw_std: float = 0.25
    lidar_outdoor_scale: float = 4.0      # acik alanda AMCL kovaryansi bu katsayi ile buyur
    lidar_gate: float = 1.0               # fuzyon tahminine en fazla uzaklik (m)
    lidar_force_after: float = 3.0        # RTK yokken kapiyi bu kadar s asan, emin AMCL kabul edilir
    # GNSS kabul
    gnss_fix_min_std: float = 0.03        # FIX kovaryansi en az bu (asiri guveni onler)
    gnss_float_std: float = 0.35          # FLOAT'a verilen std
    gnss_transition_scale: float = 2.0    # gecis bolgesinde kovaryans katsayisi
    gnss_gate: float = 1.0
    gnss_force_after: float = 3.0         # kapiyi bu kadar s ustuste asan FIX kabul edilir
    # AMCL yeniden tohumlama (RTK FIX referans alinarak)
    reseed_distance: float = 0.5
    reseed_after: float = 2.0             # sapma bu kadar s surmeli
    reseed_cooldown: float = 5.0
    reseed_fix_age: float = 3.0           # son FIX bu kadar s icinde olmali
    # Kaynak yoklugu
    source_timeout: float = 1.5
    lost_after: float = 30.0
    # Hiz siniri (yuzde, 100 = sinirsiz)
    speed_float_only: float = 70.0
    speed_dead_reckoning: float = 40.0
    speed_lost: float = 15.0


@dataclass
class Zone:
    name: str
    rect: Tuple[float, float, float, float]
    type: str


@dataclass
class Decision:
    accept: bool
    std: float = 0.0          # EKF'ye gidecek konum std (m)
    reason: str = ""


@dataclass
class ArbiterState:
    source: str = DEAD_RECKONING
    zone: str = OUTDOOR
    zone_name: Optional[str] = None
    gnss_mode: str = "NONE"
    last_lidar: float = -1e9
    last_gnss: float = -1e9
    last_fix: float = -1e9
    last_any: float = 0.0
    gnss_reject_since: Optional[float] = None
    lidar_reject_since: Optional[float] = None
    lidar_dev_since: Optional[float] = None
    last_reseed: float = -1e9
    lidar_dev: float = 0.0
    gnss_dev: float = 0.0
    reseeds: int = 0
    rejected: dict = field(default_factory=lambda: {"lidar": 0, "gnss": 0})


def parse_zones(items) -> List[Zone]:
    out = []
    for z in items or []:
        x0, y0, x1, y1 = (float(v) for v in z["rect"])
        out.append(Zone(z.get("name", z["type"]), (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)),
                        z["type"]))
    return out


class Arbiter:

    def __init__(self, zones: List[Zone], cfg: ArbiterConfig = ArbiterConfig(), t0: float = 0.0):
        self.zones = zones
        self.cfg = cfg
        self.s = ArbiterState(last_any=t0)
        self.fused: Optional[Tuple[float, float, float]] = None

    # ------------------------------------------------------------------ girdiler
    def zone_at(self, x, y):
        for z in self.zones:          # ilk eslesen kazanir (yaml sirasi = oncelik)
            x0, y0, x1, y1 = z.rect
            if x0 <= x <= x1 and y0 <= y <= y1:
                return z.type, z.name
        return OUTDOOR, None

    def update_fused(self, x, y, yaw):
        """EKF ciktisi: bolge ve yenilik hesabi bunun uzerinden."""
        self.fused = (x, y, yaw)
        self.s.zone, self.s.zone_name = self.zone_at(x, y)

    def set_gnss_mode(self, mode):
        self.s.gnss_mode = mode

    # ------------------------------------------------------------------ kararlar
    def _dist(self, x, y):
        if self.fused is None:
            return 0.0
        return math.hypot(x - self.fused[0], y - self.fused[1])

    def lidar(self, t, x, y, std_xy, std_yaw) -> Decision:
        """AMCL pozu. std_xy: konum std (m), std_yaw: yon std (rad)."""
        c = self.cfg
        dev = self._dist(x, y)
        self.s.lidar_dev = dev
        if std_xy > c.lidar_max_std or std_yaw > c.lidar_max_yaw_std:
            return self._reject_lidar(f"AMCL belirsiz (std {std_xy:.2f} m)")
        if dev > c.lidar_gate and self.fused is not None:
            s = self.s
            fix_recent = (t - s.last_fix) <= c.reseed_fix_age and (t - s.last_gnss) <= c.reseed_fix_age
            s.lidar_reject_since = s.lidar_reject_since if s.lidar_reject_since is not None else t
            # RTK FIX varken haksiz olan AMCL'dir (yeniden tohumlanir). RTK yokken emin ve
            # tutarli AMCL, olu hesapla kaymis EKF'yi duzeltmeli.
            if fix_recent or t - s.lidar_reject_since < c.lidar_force_after:
                return self._reject_lidar(f"AMCL fuzyondan {dev:.2f} m uzak", keep_timer=not fix_recent)
        self.s.lidar_reject_since = None
        std = std_xy * (c.lidar_outdoor_scale if self.s.zone == OUTDOOR else 1.0)
        self.s.last_lidar = t
        return Decision(True, std, "ok")

    def _reject_lidar(self, why, keep_timer=False):
        self.s.rejected["lidar"] += 1
        if not keep_timer:
            self.s.lidar_reject_since = None
        return Decision(False, reason=why)

    def gnss(self, t, x, y, std) -> Decision:
        """navsat_transform ciktisi (map cercevesinde). Mod set_gnss_mode ile gelir."""
        c, s = self.cfg, self.s
        mode = s.gnss_mode
        if mode == "FIX":
            s.last_fix = t
        if s.zone == INDOOR:
            return self._reject_gnss(t, f"kapali alanda GNSS ({mode}) yok sayildi")
        if mode == "FIX":
            out_std = max(std, c.gnss_fix_min_std)
        elif mode == "FLOAT":
            out_std = max(std, c.gnss_float_std)
        else:
            return self._reject_gnss(t, f"GNSS {mode}")
        if s.zone == TRANSITION:
            out_std *= c.gnss_transition_scale
        dev = self._dist(x, y)
        s.gnss_dev = dev
        gate = c.gnss_gate * (1.0 if mode == "FIX" else 2.0)
        if dev > gate and self.fused is not None:
            if mode == "FIX":
                s.gnss_reject_since = s.gnss_reject_since if s.gnss_reject_since is not None else t
                if t - s.gnss_reject_since < c.gnss_force_after:
                    return self._reject_gnss(t, f"RTK FIX fuzyondan {dev:.2f} m uzak", keep_timer=True)
                # Uzun sure tutarli FIX: EKF kaymis, RTK'ya guven
            else:
                return self._reject_gnss(t, f"FLOAT fuzyondan {dev:.2f} m uzak")
        s.gnss_reject_since = None
        s.last_gnss = t
        return Decision(True, out_std, "ok")

    def _reject_gnss(self, t, why, keep_timer=False):
        self.s.rejected["gnss"] += 1
        if not keep_timer:
            self.s.gnss_reject_since = None
        return Decision(False, reason=why)

    def should_reseed_lidar(self, t, amcl_xy) -> bool:
        """AMCL guvenilir RTK FIX'li fuzyondan uzaklastiysa True (fuzyon pozuyla tohumla)."""
        c, s = self.cfg, self.s
        if self.fused is None or amcl_xy is None:
            return False
        fix_recent = (t - s.last_fix) <= c.reseed_fix_age and (t - s.last_gnss) <= c.reseed_fix_age
        dev = self._dist(*amcl_xy)
        if not fix_recent or dev < c.reseed_distance:
            s.lidar_dev_since = None
            return False
        s.lidar_dev_since = s.lidar_dev_since if s.lidar_dev_since is not None else t
        if t - s.lidar_dev_since >= c.reseed_after and t - s.last_reseed >= c.reseed_cooldown:
            s.last_reseed = t
            s.lidar_dev_since = None
            s.reseeds += 1
            return True
        return False

    # ------------------------------------------------------------------ durum
    def hold(self, t):
        """Robot duruyor: AMCL yeni olcum yayinlamaz ama durarken konum da kaymaz.
        Duruldugu anda taze olan kaynaklar taze sayilmaya devam eder."""
        c, s = self.cfg, self.s
        if t - s.last_lidar <= c.source_timeout:
            s.last_lidar = t
        if t - s.last_gnss <= c.source_timeout and s.gnss_mode in ("FIX", "FLOAT"):
            s.last_gnss = t

    def tick(self, t):
        """Kaynak durumunu ve hiz sinirini gunceller. (source, speed_percent) dondurur."""
        c, s = self.cfg, self.s
        lid = (t - s.last_lidar) <= c.source_timeout
        gn = (t - s.last_gnss) <= c.source_timeout
        if lid or gn:
            s.last_any = t
        if lid and gn:
            s.source = FUSED
        elif lid:
            s.source = LIDAR
        elif gn:
            s.source = GNSS
        elif t - s.last_any > c.lost_after:
            s.source = LOST
        else:
            s.source = DEAD_RECKONING
        speed = 100.0
        if s.source == GNSS and s.gnss_mode == "FLOAT":
            speed = c.speed_float_only
        elif s.source == DEAD_RECKONING and t - s.last_any > c.source_timeout:
            speed = c.speed_dead_reckoning
        elif s.source == LOST:
            speed = c.speed_lost
        return s.source, speed

    def status(self, t):
        s = self.s
        return {"source": s.source, "zone": s.zone, "zone_name": s.zone_name, "gnss_mode": s.gnss_mode,
                "lidar_dev": round(s.lidar_dev, 3), "gnss_dev": round(s.gnss_dev, 3),
                "since_last_fix": None if s.last_fix < -1e8 else round(t - s.last_fix, 1),
                "reseeds": s.reseeds, "rejected": dict(s.rejected)}


def combine_speed(*percents):
    """SpeedLimit yuzdeleri: 0 ya da >=100 sinirsiz demek; en kisitlayici kazanir."""
    vals = [p for p in percents if p is not None and 0.0 < p < 100.0]
    return min(vals) if vals else 0.0
