"""SLAM haritasini GNSS'e baglama (georeferans) - ROS bagimsiz.

SLAM haritasinin 'map' cercevesi robotun basladigi pozdur; RTK ise sahanin GNSS datumundaki
(ENU) konumu verir. Harita cikarilirken RTK FIX oldugu her anda (SLAM pozu, RTK konumu) cifti
kaydedilir (georef_logger). Bu ciftlerden en kucuk kareler rijit donusumu (donme + oteleme,
olcek yok: ikisi de metre) bulunur ve harita GNSS cercevesine dondurulerek yeniden orneklenir.
Boylece navigasyon haritasinin 'map' cercevesi = GNSS datumu olur ve hibrit konumlamada AMCL
ile RTK ayni cercevede konusur.

  ros2 run movera_mapping georef --slam out/slam_map.yaml --pairs out/gnss_pairs.csv \\
      --out out/slam_map_geo.yaml [--clean]

Gercek sahadaki karsiligi: bina kosesi gibi iki noktanin olculup haritaya isaretlenmesi. Burada
robot zaten RTK tasidigi icin acik alanda surdugu her metre bir olcum noktasidir.
"""

import argparse
import math
import os

import numpy as np

from movera_mapping import grid as G


def fit_rigid_2d(src, dst, w=None):
    """dst ~ R(theta) @ src + t en kucuk kareler (Kabsch / Umeyama, olceksiz).
    src, dst: (N, 2). Donus: (theta, tx, ty)."""
    src, dst = np.asarray(src, float), np.asarray(dst, float)
    if len(src) < 2:
        raise ValueError("en az 2 nokta gerekli")
    w = np.ones(len(src)) if w is None else np.asarray(w, float)
    w = w / w.sum()
    ms, md = w @ src, w @ dst
    a, b = src - ms, dst - md
    # 2D: theta = atan2(sum(w * cross), sum(w * dot))
    cross = np.sum(w * (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]))
    dot = np.sum(w * (a[:, 0] * b[:, 0] + a[:, 1] * b[:, 1]))
    th = math.atan2(cross, dot)
    c, s = math.cos(th), math.sin(th)
    tx = md[0] - (c * ms[0] - s * ms[1])
    ty = md[1] - (s * ms[0] + c * ms[1])
    return th, tx, ty


def apply_rigid(T, xy):
    th, tx, ty = T
    c, s = math.cos(th), math.sin(th)
    xy = np.asarray(xy, float)
    return np.column_stack([c * xy[:, 0] - s * xy[:, 1] + tx, s * xy[:, 0] + c * xy[:, 1] + ty])


def invert_rigid(T):
    """p = R q + t  ->  q = R^T p - R^T t"""
    th, tx, ty = T
    c, s = math.cos(th), math.sin(th)
    return -th, -(c * tx + s * ty), -(-s * tx + c * ty)


def robust_fit(src, dst, max_residual=0.3, iterations=5):
    """Aykiri ciftleri (RTK sicramasi, zaman kaymasi) atarak tekrar uydur.
    Donus: (T, inlier maskesi, artiklar)."""
    src, dst = np.asarray(src, float), np.asarray(dst, float)
    keep = np.ones(len(src), bool)
    for _ in range(iterations):
        T = fit_rigid_2d(src[keep], dst[keep])
        r = np.hypot(*(apply_rigid(T, src) - dst).T)
        # esik: sabit tavan ile dagilimin 3 sigmasinin kucugu (cok iyi veride gereksiz atma yok)
        thr = min(max_residual, max(0.05, 3.0 * float(np.sqrt(np.mean(r[keep] ** 2)))))
        new = r <= thr
        if new.sum() < 2 or np.array_equal(new, keep):
            keep = new if new.sum() >= 2 else keep
            break
        keep = new
    T = fit_rigid_2d(src[keep], dst[keep])
    r = np.hypot(*(apply_rigid(T, src) - dst).T)
    return T, keep, r


def spread(xy):
    """Noktalarin yayilimi (m): kovaryansin buyuk ve kucuk ozdegerlerinin karekoku.
    Kucuk yayilim (tek bir duz cizgi) donmeyi zayif belirler."""
    xy = np.asarray(xy, float)
    ev = np.linalg.eigvalsh(np.cov(xy.T))
    return float(np.sqrt(max(ev[1], 0.0))), float(np.sqrt(max(ev[0], 0.0)))


def transform_grid(grid, T, resolution=None):
    """Haritayi T ile (harita -> hedef cercevesi) tasi, hedef eksenlerine hizali yeni izgaraya
    en yakin komsu ile ornekle. Disarisi bilinmiyor."""
    res = resolution or grid.resolution
    H, W = grid.shape
    ox, oy, oyaw = grid.origin
    # kaynak haritanin kose noktalari -> hedef
    c, s = math.cos(oyaw), math.sin(oyaw)
    corners_local = np.array([[0, 0], [W, 0], [0, H], [W, H]], float) * grid.resolution
    corners = np.column_stack([ox + c * corners_local[:, 0] - s * corners_local[:, 1],
                               oy + s * corners_local[:, 0] + c * corners_local[:, 1]])
    tc = apply_rigid(T, corners)
    x0, y0 = np.floor(tc.min(axis=0) / res) * res
    x1, y1 = np.ceil(tc.max(axis=0) / res) * res
    nw, nh = int(round((x1 - x0) / res)), int(round((y1 - y0) / res))
    jj, ii = np.mgrid[0:nh, 0:nw]
    centers = np.column_stack([x0 + (ii.ravel() + 0.5) * res, y0 + (jj.ravel() + 0.5) * res])
    src = apply_rigid(invert_rigid(T), centers)
    ci, cj = grid.world_to_cell(src)
    ok = (ci >= 0) & (ci < W) & (cj >= 0) & (cj < H)
    out = np.full(nh * nw, G.UNKNOWN, dtype=np.int8)
    out[ok] = grid.data[cj[ok], ci[ok]]
    out = out.reshape(nh, nw)
    # En yakin komsu egik ince duvarda bosluk birakir: her dolu hucreyi 3 x 3 alt noktayla
    # hedefe de damgala (engel kaybolmaz, en fazla yarim hucre kalinlasir)
    occ = grid.cell_centers(grid.data == G.OCC)
    if len(occ):
        k = (np.arange(3) - 1) * grid.resolution / 3.0
        sub = (occ[:, None, :] + np.stack(np.meshgrid(k, k), -1).reshape(1, -1, 2)).reshape(-1, 2)
        p = apply_rigid(T, sub)
        i = np.floor((p[:, 0] - x0) / res).astype(int)
        j = np.floor((p[:, 1] - y0) / res).astype(int)
        m = (i >= 0) & (i < nw) & (j >= 0) & (j < nh)
        out[j[m], i[m]] = G.OCC
    return G.Grid(out, res, (float(x0), float(y0), 0.0))


def load_pairs(path, fix_only=True):
    """georef_logger CSV'si: t, map_x, map_y, map_yaw, e, n, status (2 = FIX)."""
    with open(path) as f:
        cols = f.readline().strip().split(",")
        data = np.loadtxt(f, delimiter=",", ndmin=2)
    d = {k: data[:, i] for i, k in enumerate(cols)}
    m = d["status"] == 2 if fix_only else np.ones(len(data), bool)
    return np.column_stack([d["map_x"][m], d["map_y"][m]]), np.column_stack([d["e"][m], d["n"][m]])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--slam", required=True, help="SLAM haritasi yaml ('map' = baslangic pozu)")
    ap.add_argument("--pairs", required=True, help="georef_logger CSV")
    ap.add_argument("--out", required=True, help="GNSS cercevesindeki haritanin yazilacagi yaml")
    ap.add_argument("--clean", action="store_true", help="once benek temizligi (map_report --clean ile ayni)")
    ap.add_argument("--max-residual", type=float, default=0.3)
    a = ap.parse_args(argv)

    src, dst = load_pairs(a.pairs)
    if len(src) < 10:
        raise SystemExit(f"RTK FIX cifti cok az ({len(src)}); acik alanda daha uzun surun")
    T, keep, r = robust_fit(src, dst, a.max_residual)
    big, small = spread(src[keep])
    grid = G.load(a.slam)
    note = ""
    if a.clean:
        grid, st = G.clean(grid)
        note = f"temizleme: {st}\n"
    geo = transform_grid(grid, T)
    th, tx, ty = T
    summary = (f"georef: {keep.sum()}/{len(src)} RTK FIX cifti, artik RMS {np.sqrt(np.mean(r[keep] ** 2)) * 100:.1f} cm, "
               f"p95 {np.percentile(r[keep], 95) * 100:.1f} cm; yayilim {big:.1f} x {small:.1f} m\n"
               f"map(SLAM) -> map(GNSS): donme {math.degrees(th):.3f} derece, oteleme ({tx:.3f}, {ty:.3f}) m")
    print(summary)
    if small < 1.0:
        print("UYARI: noktalar neredeyse tek dogru uzerinde; donme zayif belirlenmis olabilir")
    G.save(geo, a.out, note=f"movera_mapping georef ({os.path.basename(a.slam)}):\n{note}{summary}")
    print(f"-> {a.out}")


if __name__ == "__main__":
    main()
