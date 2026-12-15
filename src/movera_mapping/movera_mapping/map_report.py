"""Harita ve yorunge raporu (komut satiri, ROS gerektirmez).

  ros2 run movera_mapping map_report --slam out/slam_map.yaml \\
      --truth <saha>/maps/<dunya>_truth.yaml \\
      --route <saha>/config/<dunya>_route.yaml \\
      --csv out/trajectory.csv --out out/report [--clean out/slam_map_clean.yaml]

GNSS'e baglanmis sahalarda (route.yaml map_origin) ham SLAM haritasi icin --map-frame home,
georef ciktisi icin varsayilan (route) kullanilir.

Cikti: Markdown tablo (ekrana ve <out>/report.md), harita ustuste gorseli (map_overlay.png),
yorunge gorseli (trajectory.png). --clean verilirse temizlenmis harita da yazilir
(Nav2 bu haritayi kullanir).
"""

import argparse
import json
import os

import numpy as np
import yaml

from movera_mapping import grid as G
from movera_mapping.metrics import align_start, apply, ate, best_fit, map_quality, se2
from movera_mapping.route import map_origin, world_to_frame


def keepout_polygon(rect, home):
    """Dunya cercevesindeki [xmin, ymin, xmax, ymax] dikdortgenini harita cercevesine tasir."""
    x0, y0, x1, y1 = rect
    return [world_to_frame((x, y, 0.0), home)[:2] for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]


def load_csv(path):
    with open(path) as f:
        cols = f.readline().strip().split(",")
        data = np.loadtxt(f, delimiter=",", ndmin=2)
    return {c: data[:, i] for i, c in enumerate(cols)}


def trajectory_stats(d, home):
    gt = np.column_stack([d["gt_x"], d["gt_y"], d["gt_yaw"]])
    out = {}
    T = se2(*home)
    for name, key in (("teker odometrisi", "wheel"), ("EKF (teker + IMU)", "ekf"), ("harita (SLAM/AMCL)", "map")):
        est = np.column_stack([d[f"{key}_x"], d[f"{key}_y"], d[f"{key}_yaw"]])
        ok = np.all(np.isfinite(est), axis=1)
        if ok.sum() < 5:
            continue
        e, g = est[ok], gt[ok]
        if key == "map":
            xy = apply(T, e[:, :2])
            yaw = e[:, 2] + home[2]
            w = np.column_stack([xy, np.arctan2(np.sin(yaw), np.cos(yaw))])
        else:
            w = align_start(e, g)
        out[name] = (ate(w, g), w, ok)
        if key == "map":
            # global donukluk / kaymadan arindirilmis (standart ATE: en iyi rijit hizalama)
            A = best_fit(w[:, :2], g[:, :2])
            wa = np.column_stack([apply(A, w[:, :2]), w[:, 2] + np.arctan2(A[1, 0], A[0, 0])])
            out[name + ", hizali"] = (ate(wa, g), wa, ok)
    dist = float(np.sum(np.hypot(np.diff(gt[:, 0]), np.diff(gt[:, 1]))))
    return out, gt, dist


def plot_overlay(slam, truth, home, path, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from movera_mapping.metrics import distance_field, sample
    T = se2(*home)
    tocc = truth.data == G.OCC
    dist = distance_field(truth, tocc)
    fig, ax = plt.subplots(figsize=(13, 8.5))
    tp = truth.cell_centers(tocc)
    ax.scatter(tp[:, 0], tp[:, 1], s=1.0, c="#c9c9c9", marker="s", linewidths=0, label="gercek engel (z = LiDAR)")
    fp = apply(T, slam.cell_centers(slam.data == G.FREE))
    ax.scatter(fp[:, 0], fp[:, 1], s=0.3, c="#e8f1fb", marker="s", linewidths=0)
    sp = apply(T, slam.cell_centers(slam.data == G.OCC))
    err = sample(truth, dist, sp, outside=1.0)
    sc = ax.scatter(sp[:, 0], sp[:, 1], s=1.4, c=np.minimum(err * 100, 20), cmap="turbo", vmin=0, vmax=20,
                    marker="s", linewidths=0)
    cb = fig.colorbar(sc, ax=ax, fraction=0.025, pad=0.01)
    cb.set_label("SLAM duvar hatasi (cm)")
    ax.set_aspect("equal")
    ax.set_title(title)
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def plot_traj(truth, stats, gt, path, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, (ax, ax2) = plt.subplots(2, 1, figsize=(13, 12), gridspec_kw={"height_ratios": [2.2, 1]})
    tp = truth.cell_centers(truth.data == G.OCC)
    ax.scatter(tp[:, 0], tp[:, 1], s=0.8, c="#bdbdbd", marker="s", linewidths=0)
    ax.plot(gt[:, 0], gt[:, 1], "k-", lw=2.2, label="gercek", zorder=3)
    colors = {"teker odometrisi": "#d62728", "EKF (teker + IMU)": "#ff7f0e", "harita (SLAM/AMCL)": "#1f77b4",
              "harita (SLAM/AMCL), hizali": "#2ca02c"}
    t = np.arange(len(gt))
    for name, (a, w, ok) in stats.items():
        ax.plot(w[:, 0], w[:, 1], "-", lw=1.3, color=colors[name], label=f"{name} (RMS {a['rms'] * 100:.1f} cm)",
                zorder=4)
        e = np.hypot(w[:, 0] - gt[ok, 0], w[:, 1] - gt[ok, 1])
        ax2.plot(t[ok] / 5.0, e * 100, color=colors[name], label=name)
    ax.set_aspect("equal")
    ax.legend(loc="upper right", fontsize=9)
    ax.set_title(title)
    ax2.set_yscale("log")
    ax2.set_xlabel("zaman (s)")
    ax2.set_ylabel("konum hatasi (cm, log)")
    ax2.grid(alpha=0.3, which="both")
    ax2.legend(fontsize=9)
    fig.tight_layout()
    fig.savefig(path, dpi=100)
    plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--slam", required=True)
    ap.add_argument("--truth", required=True)
    ap.add_argument("--route", required=True, help="baslangic pozu (home) icin")
    ap.add_argument("--csv")
    ap.add_argument("--out", required=True)
    ap.add_argument("--clean", help="temizlenmis haritanin yazilacagi yaml")
    ap.add_argument("--nav", help="temizlenmis + yasak bolgeli (route.yaml 'keepout') navigasyon haritasi yaml")
    ap.add_argument("--label", default="SLAM")
    ap.add_argument("--map-frame", choices=["route", "home"], default="route",
                    help="haritanin 'map' cercevesi: route = route.yaml map_origin (yoksa home); "
                         "home = robotun baslangic pozu (GNSS'e baglanmamis ham SLAM haritasi)")
    a = ap.parse_args(argv)

    os.makedirs(a.out, exist_ok=True)
    with open(a.route) as f:
        route = yaml.safe_load(f)
    home = map_origin(route) if a.map_frame == "route" else tuple(route["home"])
    slam, truth = G.load(a.slam), G.load(a.truth)
    lines = [f"## {a.label}", ""]

    q = map_quality(slam, truth, home)
    lines += ["| Harita olcumu | Deger |", "|---|---|",
              f"| Dolu hucre | {q.occupied_cells} |",
              f"| Duvar hatasi ortalama / medyan / p95 | {q.mean_err * 100:.1f} / {q.median_err * 100:.1f} / "
              f"{q.p95_err * 100:.1f} cm |",
              f"| 5 cm / 10 cm icinde | %{q.within_5cm * 100:.1f} / %{q.within_10cm * 100:.1f} |",
              f"| Kapsama (gorulen yuzeyin 10 cm icinde) | %{q.recall_10cm * 100:.1f} |",
              f"| Global kayma (ICP) | {q.align_dx * 100:.1f}, {q.align_dy * 100:.1f} cm, "
              f"{q.align_dyaw_deg:.2f} derece |",
              f"| Kayma giderilince ortalama / p95 / 5 cm icinde | {q.mean_err_aligned * 100:.1f} / "
              f"{q.p95_err_aligned * 100:.1f} cm / %{q.within_5cm_aligned * 100:.1f} |",
              f"| Bos gorulen ama dolu hucre | %{q.free_wrong * 100:.2f} |", ""]
    result = {"map": q.as_dict()}

    if a.clean:
        c, st = G.clean(slam)
        G.save(c, a.clean, note=f"movera_mapping map_report --clean: {st}")
        lines += [f"Temizleme: {st['speckles_removed']} benek silindi, {st['holes_filled']} bilinmeyen hucre "
                  f"dolduruldu -> `{os.path.basename(a.clean)}`", ""]
        result["clean"] = st

    if a.nav:
        c, st = G.clean(slam)
        polys = [keepout_polygon(r, home) for r in route.get("keepout", [])]
        c, n = G.keepout(c, polys)
        G.save(c, a.nav, note=f"movera_mapping map_report --nav: {st}, keepout {n} hucre")
        lines += [f"Navigasyon haritasi: temizleme + {len(polys)} yasak bolge ({n} hucre) -> "
                  f"`{os.path.basename(a.nav)}`", ""]
        result["nav"] = dict(st, keepout_cells=n)

    plot_overlay(slam, truth, home, os.path.join(a.out, "map_overlay.png"),
                 f"{a.label}: SLAM haritasi (renk = duvar hatasi) ve gercek engeller (gri)")

    if a.csv:
        d = load_csv(a.csv)
        stats, gt, dist = trajectory_stats(d, home)
        lines += [f"Yol: {dist:.1f} m, sure: {d['t'][-1] - d['t'][0]:.0f} s", "",
                  "| Kestirim | RMS | p95 | Maks | Son | Yon RMS |", "|---|---|---|---|---|---|"]
        for name, (s, _, _) in stats.items():
            lines.append(f"| {name} | {s['rms'] * 100:.1f} cm | {s['p95'] * 100:.1f} cm | {s['max'] * 100:.1f} cm | "
                         f"{s['final'] * 100:.1f} cm | {s['yaw_rms_deg']:.2f} derece |")
        lines.append("")
        result["trajectory"] = {k: v[0] for k, v in stats.items()}
        result["distance_m"] = dist
        plot_traj(truth, stats, gt, os.path.join(a.out, "trajectory.png"),
                  f"{a.label}: yorungeler ({dist:.0f} m)")

    text = "\n".join(lines)
    print(text)
    with open(os.path.join(a.out, "report.md"), "w") as f:
        f.write(text + "\n")
    with open(os.path.join(a.out, "report.json"), "w") as f:
        json.dump(result, f, indent=2, default=float)


if __name__ == "__main__":
    main()
