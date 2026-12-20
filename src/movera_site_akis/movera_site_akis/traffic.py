"""Akis fabrikasi servis araclari: cift yonlu, robot oncelikli ray hareketi (ROS'tan bagimsiz cekirdek).

Her arac bir prizmatik eklem uzerinde a -> b hattinda gidip gelir; s hat uzerindeki konumdur (0..L).
Robot hatta GIRIS mesafesinden fazla yaklasirsa arac yeni sefere cikmaz, gecisteyse robotun
izdusumunden uzak taraftaki cebe cekilir; robot CIKIS mesafesinden uzaklasinca serbest kalir.
"""

import json
import math

ENTER = 7.5     # m, robot merkezi ile hattin en yakin noktasi: bu mesafede arac yol verir
RELEASE = 8.5   # m, serbest birakma mesafesi (esikte dur-kalk olmasin)
GUARD = 3.12    # m, robota bundan fazla yaklastiran adim atilmaz
ACCEL = 1.2     # m/s^2


def load_lanes(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Shuttle:
    def __init__(self, cfg):
        self.cfg = cfg
        self.x, self.y = cfg["a"]
        dx, dy = cfg["b"][0] - self.x, cfg["b"][1] - self.y
        self.length = math.hypot(dx, dy)
        self.ux, self.uy = dx / self.length, dy / self.length
        self.s = self.v = 0.0
        self.target = self.length
        self.wait = cfg["delay"]
        self.free = True

    def xy(self):
        return self.x + self.ux * self.s, self.y + self.uy * self.s

    def step(self, dt, robot=None):
        """dt saniye ilerlet; robot = (x, y) dunya konumu ya da None. Yeni s'i dondurur."""
        if dt <= 0 or not math.isfinite(dt):
            return self.s
        dt = min(dt, 0.10)
        L = self.length
        if robot is not None:
            dx, dy = robot[0] - self.x, robot[1] - self.y
            p = dx * self.ux + dy * self.uy
            q = abs(dx * self.uy - dy * self.ux)
            near = math.hypot(q, p - max(0.0, min(L, p)))
            if self.free and near <= ENTER:
                self.free = False
                self.wait = 0.0
                if self.s < 0.02 or self.s > L - 0.02:
                    self.target = 0.0 if self.s < 0.02 else L   # uctaysa o cepte kal
                else:
                    self.target = L if self.s >= p else 0.0      # robottan uzak cebe cekil
            elif not self.free and near > RELEASE:
                self.free = True
                self.wait = 0.6 if abs(self.target - self.s) < 0.02 else 0.0
        if abs(self.target - self.s) < 1e-5:
            self.v = 0.0
            if not self.free:
                return self.s
            self.target = L - self.target
        if self.wait > 0:
            self.wait -= dt
            return self.s
        gap = self.target - self.s
        speed = math.copysign(min(self.cfg["speed"], math.sqrt(2 * ACCEL * abs(gap))), gap)
        self.v += max(-ACCEL * dt, min(ACCEL * dt, speed - self.v))
        cand = max(0.0, min(L, self.s + self.v * dt))
        if robot is not None and math.hypot(q, p - cand) < GUARD and abs(p - cand) < abs(p - self.s):
            self.v = 0.0
            return self.s
        if (self.target - cand) * gap <= 0.0 or abs(self.target - cand) < 1e-5:
            cand = self.target
            self.v = 0.0
            self.wait = self.cfg["wait"]
        self.s = cand
        return self.s
