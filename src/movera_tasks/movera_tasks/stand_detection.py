"""Yuk sehpasini 2D LiDAR ile bulma (ROS'tan bagimsiz, birim testli).

Sehpa dort kare ayak uzerinde durur; LiDAR duzlemi (0.24 m) ayaklari keser, tablanin altindan
gecer. Taramada sehpa, dikdortgenin koselerinde dort kucuk kume olarak gorunur. Dedektor:

  1. Noktalari (robot govde cercevesinde, aci sirasiyla) mesafe atlamasina gore kumeler.
  2. Ayak boyunda (kucuk) kumeleri aday sayar. Aday merkezi = kume ortalamasi, LiDAR'a bakan
     yuzeyden ayagin icine dogru yarim ayak kaydirilmis.
  3. Her aday cifti, aralarindaki mesafe sehpanin bir kenarina ya da kosegenine uyuyorsa bir
     sehpa pozu onerir. Oneriyi destekleyen ayak sayisi (inlier) sayilir.
  4. En cok ayakla desteklenen poz, o ayaklara ait tum tarama noktalarina "nokta - kare yuzey"
     uzakligi en kucuk olacak sekilde inceltilir (robust en kucuk kareler). Boylece ayak
     merkezi tahmininin yanliligi sonuca tasinmaz.
  5. Dikdortgen 180 derece simetriktir; yon, beklenen yone (ya da robottan sehpaya bakisa)
     en yakin olacak sekilde secilir.
  6. Ic aciklikta (arabanin girecegi yerde) nokta varsa sayilir: dolu sehpanin altina girilmez.

Cerceveler: tum girdiler ve cikti ayni 2D cercevededir (genelde base_footprint).
"""

import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import numpy as np

try:  # scipy varsa robust inceltme; yoksa Gauss-Newton yedegi
    from scipy.optimize import least_squares
except ImportError:  # pragma: no cover
    least_squares = None


def wrap(a):
    return math.atan2(math.sin(a), math.cos(a))


@dataclass
class StandGeometry:
    """Ayak merkezleri arasi mesafeler ve ayak kesiti (m)."""
    leg_dx: float = 2.70        # sehpanin x ekseni boyunca (arabanin girdigi yon)
    leg_dy: float = 1.90
    leg_size: float = 0.10

    @classmethod
    def from_cart_config(cls, cfg):
        """movera_cart.yaml (body + stand) sozlugunden."""
        b, s = cfg["body"], cfg["stand"]
        leg = float(s["leg_size"])
        in_x = float(b["length"]) + 2 * float(s["gap_x"])
        in_y = float(b["width"]) + 2 * float(s["gap_y"])
        return cls(leg_dx=in_x + leg, leg_dy=in_y + leg, leg_size=leg)

    def legs(self) -> np.ndarray:
        """Ayak merkezleri, sehpa cercevesinde: on-sol, on-sag, arka-sol, arka-sag."""
        hx, hy = self.leg_dx / 2, self.leg_dy / 2
        return np.array([[hx, hy], [hx, -hy], [-hx, hy], [-hx, -hy]])

    @property
    def inner_half(self) -> Tuple[float, float]:
        """Ic acikligin yari olculeri (ayaklarin ic yuzleri arasi)."""
        return (self.leg_dx - self.leg_size) / 2, (self.leg_dy - self.leg_size) / 2

    @property
    def outer_half(self) -> Tuple[float, float]:
        return (self.leg_dx + self.leg_size) / 2, (self.leg_dy + self.leg_size) / 2


@dataclass
class DetectorParams:
    cluster_gap: float = 0.08          # ardisik noktalar bu kadar uzaksa yeni kume (m)
    max_leg_extent: float = 0.25       # aday kumenin en buyuk boyutu (m)
    min_leg_points: int = 2
    pair_tolerance: float = 0.08       # aday cift mesafesi ile model mesafesi farki (m)
    assoc_tolerance: float = 0.12      # oneriye gore ayak - aday eslesme mesafesi (m)
    search_radius: float = 1.0         # beklenen poz verildiyse merkez bu kadar uzakta olabilir (m)
    yaw_window: float = math.radians(25.0)   # beklenen yondan en fazla sapma (180 derece simetrik)
    min_legs: int = 3                  # kabul icin en az bu kadar ayak
    max_range: float = 8.0             # bu uzakliktaki noktalar kullanilmaz (m)
    inner_margin: float = 0.08         # ic aciklik kontrolunde ayaklardan bu kadar iceriden bak (m)


@dataclass
class StandDetection:
    x: float
    y: float
    yaw: float
    legs: int                          # pozu destekleyen ayak sayisi
    rms: float                         # inceltme artigi, nokta - ayak yuzeyi (m)
    obstruction: int                   # ic aciklikta kalan nokta sayisi
    leg_points: int                    # inceltmede kullanilan nokta sayisi
    leg_centers: List[Tuple[float, float]] = field(default_factory=list)  # eslesen aday merkezleri


def scan_to_points(ranges: Sequence[float], angle_min: float, angle_increment: float,
                   range_min: float = 0.0, range_max: float = float("inf")) -> np.ndarray:
    """LaserScan dizisini (N, 2) noktalara cevirir (sira: aci sirasi korunur)."""
    r = np.asarray(ranges, dtype=float)
    a = angle_min + np.arange(len(r)) * angle_increment
    ok = np.isfinite(r) & (r >= range_min) & (r <= range_max)
    return np.column_stack([r[ok] * np.cos(a[ok]), r[ok] * np.sin(a[ok])])


def cluster(points: np.ndarray, gap: float) -> List[np.ndarray]:
    """Aci sirasindaki noktalari ardisik mesafe atlamasina gore boler (360 derece sarmali)."""
    n = len(points)
    if n == 0:
        return []
    d = np.linalg.norm(np.diff(points, axis=0), axis=1)
    breaks = np.flatnonzero(d > gap) + 1
    groups = np.split(np.arange(n), breaks)
    if len(groups) > 1 and np.linalg.norm(points[-1] - points[0]) <= gap:
        groups[0] = np.concatenate([groups[-1], groups[0]])
        groups.pop()
    return groups


def _rot(yaw):
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array([[c, -s], [s, c]])


def _box_distance(p_local: np.ndarray, half: float) -> np.ndarray:
    """Noktalarin eksenlere hizali kare (yari kenar 'half') yuzeyine isaretsiz uzakligi."""
    q = np.abs(p_local) - half
    outside = np.linalg.norm(np.maximum(q, 0.0), axis=1)
    inside = np.minimum(np.max(q, axis=1), 0.0)
    return np.abs(outside + inside)


def _residuals(pose, pts, leg_idx, legs, half):
    x, y, yaw = pose
    c, s = math.cos(yaw), math.sin(yaw)
    d = pts - np.array([x, y])
    local = np.column_stack([c * d[:, 0] + s * d[:, 1], -s * d[:, 0] + c * d[:, 1]]) - legs[leg_idx]
    return _box_distance(local, half)


def _refine(pose0, pts, legs, half):
    """Noktalari en yakin ayaga atayip kare yuzeyine uzakligi en kucukler."""
    pose = np.array(pose0, dtype=float)
    for _ in range(3):  # atama -> inceltme, birkac tur
        R = _rot(pose[2])
        model = legs @ R.T + pose[:2]
        idx = np.argmin(np.linalg.norm(pts[:, None, :] - model[None, :, :], axis=2), axis=1)
        if least_squares is not None:
            res = least_squares(_residuals, pose, args=(pts, idx, legs, half), loss="soft_l1",
                                f_scale=0.01, x_scale=[0.05, 0.05, 0.02])
            pose = res.x
        else:  # pragma: no cover
            break
    r = _residuals(pose, pts, idx, legs, half)
    return pose, float(np.sqrt(np.mean(r ** 2))) if len(r) else float("inf")


def _fold_yaw(yaw, ref):
    """Dikdortgen 180 derece simetrik: ref'e en yakin esdegeri."""
    a = wrap(yaw)
    b = wrap(yaw + math.pi)
    return a if abs(wrap(a - ref)) <= abs(wrap(b - ref)) else b


def detect_stand(points: np.ndarray, geom: StandGeometry, params: DetectorParams = DetectorParams(),
                 prior: Optional[Tuple[float, float, float]] = None,
                 viewpoint: Tuple[float, float] = (0.0, 0.0)) -> Optional[StandDetection]:
    """Taramadaki sehpayi bulur. points: (N, 2), aci sirasinda; prior: beklenen (x, y, yaw)."""
    pts = np.asarray(points, dtype=float).reshape(-1, 2)
    vp = np.asarray(viewpoint, dtype=float)
    if len(pts) == 0:
        return None
    pts = pts[np.linalg.norm(pts - vp, axis=1) <= params.max_range]
    if prior is not None:
        reach = math.hypot(*geom.outer_half) + params.search_radius
        pts = pts[np.linalg.norm(pts - np.array(prior[:2]), axis=1) <= reach]
    if len(pts) < params.min_leg_points * params.min_legs:
        return None

    # 1-2) kumeler ve ayak adaylari
    groups = cluster(pts, params.cluster_gap)
    cand, cand_pts = [], []
    for g in groups:
        if len(g) < params.min_leg_points:
            continue
        q = pts[g]
        if np.linalg.norm(q.max(axis=0) - q.min(axis=0)) > params.max_leg_extent:
            continue
        c = q.mean(axis=0)
        ray = c - vp
        n = np.linalg.norm(ray)
        if n > 1e-6:
            c = c + ray / n * geom.leg_size * 0.5
        cand.append(c)
        cand_pts.append(g)
    if len(cand) < 2:
        return None
    cand = np.array(cand)

    # 3) cift -> poz onerileri
    legs = geom.legs()
    model_pairs = [(a, b, float(np.linalg.norm(legs[a] - legs[b]))) for a in range(4) for b in range(4) if a != b]
    ref_yaw = prior[2] if prior is not None else None
    best = None
    for i in range(len(cand)):
        for j in range(i + 1, len(cand)):
            dij = cand[j] - cand[i]
            dist = float(np.linalg.norm(dij))
            for a, b, dm in model_pairs:
                if abs(dist - dm) > params.pair_tolerance:
                    continue
                dm_vec = legs[b] - legs[a]
                yaw = math.atan2(dij[1], dij[0]) - math.atan2(dm_vec[1], dm_vec[0])
                R = _rot(yaw)
                t = cand[i] - R @ legs[a]
                if prior is not None:
                    if math.hypot(t[0] - prior[0], t[1] - prior[1]) > params.search_radius:
                        continue
                    if abs(wrap(_fold_yaw(yaw, prior[2]) - prior[2])) > params.yaw_window:
                        continue
                model = legs @ R.T + t
                dd = np.linalg.norm(model[:, None, :] - cand[None, :, :], axis=2)   # (4, ncand)
                match = dd.min(axis=1) <= params.assoc_tolerance
                score = int(match.sum())
                err = float(dd.min(axis=1)[match].mean()) if score else float("inf")
                key = (score, -err)
                if best is None or key > best[0]:
                    best = (key, (t[0], t[1], yaw), np.argmin(dd, axis=1)[match])
    if best is None or best[0][0] < params.min_legs:
        return None

    # 4) inceltme
    (score, _), pose0, used = best
    used = sorted(set(int(k) for k in used))
    leg_pts = pts[np.concatenate([cand_pts[k] for k in used])]
    pose, rms = _refine(pose0, leg_pts, legs, geom.leg_size / 2)

    # 5) yon secimi
    if ref_yaw is None:
        ref_yaw = math.atan2(pose[1] - vp[1], pose[0] - vp[0])
    yaw = _fold_yaw(pose[2], ref_yaw)

    # 6) ic aciklik bos mu
    hx, hy = geom.inner_half
    hx, hy = hx - params.inner_margin, hy - params.inner_margin
    R = _rot(yaw)
    local = (pts - pose[:2]) @ R
    inside = int(np.sum((np.abs(local[:, 0]) < hx) & (np.abs(local[:, 1]) < hy)))

    return StandDetection(x=float(pose[0]), y=float(pose[1]), yaw=float(yaw), legs=score, rms=rms,
                          obstruction=inside, leg_points=len(leg_pts),
                          leg_centers=[(float(cand[k][0]), float(cand[k][1])) for k in used])
