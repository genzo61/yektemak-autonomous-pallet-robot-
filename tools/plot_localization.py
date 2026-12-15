"""Hibrit konumlama koşusunun grafigi (localization_monitor CSV'si).

  python3 tools/plot_localization.py runs/localization_hybrid_*.csv [-o cikti.png]
  python3 tools/plot_localization.py a.csv b.csv --labels hybrid amcl -o karsilastirma.png
  python3 tools/plot_localization.py x.csv --stations src/movera_site_mixed/config/mixed_site_stations.yaml \
      --map src/movera_site_mixed/maps/mixed_site.yaml      # saha paketleri (varsayilan: eski karma demo)

Ust: karma saha haritasi, bolgeler, gercek yol, tahmin (kaynaga gore renkli) ve sadece
tekerlek odometrisiyle olusacak yol. Alt: zamana gore konum hatasi, arka plan = bolge.
Birden fazla CSV verilirse alt grafikte hepsi ust uste cizilir (karsilastirma).
Gerekli: matplotlib, numpy, pyyaml, pillow.
"""

import argparse
import csv
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import yaml  # noqa: E402
from matplotlib.patches import Patch, Rectangle  # noqa: E402
from PIL import Image  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
STATIONS = os.path.join(ROOT, "src", "movera_fleet_bridge", "config", "mixed_stations.yaml")
MAP = os.path.join(ROOT, "src", "movera_navigation", "maps", "mixed.yaml")

SOURCE_COLOR = {"LIDAR+GNSS": "#2ca02c", "LIDAR": "#1f77b4", "GNSS": "#ff7f0e",
                "DEAD_RECKONING": "#d62728", "LOST": "#7f0000", None: "#999999", "": "#999999"}
ZONE_COLOR = {"indoor": "#cfe2f3", "transition": "#fde9c9", "outdoor": "#ffffff"}


def zone_of(zones, x, y):
    """movera_localization.arbiter.Arbiter.zone_at ile ayni kural (ilk eslesen, varsayilan outdoor)."""
    for z in zones:
        xa, ya, xb, yb = z["rect"]
        if min(xa, xb) <= x <= max(xa, xb) and min(ya, yb) <= y <= max(ya, yb):
            return z["type"]
    return "outdoor"


def load(path, zones):
    rows = list(csv.DictReader(open(path)))
    if not rows:
        raise SystemExit(f"bos CSV: {path}")
    f = lambda k: np.array([float(r[k]) for r in rows])  # noqa: E731
    d = {k: f(k) for k in ("t", "gt_x", "gt_y", "est_x", "est_y", "odom_x", "odom_y", "err", "odom_err")}
    d["t"] = d["t"] - d["t"][0]
    for k in ("amcl_err", "gnss_err"):          # eski CSV'lerde yok; bos = o an olcum yok
        d[k] = np.array([float(r[k]) if r.get(k) not in (None, "", "nan") else np.nan for r in rows])
    for k in ("source", "gnss_mode"):
        d[k] = [r[k] if r[k] not in ("None", "") else None for r in rows]
    # Bolge GERCEK konumdan (hakemsiz koşularda da karsilastirilabilir)
    d["zone"] = [zone_of(zones, x, y) for x, y in zip(d["gt_x"], d["gt_y"])]
    return d


def draw_map(ax, st, map_yaml=MAP):
    m = yaml.safe_load(open(map_yaml))
    img = Image.open(os.path.join(os.path.dirname(map_yaml), m["image"]))
    w, h = img.size
    x0, y0 = m["origin"][:2]
    ext = [x0, x0 + w * m["resolution"], y0, y0 + h * m["resolution"]]
    ax.imshow(np.asarray(img), cmap="gray", extent=ext, vmin=0, vmax=255, zorder=0)
    for z in st.get("localization_zones", []):
        xa, ya, xb, yb = z["rect"]
        ax.add_patch(Rectangle((xa, ya), xb - xa, yb - ya, color=ZONE_COLOR[z["type"]], alpha=0.55, zorder=1))
    for z in st.get("gnss_zones", []):
        xa, ya, xb, yb = z["rect"]
        hatch = "xx" if z["cap"] == "NONE" else "//"
        ax.add_patch(Rectangle((xa, ya), xb - xa, yb - ya, fill=False, hatch=hatch, lw=0.6,
                               edgecolor="#b07020" if z["cap"] == "FLOAT" else "#3060a0", alpha=0.5, zorder=1))
    for n, s in st["stations"].items():
        ax.plot(s["x"], s["y"], "s", color="#6a3d9a", ms=7, zorder=4)
        ax.annotate(n, (s["x"], s["y"]), xytext=(4, 6), textcoords="offset points", fontsize=8, zorder=5)
    hx, hy, _ = st["home"]
    ax.plot(hx, hy, "*", color="#6a3d9a", ms=11, zorder=4)
    ax.annotate("HOME", (hx, hy), xytext=(4, 6), textcoords="offset points", fontsize=8)
    ax.set_xlim(ext[0], ext[1])
    ax.set_ylim(ext[2], ext[3])
    ax.set_aspect("equal")
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")


def stats(e):
    e = e[~np.isnan(e)]
    if not len(e):
        return "-"
    return f"{100 * np.sqrt(np.mean(e ** 2)):.1f} / {100 * np.percentile(e, 95):.1f} / {100 * e.max():.1f}"


def print_table(runs, labels):
    """Markdown tablo: bolgeye gore RMS / p95 / maks (cm)."""
    print("| Koşu | Kapalı | Geçiş | Açık | Tümü |")
    print("|---|---|---|---|---|")
    for r, lbl in zip(runs, labels):
        z = np.array(r["zone"])
        cells = [stats(r["err"][z == k]) for k in ("indoor", "transition", "outdoor")]
        print(f"| {lbl} | " + " | ".join(cells) + f" | {stats(r['err'])} |")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", nargs="+")
    ap.add_argument("--labels", nargs="*")
    ap.add_argument("-o", "--out")
    ap.add_argument("--stations", default=STATIONS, help="datum + bolgeler (varsayilan: eski karma demo)")
    ap.add_argument("--map", default=MAP, help="harita yaml (varsayilan: eski karma demo)")
    ap.add_argument("--title", default="Karma saha", help="grafik basligindaki saha adi")
    ap.add_argument("--until", type=float, default=None, help="bu sim saniyesinden sonrasini at")
    a = ap.parse_args()
    st = yaml.safe_load(open(a.stations))
    runs = [load(p, st.get("localization_zones", [])) for p in a.csv]
    if a.until is not None:
        for r in runs:
            m = r["t"] <= a.until
            for k, v in list(r.items()):
                r[k] = v[m] if isinstance(v, np.ndarray) else [x for x, keep in zip(v, m) if keep]
    labels = a.labels or [os.path.splitext(os.path.basename(p))[0] for p in a.csv]
    print_table(runs, labels)
    d = runs[0]

    fig = plt.figure(figsize=(13, 10))
    gs = fig.add_gridspec(2, 1, height_ratios=[1.35, 1.0], hspace=0.25)
    ax = fig.add_subplot(gs[0])
    draw_map(ax, st, a.map)
    ax.plot(d["odom_x"], d["odom_y"], "--", color="#888888", lw=1.2, label="sadece tekerlek odometrisi", zorder=2)
    ax.plot(d["gt_x"], d["gt_y"], "-", color="black", lw=2.2, label="gercek yol", zorder=3)
    cols = [SOURCE_COLOR.get(s, "#999999") for s in d["source"]]
    ax.scatter(d["est_x"], d["est_y"], c=cols, s=5, zorder=4)
    handles = [plt.Line2D([], [], color="black", lw=2.2, label="gercek yol"),
               plt.Line2D([], [], color="#888888", ls="--", label="sadece tekerlek odometrisi")]
    handles += [Patch(color=c, label=f"tahmin: {k}") for k, c in SOURCE_COLOR.items()
                if k and k in set(d["source"])]
    handles += [Patch(color=ZONE_COLOR["indoor"], label="bolge: kapali"),
                Patch(color=ZONE_COLOR["transition"], label="bolge: gecis"),
                Patch(fill=False, hatch="xx", edgecolor="#3060a0", label="RTK yok"),
                Patch(fill=False, hatch="//", edgecolor="#b07020", label="RTK en fazla FLOAT")]
    ax.legend(handles=handles, loc="upper left", fontsize=8, ncol=2, framealpha=0.9)
    ax.set_title(f"{a.title} - {labels[0]}: konum tahmini (renk = kullanilan kaynak)")

    bx = fig.add_subplot(gs[1])
    # Arka plan: bolge
    t, z = d["t"], d["zone"]
    start = 0
    for i in range(1, len(t) + 1):
        if i == len(t) or z[i] != z[start]:
            bx.axvspan(t[start], t[min(i, len(t) - 1)], color=ZONE_COLOR.get(z[start] or "outdoor", "#fff"),
                       alpha=0.8, lw=0)
            start = i
    if len(runs) == 1:
        bx.plot(d["t"], d["amcl_err"] * 100, ".", ms=2.5, color="#1f77b4", alpha=0.6, label="ham AMCL")
        bx.plot(d["t"], d["gnss_err"] * 100, ".", ms=2.5, color="#ff7f0e", alpha=0.6, label="ham RTK")
    for r, lbl in zip(runs, labels):
        bx.plot(r["t"], r["err"] * 100, lw=1.6,
                label=f"{lbl} (füzyon)" if len(runs) == 1 else f"{lbl} konum hatasi")
    bx.plot(d["t"], d["odom_err"] * 100, "--", color="#888888", lw=1.0, label="sadece odometri")
    bx.set_yscale("symlog", linthresh=10)
    bx.set_xlabel("sim zamani (s)")
    bx.set_ylabel("hata (cm)")
    bx.grid(True, alpha=0.3)
    bx.legend(loc="upper left", fontsize=8, ncol=2)
    summ = []
    for r, lbl in zip(runs, labels):
        e = r["err"]
        summ.append(f"{lbl}: RMS {100 * np.sqrt(np.mean(e ** 2)):.1f} cm, p95 {100 * np.percentile(e, 95):.1f} cm, "
                    f"maks {100 * e.max():.1f} cm")
    oe = d["odom_err"][~np.isnan(d["odom_err"])]
    if len(oe):
        summ.append(f"sadece odometri: son {100 * oe[-1]:.0f} cm, maks {100 * oe.max():.0f} cm")
    bx.set_title("\n".join(" | ".join(summ[i:i + 2]) for i in range(0, len(summ), 2)), fontsize=9)
    out = a.out or os.path.splitext(a.csv[0])[0] + ".png"
    fig.savefig(out, dpi=110, bbox_inches="tight")
    print(out)


if __name__ == "__main__":
    main()
