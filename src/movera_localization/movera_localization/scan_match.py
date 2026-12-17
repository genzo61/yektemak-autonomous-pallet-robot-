"""Tarama - harita eslesmesi: konum dogrulama ve yeniden konumlama cekirdegi (ROS'suz, numpy).

Konum tahmini dogruysa LiDAR uc noktalarinin cogu haritadaki dolu hucrelerin hemen yanina duser.
Robot kacirildiginda (itildi, kaldirilip baska yere kondu, tekerlek kaydi) ya da AMCL yanlis
tepeye yakinsadiginda bu oran duser; AMCL kovaryansi ise cogu zaman kucuk kalir. Bu yuzden
konumun saglik gostergesi olarak kovaryans degil eslesme orani kullanilir.

  LikelihoodField  haritadan "en yakin dolu hucreye uzaklik" alani (bir kez hesaplanir)
  scan_points      LaserScan araliklarini robot (base) cercevesinde noktalara cevirir
  score / scores   bir ya da cok sayida pozun eslesme orani (0..1), vektorize
  relocalize       once onsel pozun cevresinde, olmazsa tum serbest alanda kaba -> ince arama
  HealthTracker    skor gecmisinden OK / DEGRADED / LOST / UNKNOWN karari (zaman histerezisli)

Gercek zaman kaygisi: 90 nokta x 36 yon x ~5000 konum ~ 16 M bakis, numpy ile < 1 s.
"""

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import numpy as np
from scipy.ndimage import distance_transform_edt

OK, DEGRADED, LOST, UNKNOWN = "OK", "DEGRADED", "LOST", "UNKNOWN"


class LikelihoodField:
    """occupancy: 2D int dizisi (satir = y, OccupancyGrid sirasi), 100 dolu, 0 bos, -1 bilinmiyor."""

    def __init__(self, occupancy, resolution: float, origin: Tuple[float, float], max_dist: float = 1.0,
                 occupied_threshold: int = 65):
        occ = np.asarray(occupancy)
        self.res = float(resolution)
        self.ox, self.oy = float(origin[0]), float(origin[1])
        self.h, self.w = occ.shape
        occupied = occ >= occupied_threshold
        if occupied.any():
            dist = distance_transform_edt(~occupied) * self.res
        else:
            dist = np.full(occ.shape, max_dist)
        self.dist = np.minimum(dist, max_dist).astype(np.float32)
        self.max_dist = float(max_dist)
        self.free = (occ >= 0) & (occ < 25)
        # serbest ve duvardan en az bu kadar uzak hucreler (robotun durabilecegi yerler)
        self.clearance = dist.astype(np.float32) if occupied.any() else np.full(occ.shape, 1e3, np.float32)

    def lookup(self, xs, ys):
        """Dunya koordinatlarindaki noktalar icin en yakin dolu hucreye uzaklik (harita disi: max)."""
        i = np.floor((np.asarray(xs) - self.ox) / self.res).astype(np.int64)
        j = np.floor((np.asarray(ys) - self.oy) / self.res).astype(np.int64)
        inside = (i >= 0) & (i < self.w) & (j >= 0) & (j < self.h)
        out = np.full(i.shape, self.max_dist, dtype=np.float32)
        out[inside] = self.dist[j[inside], i[inside]]
        return out

    def standable(self, min_clearance: float):
        """(x, y) merkezleri: bilinen-bos ve duvardan min_clearance uzak hucreler."""
        mask = self.free & (self.clearance >= min_clearance)
        j, i = np.nonzero(mask)
        return np.stack([self.ox + (i + 0.5) * self.res, self.oy + (j + 0.5) * self.res], axis=1)


def scan_points(ranges: Sequence[float], angle_min: float, angle_increment: float, range_min: float,
                range_max: float, sensor_pose=(0.0, 0.0, 0.0), max_points: int = 120):
    """Gecerli uc noktalar (range_max'a degmeyenler), sensor_pose ile base cercevesine tasinmis.
    Esit aralikla max_points'e seyreltilir. Nx2 dizi."""
    r = np.asarray(ranges, dtype=np.float64)
    a = angle_min + np.arange(len(r)) * angle_increment
    ok = np.isfinite(r) & (r > range_min) & (r < range_max * 0.98)
    r, a = r[ok], a[ok]
    if len(r) > max_points:
        idx = np.linspace(0, len(r) - 1, max_points).round().astype(int)
        r, a = r[idx], a[idx]
    sx, sy, syaw = sensor_pose
    px, py = r * np.cos(a + syaw) + sx, r * np.sin(a + syaw) + sy
    return np.stack([px, py], axis=1)


def scores(field_: LikelihoodField, points, poses, tolerance: float = 0.15):
    """poses: Mx3 (x, y, yaw). Her poz icin uc noktalarin haritaya tolerance icinde dusme orani."""
    pts = np.asarray(points, dtype=np.float64)
    P = np.atleast_2d(np.asarray(poses, dtype=np.float64))
    if len(pts) == 0:
        return np.zeros(len(P))
    c, s = np.cos(P[:, 2])[:, None], np.sin(P[:, 2])[:, None]
    wx = P[:, 0:1] + c * pts[None, :, 0] - s * pts[None, :, 1]
    wy = P[:, 1:2] + s * pts[None, :, 0] + c * pts[None, :, 1]
    d = field_.lookup(wx, wy)
    return (d <= tolerance).mean(axis=1)


def score(field_: LikelihoodField, points, pose, tolerance: float = 0.15) -> float:
    return float(scores(field_, points, [pose], tolerance)[0])


@dataclass
class RelocResult:
    ok: bool
    pose: Tuple[float, float, float]
    score: float
    second: float          # ilk adaydan uzak (ayri) en iyi ikinci adayin skoru
    reason: str
    searched: int


def _wrap(a):
    return (a + np.pi) % (2.0 * np.pi) - np.pi


def _refine(field_, pts, pose, tolerance, steps=((0.20, 0.10), (0.08, 0.04), (0.03, 0.015))):
    """Kucuk yerel izgaralarla iyilestirme: (konum adimi, yon adimi) dizisi, her biri +-2 adim."""
    best = np.asarray(pose, dtype=np.float64)
    best_s = score(field_, pts, best, tolerance)
    for dxy, dth in steps:
        o = np.arange(-2, 3)
        gx, gy, gt = np.meshgrid(o * dxy, o * dxy, o * dth, indexing="ij")
        cand = np.stack([best[0] + gx.ravel(), best[1] + gy.ravel(), _wrap(best[2] + gt.ravel())], axis=1)
        sc = scores(field_, pts, cand, tolerance)
        k = int(np.argmax(sc))
        if sc[k] > best_s:
            best, best_s = cand[k], float(sc[k])
    return best, best_s


def relocalize(field_: LikelihoodField, points, prior=None, local_radius: float = 3.0,
               global_search: bool = True, step: float = 0.4, yaw_step: float = np.radians(10.0),
               min_clearance: float = 0.5, tolerance: float = 0.15, min_score: float = 0.75,
               min_margin: float = 0.08, distinct: float = 1.5, top_k: int = 12,
               max_points: int = 90) -> RelocResult:
    """Taramaya en uyan pozu bulur.

    1) prior verilmisse onun local_radius cevresi aranir; kabul kosulu saglanirsa biter.
    2) global_search ise tum serbest alan (duvardan min_clearance uzak) aranir.
    Kabul: skor >= min_score ve ayri (>= distinct m uzak) en iyi ikinci adaydan en az min_margin
    yuksek. Simetrik koridorlarda belirsizlik varsa ok=False: robot durur, operator konum verir.
    """
    pts = np.asarray(points, dtype=np.float64)
    if len(pts) > max_points:
        pts = pts[np.linspace(0, len(pts) - 1, max_points).round().astype(int)]
    if len(pts) < 15:
        return RelocResult(False, (0.0, 0.0, 0.0), 0.0, 0.0, "yetersiz tarama noktasi", 0)
    yaws = np.arange(-np.pi, np.pi, yaw_step)
    xy_all = field_.standable(min_clearance)
    # aday konumlari izgaraya seyrelt
    if len(xy_all):
        key = np.floor(xy_all / step).astype(np.int64)
        _, first = np.unique(key, axis=0, return_index=True)
        grid = xy_all[np.sort(first)]
    else:
        grid = np.zeros((0, 2))

    stages = []
    if prior is not None:
        near = grid[np.hypot(grid[:, 0] - prior[0], grid[:, 1] - prior[1]) <= local_radius]
        stages.append(("yerel", np.vstack([near, [prior[:2]]])))
    if global_search:
        stages.append(("global", grid))
    last = RelocResult(False, (0.0, 0.0, 0.0), 0.0, 0.0, "aday yok", 0)
    for name, xy in stages:
        if not len(xy):
            continue
        cand = np.repeat(xy, len(yaws), axis=0)
        cand = np.hstack([cand, np.tile(yaws, len(xy))[:, None]])
        sc = np.concatenate([scores(field_, pts, cand[i:i + 4000], tolerance)
                             for i in range(0, len(cand), 4000)])
        order = np.argsort(-sc)
        # birbirinden ayri top_k aday sec, her birini iyilestir
        picks: List[np.ndarray] = []
        for k in order:
            c = cand[k]
            if all(np.hypot(*(c[:2] - p[:2])) >= distinct * 0.5 for p in picks):
                picks.append(c)
            if len(picks) >= top_k:
                break
        refined = sorted((_refine(field_, pts, p, tolerance) for p in picks), key=lambda r: -r[1])
        best, best_s = refined[0]
        # genis tolerans skorun tepesini duzlestirir; pozu dar toleransla keskinlestir
        best, _ = _refine(field_, pts, best, tolerance * 0.4, steps=((0.05, 0.02), (0.02, 0.008)))
        best_s = score(field_, pts, best, tolerance)
        second = max((s for p, s in refined[1:] if np.hypot(*(p[:2] - best[:2])) >= distinct), default=0.0)
        pose = (float(best[0]), float(best[1]), float(_wrap(best[2])))
        if best_s < min_score:
            last = RelocResult(False, pose, best_s, second, f"{name}: skor dusuk ({best_s:.2f})", len(cand))
        elif best_s - second < min_margin:
            last = RelocResult(False, pose, best_s, second,
                               f"{name}: belirsiz ({best_s:.2f} / ikinci {second:.2f})", len(cand))
        else:
            return RelocResult(True, pose, best_s, second, name, len(cand))
    return last


@dataclass
class HealthConfig:
    ok_score: float = 0.55        # bunun ustu: OK
    lost_score: float = 0.35      # bunun alti lost_time boyunca: LOST
    lost_time: float = 1.5        # s
    degraded_lost_time: float = 10.0   # ok_score altinda bu kadar kalirsa da LOST (s)
    recover_time: float = 1.0     # LOST'tan cikmak icin ok_score ustunde kalma suresi (s)
    min_points: int = 30          # daha az uc nokta (acik avlu): karar verilmez, UNKNOWN
    smoothing: float = 0.5        # ustel ortalama katsayisi (yeni olcumun agirligi)


@dataclass
class HealthTracker:
    cfg: HealthConfig = field(default_factory=HealthConfig)
    state: str = UNKNOWN
    smoothed: Optional[float] = None
    low_since: Optional[float] = None
    good_since: Optional[float] = None
    weak_since: Optional[float] = None

    def update(self, t: float, score_: float, n_points: int) -> str:
        c = self.cfg
        if n_points < c.min_points:
            # acik alanda yeterli yapi yok: LOST kararini bozma, ama yeni LOST da verme
            if self.state != LOST:
                self.state = UNKNOWN
            self.low_since = None
            return self.state
        s = score_ if self.smoothed is None else (1 - c.smoothing) * self.smoothed + c.smoothing * score_
        self.smoothed = s
        if s >= c.ok_score:
            self.weak_since = None
        elif self.weak_since is None:
            self.weak_since = t
        if self.weak_since is not None and t - self.weak_since >= c.degraded_lost_time:
            # kismi eslesme (kaymis poz paralel duvarlari yine tutturur) uzun surerse kayip say
            self.state, self.good_since = LOST, None
            return self.state
        if s < c.lost_score:
            self.good_since = None
            if self.low_since is None:
                self.low_since = t
            if t - self.low_since >= c.lost_time:
                self.state = LOST
            elif self.state != LOST:
                self.state = DEGRADED
            return self.state
        self.low_since = None
        if s >= c.ok_score:
            if self.good_since is None:
                self.good_since = t
            if self.state != LOST or t - self.good_since >= c.recover_time:
                self.state = OK
        else:
            self.good_since = None
            if self.state != LOST:
                self.state = DEGRADED
        return self.state

    def reset(self, state: str = UNKNOWN):
        self.state, self.smoothed = state, None
        self.low_since = self.good_since = self.weak_since = None
