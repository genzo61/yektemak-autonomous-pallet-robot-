"""Hareket komutu secici (ROS'suz cekirdek): tekerlege tek bir yerden, kurallara gore komut gider.

Girisler (hepsi Twist benzeri (vx, vy, wz)):
  dock    gorev katmaninin dogrudan komutlari (yanasma, yukun altindan cikis, dur). Goreli
          manevralar: harita konumuna dayanmaz, konum kilidinden etkilenmez.
  auto    Nav2 (smoother -> collision_monitor) cikisi. Konum kaybinda kilitlenir.
  teleop  elle surus. Sadece manuel modda kabul edilir; komutlar surekli gelmeli (deadman),
          hiz teleop_max_linear / teleop_max_angular ile sinirli.

Kurallar (oncelik sirasiyla):
  1. Acil durdurma (estop) etkinse: sifir. Kaldirilana kadar kilitli kalir.
  2. Manuel mod: sadece taze teleop komutu (sinirlanmis), yoksa sifir. Otonom girisler yok sayilir.
  3. Otonom mod: taze dock komutu varsa o; yoksa taze ve kilitsiz auto komutu; yoksa sifir.
     Konum kilidi (localization_ok False) sadece auto'yu keser.
Bir giris timeout'tan eski ise yok sayilir (bekci): ureten dugum coktuyse robot durur.
"""

from dataclasses import dataclass, field
from math import hypot
from typing import Dict, Optional, Tuple

Cmd = Tuple[float, float, float]
ZERO: Cmd = (0.0, 0.0, 0.0)


@dataclass
class MuxConfig:
    timeout: float = 0.5               # s, otonom girisler
    teleop_timeout: float = 0.3        # s, deadman
    teleop_max_linear: float = 0.4     # m/s
    teleop_max_angular: float = 0.5    # rad/s
    health_timeout: float = 2.0        # s; konum saglik mesaji bu kadar gelmezse auto kilitlenir
    require_localization: bool = True


@dataclass
class CommandMux:
    cfg: MuxConfig = field(default_factory=MuxConfig)
    estop: bool = False
    manual: bool = False
    localization_ok: Optional[bool] = None   # None: henuz saglik mesaji yok
    localization_reason: str = "konum saglik bilgisi yok"
    health_t: float = -1e9
    inputs: Dict[str, Tuple[float, Cmd]] = field(default_factory=dict)

    def command(self, name: str, t: float, cmd: Cmd):
        if name not in ("dock", "auto", "teleop"):
            raise ValueError(f"bilinmeyen giris: {name}")
        self.inputs[name] = (t, tuple(float(v) for v in cmd))

    def set_health(self, t: float, motion_allowed: bool, reason: str = ""):
        self.localization_ok = bool(motion_allowed)
        self.localization_reason = reason
        self.health_t = t

    def set_estop(self, on: bool):
        self.estop = bool(on)
        if on:
            self.inputs.clear()     # kaldirilinca eski komutlarla hareket etme

    def set_manual(self, on: bool):
        if bool(on) != self.manual:
            self.inputs.clear()
        self.manual = bool(on)

    def _fresh(self, name: str, t: float, timeout: float) -> Optional[Cmd]:
        v = self.inputs.get(name)
        if v is None or t - v[0] > timeout:
            return None
        return v[1]

    def auto_lock(self, t: float) -> Optional[str]:
        """auto girisini kesen neden (yoksa None)."""
        if not self.cfg.require_localization:
            return None
        if t - self.health_t > self.cfg.health_timeout:
            return "konum saglik bilgisi gelmiyor"
        if not self.localization_ok:
            return self.localization_reason or "konum guvenilir degil"
        return None

    def select(self, t: float) -> Tuple[Cmd, str, str]:
        """(komut, kaynak, aciklama). kaynak: estop | teleop | dock | auto | none."""
        if self.estop:
            return ZERO, "estop", "acil durdurma"
        if self.manual:
            c = self._fresh("teleop", t, self.cfg.teleop_timeout)
            if c is None:
                return ZERO, "none", "manuel mod: komut yok"
            return self._limit(c), "teleop", "manuel mod"
        c = self._fresh("dock", t, self.cfg.timeout)
        if c is not None:
            return c, "dock", ""
        c = self._fresh("auto", t, self.cfg.timeout)
        if c is None:
            return ZERO, "none", ""
        lock = self.auto_lock(t)
        if lock:
            return ZERO, "none", f"otonom kilitli: {lock}"
        return c, "auto", ""

    def _limit(self, c: Cmd) -> Cmd:
        vx, vy, wz = c
        v = hypot(vx, vy)
        m = self.cfg.teleop_max_linear
        if v > m:
            vx, vy = vx * m / v, vy * m / v
        a = self.cfg.teleop_max_angular
        return vx, vy, max(-a, min(a, wz))

    def autonomy_blocked(self, t: float) -> Optional[str]:
        """Gorev katmani icin: otonom surus su an neden yapilamaz (yoksa None)."""
        if self.estop:
            return "acil durdurma"
        if self.manual:
            return "manuel mod"
        return self.auto_lock(t)
