"""Saha bolgeleri (ROS'suz, birim testli): yasak bolge maskesi, bolgeye gore hiz, gecici engeller.

Zones dosyasi (saha paketinde, ornek movera_site_mixed/config/mixed_site_zones.yaml):

  keepout:                         # Nav2 KeepoutFilter maskesine yazilir (robot giremez)
    - name: yaya toplanma alani
      rect: [x0, y0, x1, y1]       # ya da polygon: [[x, y], ...]
  speed:                           # robot merkezi bu bolgedeyse hiz yuzdesi (en dusugu gecerli)
    - name: depo ici
      rect: [0, -9, 18, 9]
      percent: 60

Gecici engeller (blocked): takilma tespitinde (stuck_monitor) robotun onune konan daireler.
ttl dolunca kendiliginden kalkar; boylece engel kaldirilinca yol yeniden acilir.
"""

import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import numpy as np
from scipy.ndimage import distance_transform_edt

Point = Tuple[float, float]


def as_polygon(z: dict) -> List[Point]:
    if "polygon" in z:
        return [(float(x), float(y)) for x, y in z["polygon"]]
    x0, y0, x1, y1 = (float(v) for v in z["rect"])
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def points_in_polygon(xs, ys, poly: Sequence[Point]):
    """Vektorize isin atma (cift-tek kurali). xs, ys ayni bicimde diziler."""
    xs, ys = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
    inside = np.zeros(xs.shape, dtype=bool)
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        cond = (y1 > ys) != (y2 > ys)
        with np.errstate(divide="ignore", invalid="ignore"):
            xc = (x2 - x1) * (ys - y1) / (y2 - y1) + x1
        inside ^= cond & (xs < xc)
    return inside


def oriented_rect(x: float, y: float, yaw: float, half: Point, offset: Point = (0.0, 0.0)) -> List[Point]:
    """Yonlu dikdortgenin koseleri. half: yari boy / en; offset: merkezin robot cercevesindeki kaymasi."""
    c, s = math.cos(yaw), math.sin(yaw)
    pts = [(offset[0] + sx * half[0], offset[1] + sy * half[1]) for sx, sy in ((1, 1), (-1, 1), (-1, -1), (1, -1))]
    return [(x + c * px - s * py, y + s * px + c * py) for px, py in pts]


def _segments_cross(p, q, a, b) -> bool:
    def side(u, v, w):
        return (v[0] - u[0]) * (w[1] - u[1]) - (v[1] - u[1]) * (w[0] - u[0])
    return side(p, q, a) * side(p, q, b) < 0 and side(a, b, p) * side(a, b, q) < 0


def polygons_overlap(a: Sequence[Point], b: Sequence[Point]) -> bool:
    """Iki cokgenin alanlari kesisiyor mu (icbukey olabilir): kenarlar kesisir ya da biri digerinin
    icindedir. Kose noktalarina bakmak yetmez: ince bir bolge iki kose arasindan gecebilir."""
    n, m = len(a), len(b)
    if any(_segments_cross(a[i], a[(i + 1) % n], b[j], b[(j + 1) % m]) for i in range(n) for j in range(m)):
        return True
    ca = [(sum(p[0] for p in a) / n, sum(p[1] for p in a) / n), *a]       # merkez: cakisik cokgenler
    return bool(points_in_polygon([p[0] for p in ca], [p[1] for p in ca], b).any()
                or points_in_polygon([p[0] for p in b], [p[1] for p in b], a).any())


def swept_poses(p0, p1, step: float = 0.05, yaw_step: float = 0.035, max_jump: float = 1.0):
    """p0'dan p1'e (x, y, yaw) ara pozlar (p1 dahil, p0 haric): iki kayit arasinda, donerken supurulen
    alan da denetlensin. max_jump'tan (m) uzun sicrama (robot isinlandi) ara deger almaz."""
    d = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    dyaw = math.atan2(math.sin(p1[2] - p0[2]), math.cos(p1[2] - p0[2]))
    n = 1 if d > max_jump else max(1, math.ceil(d / step), math.ceil(abs(dyaw) / yaw_step))
    return [(p0[0] + (p1[0] - p0[0]) * k / n, p0[1] + (p1[1] - p0[1]) * k / n, p0[2] + dyaw * k / n)
            for k in range(1, n)] + [tuple(p1)]


@dataclass
class Shape:
    """Robotun izdusumu: govde + (yukluyse) yuk. Yari olculer ve yukun merkez kaymasi, m."""
    body: Point
    load: Point
    load_offset: Point = (0.0, 0.0)

    def polygons(self, pose, loaded: bool) -> List[List[Point]]:
        out = [oriented_rect(*pose, self.body)]
        if loaded:
            out.append(oriented_rect(*pose, self.load, self.load_offset))
        return out


@dataclass
class Grid:
    width: int
    height: int
    resolution: float
    origin: Point

    def centers(self):
        i = np.arange(self.width)
        j = np.arange(self.height)
        gx, gy = np.meshgrid(self.origin[0] + (i + 0.5) * self.resolution,
                             self.origin[1] + (j + 0.5) * self.resolution)
        return gx, gy      # satir = y (OccupancyGrid sirasi)


@dataclass
class Blocked:
    x: float
    y: float
    radius: float
    expires: float


@dataclass
class ZoneMap:
    keepout: List[Tuple[str, List[Point]]] = field(default_factory=list)
    speed: List[Tuple[str, List[Point], float]] = field(default_factory=list)
    blocked: List[Blocked] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: Optional[dict]):
        d = d or {}
        keep = [(z.get("name", f"keepout_{i}"), as_polygon(z)) for i, z in enumerate(d.get("keepout") or [])]
        speed = []
        for i, z in enumerate(d.get("speed") or []):
            p = float(z["percent"])
            if not 0.0 < p <= 100.0:
                raise ValueError(f"hiz bolgesi {z.get('name', i)}: percent 0-100 araliginda olmali, gelen {p}")
            speed.append((z.get("name", f"speed_{i}"), as_polygon(z), p))
        return cls(keep, speed)

    # ------------------------------------------------------------------ gecici engeller
    def add_blocked(self, t: float, x: float, y: float, radius: float, ttl: float, merge: float = 0.3):
        """Yeni gecici engel; merkezi merge'den yakin bir tane varsa onu gunceller (yeni yaricap ve
        sure). Kaymis merkezler ayri daire olur: engel farkli bir yonde de olabilir."""
        for b in self.blocked:
            if np.hypot(b.x - x, b.y - y) < merge:
                b.x, b.y = x, y
                b.radius = max(b.radius, radius)
                b.expires = max(b.expires, t + ttl)
                return False
        self.blocked.append(Blocked(x, y, radius, t + ttl))
        return True

    def expire(self, t: float) -> bool:
        """Suresi dolanlari sil; degisiklik olduysa True."""
        n = len(self.blocked)
        self.blocked = [b for b in self.blocked if b.expires > t]
        return len(self.blocked) != n

    # ------------------------------------------------------------------ cikti
    def keepout_mask(self, grid: Grid, margin: float = 0.0) -> np.ndarray:
        """int8 dizi (satir = y): 100 yasak, 0 serbest.

        margin: bolgeler bu kadar genisletilir. Nav2 filtreleri sisirme katmanindan sonra
        uygulanir ve planlayici robot merkezine gore calisir; margin >= govde yari genisligi
        verilmezse govde yasak bolgeye tasar. Gecici engeller genisletilmez: yaricaplari zaten
        takilan robotun onune gore secilir (robot merkezi maskenin disinda kalmali)."""
        gx, gy = grid.centers()
        mask = np.zeros(gx.shape, dtype=bool)
        for _, poly in self.keepout:
            mask |= points_in_polygon(gx, gy, poly)
        if margin > 0.0 and mask.any():
            mask = distance_transform_edt(~mask) * grid.resolution <= margin
        for b in self.blocked:
            mask |= np.hypot(gx - b.x, gy - b.y) <= b.radius
        return np.where(mask, 100, 0).astype(np.int8)

    def speed_at(self, x: float, y: float) -> Tuple[float, Optional[str]]:
        """(yuzde, bolge adi). Bolge disi: (100, None). Ust uste binen bolgelerde en dusugu."""
        best, name = 100.0, None
        for n, poly, p in self.speed:
            if points_in_polygon([x], [y], poly)[0] and p < best:
                best, name = p, n
        return best, name

    def intrusion(self, pose, shape: Shape, loaded: bool) -> Optional[str]:
        """Izdusumu (govde / yuk) pose'dayken kesisen ilk yasak bolgenin adi."""
        polys = shape.polygons(pose, loaded)
        return next((n for n, z in self.keepout if any(polygons_overlap(p, z) for p in polys)), None)

    def in_keepout(self, x: float, y: float) -> Optional[str]:
        for n, poly in self.keepout:
            if points_in_polygon([x], [y], poly)[0]:
                return n
        return None


def combine_percent(*limits: float) -> float:
    """Nav2 SpeedLimit yuzdeleri: 0 ya da >= 100 'sinir yok' demek. En kucuk gercek sinir; yoksa 0."""
    real = [v for v in limits if v and 0.0 < v < 100.0]
    return min(real) if real else 0.0
