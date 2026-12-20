"""Holonomik (mecanum) rota takibi - ROS bagimsiz, birim testli.

Harita cikarirken robotu bir operatorun elle surmesi yerine sabit bir rota kullanilir:
tekrarlanabilir, ayni rotayla farkli SLAM ayarlari karsilastirilabilir.

Rota noktalari [x, y, mod]. Mod, bir onceki noktadan bu noktaya giden parca icindir:
  "path"   robot gidis yonune bakar (once yerinde doner, sonra ilerler)
  sayi     robot o yonde (rad) sabit durur: mecanum ile yana / geri / capraz gider

Kontrol: ileri bakis noktasina dogru dunya cercevesinde hiz vektoru, govde cercevesine
cevrilir. Yon hatasi buyukken robot ilerlemez, once doner (dar koridorda koseyi supurmesin).
Koseye ve sona yaklasirken hiz duser. Ivme sinirlari RateLimiter ile uygulanir.
"""

import math
from dataclasses import dataclass


def wrap(a):
    return math.atan2(math.sin(a), math.cos(a))


@dataclass
class FollowerConfig:
    speed: float = 0.6              # m/s duz parcada
    min_speed: float = 0.12
    lookahead: float = 0.8          # m
    goal_tol: float = 0.05          # m (parca sonu)
    yaw_tol: float = 0.04           # rad (sabit yonlu parcada)
    turn_in_place: float = 0.15     # rad; yon hatasi bundan buyukse ilerlemeden don
    k_yaw: float = 1.5
    max_wz: float = 0.5
    k_lat: float = 1.2              # yanal hata duzeltme kazanci (1/s)
    slow_radius: float = 1.5        # parca sonuna bu kadar kala yavasla


class RouteFollower:

    def __init__(self, waypoints, cfg: FollowerConfig = FollowerConfig()):
        if len(waypoints) < 2:
            raise ValueError("rota en az iki nokta olmali")
        self.wp = [(float(x), float(y), m if isinstance(m, str) else float(m)) for x, y, m in waypoints]
        for _, _, m in self.wp:
            if isinstance(m, str) and m != "path":
                raise ValueError(f"bilinmeyen mod: {m}")
        self.cfg = cfg
        self.i = 1                      # hedef nokta indeksi (parca i-1 -> i)
        self.done = False

    # ------------------------------------------------------------------ yardimcilar
    def segment(self, i=None):
        i = self.i if i is None else i
        (x0, y0, _), (x1, y1, mode) = self.wp[i - 1], self.wp[i]
        return x0, y0, x1, y1, mode

    def heading_target(self, i=None):
        x0, y0, x1, y1, mode = self.segment(i)
        return math.atan2(y1 - y0, x1 - x0) if mode == "path" else mode

    @property
    def progress(self):
        return (self.i - 1) / (len(self.wp) - 1)

    # ------------------------------------------------------------------ kontrol
    def update(self, x, y, yaw):
        """Pozdan govde hiz komutu (vx, vy, wz). Rota bitince (0, 0, 0) ve done=True."""
        c = self.cfg
        if self.done:
            return 0.0, 0.0, 0.0
        x0, y0, x1, y1, mode = self.segment()
        L = math.hypot(x1 - x0, y1 - y0)
        tx, ty = ((x1 - x0) / L, (y1 - y0) / L) if L > 1e-9 else (1.0, 0.0)
        # parca uzerindeki ilerleme ve yanal hata
        s = (x - x0) * tx + (y - y0) * ty
        lat = -(x - x0) * ty + (y - y0) * tx
        remaining = L - s
        yaw_t = self.heading_target()
        e_yaw = wrap(yaw_t - yaw)

        if remaining <= c.goal_tol or L < 1e-9:
            if abs(e_yaw) > c.yaw_tol and mode != "path":
                return 0.0, 0.0, self._wz(e_yaw)
            return self._advance(x, y, yaw)

        if abs(e_yaw) > c.turn_in_place:
            # yerinde don, bu sirada yanal hatayi kucuk hizla duzelt
            vx_w, vy_w = self._lateral(-lat, tx, ty, 0.1)
            return (*self._to_body(vx_w, vy_w, yaw), self._wz(e_yaw))

        v = c.speed
        v = min(v, max(c.min_speed, c.speed * remaining / c.slow_radius))
        # yon hatasi arttikca yavasla
        v *= max(0.2, 1.0 - abs(e_yaw) / c.turn_in_place * 0.8)
        # ileri bakis: parca uzerinde s + lookahead (sona kadar)
        la = min(L, max(0.0, s) + c.lookahead)
        px, py = x0 + tx * la, y0 + ty * la
        dx, dy = px - x, py - y
        d = math.hypot(dx, dy)
        vx_w, vy_w = (dx / d * v, dy / d * v) if d > 1e-9 else (0.0, 0.0)
        vx_w, vy_w = self._lateral(-lat, tx, ty, 0.0, vx_w, vy_w)
        return (*self._to_body(vx_w, vy_w, yaw), self._wz(e_yaw))

    def _advance(self, x, y, yaw):
        if self.i >= len(self.wp) - 1:
            self.done = True
            return 0.0, 0.0, 0.0
        self.i += 1
        return self.update(x, y, yaw)

    def _lateral(self, err, tx, ty, cap, vx=0.0, vy=0.0):
        """Yola dik duzeltme hizi ekle (err: yola gore isaretli mesafe)."""
        k = self.cfg.k_lat * err
        if cap:
            k = max(-cap, min(cap, k))
        return vx - ty * k, vy + tx * k

    def _wz(self, e):
        return max(-self.cfg.max_wz, min(self.cfg.max_wz, self.cfg.k_yaw * e))

    @staticmethod
    def _to_body(vx_w, vy_w, yaw):
        c, s = math.cos(yaw), math.sin(yaw)
        return c * vx_w + s * vy_w, -s * vx_w + c * vy_w


class RateLimiter:
    """Hiz komutunu ivme sinirlariyla yumusatir (vx, vy, wz ayri)."""

    def __init__(self, acc=(0.5, 0.4, 0.6)):
        self.acc = acc
        self.prev = (0.0, 0.0, 0.0)

    def __call__(self, cmd, dt):
        out = []
        for p, v, a in zip(self.prev, cmd, self.acc):
            step = a * max(dt, 0.0)
            out.append(p + max(-step, min(step, v - p)))
        self.prev = tuple(out)
        return self.prev


def simulate(follower, start, dt=0.05, max_time=2000.0, limiter=None):
    """Kusursuz holonomik robotla rotayi kos (test ve on izleme icin). Iz listesi doner."""
    x, y, yaw = start
    trace = [(0.0, x, y, yaw)]
    t = 0.0
    while not follower.done and t < max_time:
        cmd = follower.update(x, y, yaw)
        vx, vy, wz = limiter(cmd, dt) if limiter else cmd
        c, s = math.cos(yaw), math.sin(yaw)
        x += (c * vx - s * vy) * dt
        y += (s * vx + c * vy) * dt
        yaw = wrap(yaw + wz * dt)
        t += dt
        trace.append((t, x, y, yaw))
    return trace


def map_origin(route):
    """'map' cercevesinin dunyadaki pozu. SLAM haritasinda robotun basladigi poz (home);
    dunyaya bagli (GNSS datumlu) uretilmis haritada route.yaml 'map_origin' ile verilir."""
    return tuple(route.get("map_origin", route["home"]))


def world_to_frame(pose, origin):
    """Dunya pozunu (x, y, yaw), dunyada 'origin' pozunda acilan cerceveye tasir
    (or. SLAM 'map' cercevesi = robotun harita cikarmaya basladigi poz)."""
    ox, oy, oyaw = origin
    x, y, yaw = pose
    c, s = math.cos(oyaw), math.sin(oyaw)
    dx, dy = x - ox, y - oy
    return c * dx + s * dy, -s * dx + c * dy, wrap(yaw - oyaw)


def stations_to_frame(stations, origin, nd=4):
    """Istasyon duzenini ({ad: {x, y, yaw, ...}}, dunya cercevesi) 'origin' cercevesine tasir.

    Filo ve robot pozlari 'map' cercevesinde konusur. SLAM haritasinda 'map' = robotun harita
    cikarmaya basladigi poz oldugundan dunya cercevesinde yazilmis saha duzeni once buraya
    cevrilir. x, y, yaw disindaki alanlar (type, load ...) aynen korunur; girdi degismez.
    """
    out = {}
    for name, st in stations.items():
        x, y, yaw = world_to_frame((float(st["x"]), float(st["y"]), float(st.get("yaw", 0.0))), origin)
        out[name] = {**st, "x": round(x, nd), "y": round(y, nd), "yaw": round(yaw, nd)}
    return out
