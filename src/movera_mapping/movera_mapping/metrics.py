"""SLAM harita ve yorunge kalite olcumleri - ROS bagimsiz, birim testli.

Gercek (ground truth) harita dunya geometrisinin LiDAR yuksekligindeki kesitidir
(saha paketinin dunya ureticisi, or. movera_site_indoor/tools/generate_warehouse.py). SLAM haritasinin 'map' cercevesi robotun baslangic pozudur;
haritayi dunyaya tasimak icin bu poz kullanilir (gercek bir sahada da robot bilinen bir
noktadan / sarj istasyonundan baslatilir).

Olculenler:
  dogruluk (precision)  SLAM'in dolu hucrelerinin en yakin gercek engele uzakligi
                         (ortalama, p95, <=5 cm / <=10 cm orani). Duvar kalinlasmasi,
                         kayma, cift duvar ("ghosting") burada gorunur.
  kapsama (recall)       robotun gordugu bos alana bakan gercek engel yuzeylerinin
                         ne kadari SLAM haritasinda 10 cm icinde var.
  hizalama               SLAM noktalarini gercege en iyi oturtan donusum (ICP). Buyukse
                         harita global olarak donmus / kaymis demektir (baslangic pozu hatasi
                         ya da dongu kapanmadan biriken kayma).
  ATE                    yorunge hatasi: kestirim ile gercek konum arasindaki fark.
"""

import math
from dataclasses import dataclass

import numpy as np

from movera_mapping.grid import FREE, OCC, Grid


def se2(x, y, yaw):
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array([[c, -s, x], [s, c, y], [0.0, 0.0, 1.0]])


def apply(T, pts):
    return pts @ T[:2, :2].T + T[:2, 2]


def distance_field(grid: Grid, mask):
    """mask'teki hucrelere metre cinsinden mesafe alani (Oklid)."""
    from scipy import ndimage
    return ndimage.distance_transform_edt(~mask) * grid.resolution


def sample(grid: Grid, field, pts, outside=np.inf):
    i, j = grid.world_to_cell(pts)
    H, W = field.shape
    ok = (i >= 0) & (i < W) & (j >= 0) & (j < H)
    out = np.full(len(pts), outside, dtype=np.float64)
    out[ok] = field[j[ok], i[ok]]
    return out


def best_fit(src, dst):
    """En kucuk kareler rijit 2B donusum (Umeyama, olceksiz): dst ~ R src + t."""
    mu_s, mu_d = src.mean(0), dst.mean(0)
    H = (src - mu_s).T @ (dst - mu_d)
    U, _, Vt = np.linalg.svd(H)
    R = Vt.T @ U.T
    if np.linalg.det(R) < 0:
        Vt[-1] *= -1
        R = Vt.T @ U.T
    t = mu_d - R @ mu_s
    T = np.eye(3)
    T[:2, :2], T[:2, 2] = R, t
    return T


def icp(src, dst, iters=30, max_dist=0.5):
    """src noktalarini dst bulutuna oturtan donusum (dst ~ T src)."""
    from scipy.spatial import cKDTree
    tree = cKDTree(dst)
    T = np.eye(3)
    cur = src.copy()
    for k in range(iters):
        d, idx = tree.query(cur, distance_upper_bound=max_dist)
        ok = np.isfinite(d)
        if ok.sum() < 10:
            break
        dT = best_fit(cur[ok], dst[idx[ok]])
        cur = apply(dT, cur)
        T = dT @ T
        if np.hypot(*dT[:2, 2]) < 1e-5 and abs(math.atan2(dT[1, 0], dT[0, 0])) < 1e-6:
            break
        max_dist = max(0.1, max_dist * 0.8)
    return T


@dataclass
class MapQuality:
    occupied_cells: int
    mean_err: float
    median_err: float
    p95_err: float
    within_5cm: float
    within_10cm: float
    recall_10cm: float
    align_dx: float
    align_dy: float
    align_dyaw_deg: float
    mean_err_aligned: float
    p95_err_aligned: float
    within_5cm_aligned: float
    free_wrong: float            # SLAM'de bos ama gercekte dolu hucre orani

    def as_dict(self):
        return dict(self.__dict__)


def map_quality(slam: Grid, truth: Grid, start_pose, tol=0.10):
    """SLAM haritasini (map cercevesi = start_pose) gercek haritayla karsilastirir.

    Duvar hatasi iki kez olculur: baslangic pozuna baglanmis (global) ve ICP ile en iyi
    oturtulmus (yerel tutarlilik). Kapsama ve 'bos ama dolu' orani hizalanmis haritadan."""
    from scipy import ndimage
    T = se2(*start_pose)
    truth_occ = truth.data == OCC
    truth_dist = distance_field(truth, truth_occ)

    local = slam.cell_centers(slam.data == OCC)
    if len(local) == 0:
        raise ValueError("SLAM haritasinda dolu hucre yok")
    pts = apply(T, local)
    err = sample(truth, truth_dist, pts, outside=1.0)

    # global hizalama: SLAM noktalari -> gercek engel noktalari
    A = icp(pts, truth.cell_centers(truth_occ))
    TA = A @ T
    err_al = sample(truth, truth_dist, apply(TA, local), outside=1.0)

    # kapsama: robotun BOS gordugu alana bakan gercek engel yuzeyleri SLAM'de var mi
    free_pts = apply(TA, slam.cell_centers(slam.data == FREE))
    i, j = truth.world_to_cell(free_pts)
    H, W = truth_occ.shape
    ok = (i >= 0) & (i < W) & (j >= 0) & (j < H)
    seen_free = np.zeros_like(truth_occ)
    seen_free[j[ok], i[ok]] = True
    # yuzey = bos bir hucreye komsu gercek engel hucresi (engel icleri sayilmaz)
    boundary = truth_occ & ndimage.binary_dilation(~truth_occ)
    surface = boundary & ndimage.binary_dilation(seen_free, iterations=2)
    back = apply(np.linalg.inv(TA), truth.cell_centers(surface))
    d_back = sample(slam, distance_field(slam, slam.data == OCC), back, outside=np.inf)
    recall = float(np.mean(d_back <= tol)) if len(d_back) else 0.0
    # bos gorulen ama gercek engel YUZEYINDE olan hucre: isin yuzeyi silmis (cift duvar / kayma izi).
    # Engel iclerine dusen bos hucreler sayilmaz: birlesik 360 derece tarama robot merkezinden
    # isinlandigi icin kose LiDAR'inin yanindan gordugu noktaya giden isin yukun icinden gecebilir
    # (iki LiDAR birlestirmenin bilinen yan etkisi; dis hat haritada kalir).
    fw = float(np.mean(boundary[j[ok], i[ok]])) if ok.any() else 0.0

    return MapQuality(
        occupied_cells=int(len(pts)),
        mean_err=float(err.mean()), median_err=float(np.median(err)),
        p95_err=float(np.percentile(err, 95)),
        within_5cm=float(np.mean(err <= 0.05 + 1e-9)), within_10cm=float(np.mean(err <= 0.10 + 1e-9)),
        recall_10cm=recall,
        align_dx=float(A[0, 2]), align_dy=float(A[1, 2]),
        align_dyaw_deg=math.degrees(math.atan2(A[1, 0], A[0, 0])),
        mean_err_aligned=float(err_al.mean()),
        p95_err_aligned=float(np.percentile(err_al, 95)),
        within_5cm_aligned=float(np.mean(err_al <= 0.05 + 1e-9)),
        free_wrong=fw,
    )


# --------------------------------------------------------------------------- yorunge
def align_start(est, truth):
    """Kestirim izini (N, 3: x y yaw) ilk orneginde gercekle cakisacak sekilde dunyaya tasir.
    SLAM / odometri cerceveleri robotun baslangic pozunda acilir; degerlendirme de oyle."""
    est, truth = np.asarray(est, float), np.asarray(truth, float)
    T = se2(*truth[0]) @ np.linalg.inv(se2(*est[0]))
    xy = apply(T, est[:, :2])
    yaw = np.arctan2(np.sin(est[:, 2] + math.atan2(T[1, 0], T[0, 0])),
                     np.cos(est[:, 2] + math.atan2(T[1, 0], T[0, 0])))
    return np.column_stack([xy, yaw])


def ate(est, truth):
    """Mutlak yorunge hatasi: konum (m) ve yon (derece) icin RMS / p95 / maks / son."""
    est, truth = np.asarray(est, float), np.asarray(truth, float)
    e = np.hypot(est[:, 0] - truth[:, 0], est[:, 1] - truth[:, 1])
    ey = np.degrees(np.abs(np.arctan2(np.sin(est[:, 2] - truth[:, 2]), np.cos(est[:, 2] - truth[:, 2]))))
    return {"rms": float(np.sqrt(np.mean(e ** 2))), "p95": float(np.percentile(e, 95)),
            "max": float(e.max()), "final": float(e[-1]),
            "yaw_rms_deg": float(np.sqrt(np.mean(ey ** 2))), "yaw_max_deg": float(ey.max())}
