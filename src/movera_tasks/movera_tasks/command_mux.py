"""Hareket komutu secici (ROS'suz cekirdek): tekerlege tek bir yerden, kurallara gore komut gider.

Girisler (hepsi Twist benzeri (vx, vy, wz)):
  dock    gorev katmaninin dogrudan komutlari (yanasma, yukun altindan cikis, dur). Goreli
          manevralar: harita konumuna dayanmaz, konum kilidinden etkilenmez.
  auto    Nav2 (smoother -> collision_monitor) cikisi. Konum kaybinda kilitlenir.
  teleop  elle surus. Sadece manuel modda kabul edilir; komutlar surekli gelmeli (deadman),
          hiz teleop_max_linear / teleop_max_angular ile sinirli.

Kurallar (oncelik sirasiyla):
  1. Acil durdurma (estop) ya da yeniden baslatma izni bekleniyor: sifir. Bu sirada gelen komutlar
     REDDEDILIR, saklanmaz. Estop'un kaldirilmasi hareket baslatmaz: authorize_restart() ve ondan
     SONRA gelen gecerli bir komut gerekir (bkz. motion_gate). Surekli yayin yapan bir dugum
     kilidi kendiliginden asamaz.
  2. Manuel mod: sadece taze teleop komutu (sinirlanmis), yoksa sifir. Otonom girisler yok sayilir.
  3. Otonom mod: taze dock komutu varsa o; yoksa taze ve kilitsiz auto komutu; yoksa sifir.
     Konum kilidi (localization_ok False) sadece auto'yu keser.
Bir giris timeout'tan eski ise yok sayilir (bekci): ureten dugum coktuyse robot durur.

Gecersiz veri ve saat:
  * NaN / sonsuz hiz: girisin eski komutu silinir ve giris timeout boyunca arizali sayilir; o sirada
    sirasi gelen arizali giris sifir uretir (daha dusuk oncelikli komuta ya da eskisine donulmez).
  * Saat geri giderse (simulasyon sifirlandi) komutlar ve konum sagligi silinir. Gelecekten
    gelen damga (negatif yas) taze sayilmaz.
  * wall_timeout: simulasyon duraklatilinca ROS saati donar; duvar saatine gore de eskiyen komut
    devam ettirilince uygulanmaz.
  * Cikis her zaman robotun hiz limitleri (max_linear_x/y, max_angular) icindedir.
"""

from dataclasses import dataclass, field
from math import hypot, isfinite
from typing import Dict, Optional, Tuple

from movera_tasks.motion_gate import MANUAL_REASON, RestartGate

Cmd = Tuple[float, float, float]
ZERO: Cmd = (0.0, 0.0, 0.0)
SOURCES = ("dock", "auto", "teleop")


@dataclass
class MuxConfig:
    timeout: float = 0.5               # s, otonom girisler
    teleop_timeout: float = 0.3        # s, deadman
    teleop_max_linear: float = 0.4     # m/s
    teleop_max_angular: float = 0.5    # rad/s
    health_timeout: float = 2.0        # s; konum saglik mesaji bu kadar gelmezse auto kilitlenir
    require_localization: bool = True
    # Robotun hiz limitleri (movera_cart.yaml drive; launch oradan verir)
    max_linear_x: float = 1.0          # m/s
    max_linear_y: float = 0.6          # m/s
    max_angular: float = 0.6           # rad/s
    # Duvar saati bekcisi (simulasyon duraklatma / donmus ROS saati). Yavas simulasyonda (RTF 0.1)
    # 20 Hz'lik kaynak 0.5 s'de bir gelir: pay bunun cok ustunde.
    wall_timeout: float = 3.0
    health_wall_timeout: float = 15.0
    clock_tolerance: float = 0.05      # s; bundan buyuk geri gidis saat sifirlanmasi sayilir


@dataclass
class _Input:
    t: float
    cmd: Optional[Cmd]                 # None: son mesaj gecersizdi (arizali)
    wall: Optional[float] = None


@dataclass
class CommandMux:
    cfg: MuxConfig = field(default_factory=MuxConfig)
    gate: RestartGate = field(default_factory=RestartGate)
    manual: bool = False
    localization_ok: Optional[bool] = None   # None: henuz saglik mesaji yok
    localization_reason: str = "konum saglik bilgisi yok"
    health_t: float = -1e9
    health_wall: Optional[float] = None
    inputs: Dict[str, _Input] = field(default_factory=dict)
    last_t: Optional[float] = None
    clock_resets: int = 0
    rejected: Dict[str, int] = field(default_factory=lambda: {"locked": 0, "invalid": 0})

    @property
    def estop(self) -> bool:
        return self.gate.estop

    @property
    def restart_required(self) -> bool:
        return self.gate.restart_required

    # ------------------------------------------------------------------ saat
    def _sync(self, t: float) -> bool:
        """Saati izle; geri giderse bellegi temizle. False: zaman bilgisi gecersiz."""
        if not isfinite(t):
            return False
        if self.last_t is not None and t < self.last_t - self.cfg.clock_tolerance:
            self.inputs.clear()
            self._forget_health("saat sifirlandi, konum sagligi bekleniyor")
            self.clock_resets += 1
            self.last_t = t
        self.last_t = t if self.last_t is None else max(t, self.last_t)
        return True

    def _forget_health(self, reason: str):
        self.localization_ok, self.localization_reason = None, reason
        self.health_t, self.health_wall = -1e9, None

    # ------------------------------------------------------------------ girisler
    def command(self, name: str, t: float, cmd: Cmd, wall: Optional[float] = None) -> Optional[str]:
        """Komutu al. Donus: None (kabul) ya da ret nedeni ('locked' | 'invalid')."""
        if name not in SOURCES:
            raise ValueError(f"bilinmeyen giris: {name}")
        time_ok = self._sync(t)
        if self.gate.locked:
            self.rejected["locked"] += 1
            return "locked"
        try:
            values = tuple(float(v) for v in cmd)
        except (TypeError, ValueError):
            values = ()
        if not time_ok:
            self.inputs.pop(name, None)     # ne zaman geldigi bilinmiyor: eskisi de kullanilmaz
        elif len(values) == 3 and all(isfinite(v) for v in values):
            self.inputs[name] = _Input(t, values, wall)
            return None
        else:
            self.inputs[name] = _Input(t, None, wall)
        self.rejected["invalid"] += 1
        return "invalid"

    def set_health(self, t: float, motion_allowed: bool, reason: str = "", wall: Optional[float] = None):
        if not self._sync(t):
            self._forget_health("konum saglik zamani gecersiz")
            return
        self.localization_ok = motion_allowed is True
        self.localization_reason = reason
        self.health_t, self.health_wall = t, wall

    def set_estop(self, on: bool):
        self.gate.set_estop(on)
        self.inputs.clear()     # etkinken de kaldirilinca da: eski komutla hareket yok

    def authorize_restart(self) -> Tuple[bool, str]:
        """Estop kaldirildiktan sonra operatorun acik izni. Izinden once gelen komut kullanilmaz."""
        was_locked = self.gate.locked
        ok, why = self.gate.authorize()
        if was_locked:
            self.inputs.clear()
        return ok, why

    def set_manual(self, on: bool):
        if bool(on) != self.manual:
            self.inputs.clear()
        self.manual = bool(on)

    # ------------------------------------------------------------------ secim
    def _expired(self, t: float, t0: float, timeout: float, wall, wall0, wall_timeout: float) -> bool:
        age = t - t0
        if not -self.cfg.clock_tolerance <= age <= timeout:
            return True         # eski ya da gelecekten damgali
        return wall is not None and wall0 is not None and wall - wall0 > wall_timeout

    def _fresh(self, name: str, t: float, timeout: float, wall: Optional[float]) -> Optional[_Input]:
        v = self.inputs.get(name)
        if v is None or self._expired(t, v.t, timeout, wall, v.wall, self.cfg.wall_timeout):
            return None
        return v

    def auto_lock(self, t: float, wall: Optional[float] = None) -> Optional[str]:
        """auto girisini kesen neden (yoksa None)."""
        if not self.cfg.require_localization:
            return None
        if self.localization_ok is None:
            return self.localization_reason or "konum saglik bilgisi yok"
        if self._expired(t, self.health_t, self.cfg.health_timeout, wall, self.health_wall,
                         self.cfg.health_wall_timeout):
            return "konum saglik bilgisi gelmiyor"
        if not self.localization_ok:
            return self.localization_reason or "konum guvenilir degil"
        return None

    def select(self, t: float, wall: Optional[float] = None) -> Tuple[Cmd, str, str]:
        """(komut, kaynak, aciklama). kaynak: estop | restart | teleop | dock | auto | fault | none."""
        time_ok = self._sync(t)
        if self.gate.locked:
            return ZERO, "estop" if self.gate.estop else "restart", self.gate.reason
        if not time_ok:
            return ZERO, "fault", "gecersiz zaman bilgisi"
        if self.manual:
            v = self._fresh("teleop", t, self.cfg.teleop_timeout, wall)
            if v is None:
                return ZERO, "none", "manuel mod: komut yok"
            if v.cmd is None:
                return ZERO, "fault", "teleop: gecersiz hiz degeri"
            return self._clamp(self._limit(v.cmd)), "teleop", MANUAL_REASON
        v = self._fresh("dock", t, self.cfg.timeout, wall)
        if v is not None:
            if v.cmd is None:
                return ZERO, "fault", "dock: gecersiz hiz degeri"
            return self._clamp(v.cmd), "dock", ""
        v = self._fresh("auto", t, self.cfg.timeout, wall)
        if v is None:
            return ZERO, "none", ""
        if v.cmd is None:
            return ZERO, "fault", "auto: gecersiz hiz degeri"
        lock = self.auto_lock(t, wall)
        if lock:
            return ZERO, "none", f"otonom kilitli: {lock}"
        return self._clamp(v.cmd), "auto", ""

    def _limit(self, c: Cmd) -> Cmd:
        vx, vy, wz = c
        v = hypot(vx, vy)
        m = self.cfg.teleop_max_linear
        if v > m:
            vx, vy = vx * (m / v), vy * (m / v)
        a = self.cfg.teleop_max_angular
        return vx, vy, max(-a, min(a, wz))

    def _clamp(self, c: Cmd) -> Cmd:
        """Robotun hiz limitleri; oteleme yonu korunur (vektor ayni oranda kuculur)."""
        vx, vy, wz = c
        k = 1.0
        for v, m in ((vx, self.cfg.max_linear_x), (vy, self.cfg.max_linear_y)):
            if abs(v) > m:
                k = min(k, m / abs(v))
        a = self.cfg.max_angular
        return vx * k, vy * k, max(-a, min(a, wz))

    def autonomy_blocked(self, t: float, wall: Optional[float] = None) -> Optional[str]:
        """Gorev katmani icin: otonom surus su an neden yapilamaz (yoksa None)."""
        if self.gate.locked:
            return self.gate.reason
        if not self._sync(t):
            return "gecersiz zaman bilgisi"
        if self.manual:
            return MANUAL_REASON
        return self.auto_lock(t, wall)
