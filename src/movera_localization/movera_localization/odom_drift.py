"""Tekerlek odometrisi hata modeli (ROS bagimsiz, birim testli).

Simulasyonda surus eklentisi odometriyi GERCEK konumdan uretir; o zaman konumlama
testi anlamsizdir (odom hic kaymaz). Gercek bir skid/diferansiyel robotta:

  * dogrusal hiz olcek hatasi (teker capi, lastik basinci, yuk)  ~ %1-3
  * donus hizi olcek hatasi (kayma; skid'de buyuk)              ~ %2-6
  * donus hizi sapmasi (bias)                                    ~ 0.2-1 deg/s
  * beyaz gurultu

Bu model gercek govde hizlarini (v, w) alir, bozar ve odom cercevesinde entegre eder.
Sonuc: kisa vadede duzgun, uzun vadede kayan klasik odometri.
"""

import math
import random
from dataclasses import dataclass
from typing import Optional


@dataclass
class DriftConfig:
    v_scale: float = 0.02          # olculen v = gercek v * (1 + v_scale)
    w_scale: float = 0.04
    w_bias: float = 0.006          # rad/s (~0.34 deg/s)
    v_noise: float = 0.01          # m/s std
    w_noise: float = 0.01          # rad/s std


class OdomDrift:

    def __init__(self, cfg: DriftConfig = DriftConfig(), seed: Optional[int] = None):
        self.cfg = cfg
        self.rng = random.Random(seed)
        self.x = self.y = self.yaw = 0.0
        self.t = None
        self.v = self.w = 0.0

    def reset(self, x, y, yaw, t):
        self.x, self.y, self.yaw, self.t = x, y, yaw, t

    def step(self, t, v_true, w_true):
        """Gercek govde hizlari -> (x, y, yaw, v_olculen, w_olculen) odom cercevesinde."""
        c = self.cfg
        moving = abs(v_true) > 1e-3 or abs(w_true) > 1e-3
        v = v_true * (1.0 + c.v_scale) + (self.rng.gauss(0.0, c.v_noise) if moving else 0.0)
        w = w_true * (1.0 + c.w_scale) + ((c.w_bias + self.rng.gauss(0.0, c.w_noise)) if moving else 0.0)
        if self.t is not None:
            dt = max(0.0, t - self.t)
            mid = self.yaw + 0.5 * w * dt
            self.x += v * math.cos(mid) * dt
            self.y += v * math.sin(mid) * dt
            self.yaw = math.atan2(math.sin(self.yaw + w * dt), math.cos(self.yaw + w * dt))
        self.t = t
        self.v, self.w = v, w
        return self.x, self.y, self.yaw, v, w
