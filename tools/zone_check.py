#!/usr/bin/env python3
"""Bolge denetimi: kaydedilen gercek yoldan (trajectory_*.csv) yasak bolge ihlali ve bolge hizlari.

  python3 tools/zone_check.py --zones src/movera_site_mixed/config/mixed_site_zones.yaml \\
      --csv /tmp/t/trajectory_hybrid.csv [--out zone.yaml]

Govde (2.4 x 1.4 m) dort kosesi ve kenar orta noktalari yasak bolgeye giriyor mu; her hiz
bolgesinde gercek hizin p95 / maksimumu (bolge siniri gecisinde fren payi icin ilk 1.5 s atlanir).
"""

import argparse
import csv
import math

import numpy as np
import yaml
from movera_mapping.zones import ZoneMap, points_in_polygon

HALF = (1.2, 0.7)
MAX_SPEED = 0.8      # cart_nav2_overrides.yaml vx_max (m/s)


def body_points(x, y, yaw):
    hl, hw = HALF
    pts = [(sx * hl, sy * hw) for sx in (-1, 0, 1) for sy in (-1, 0, 1) if (sx, sy) != (0, 0)]
    c, s = math.cos(yaw), math.sin(yaw)
    return [(x + c * px - s * py, y + s * px + c * py) for px, py in pts]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zones", required=True)
    ap.add_argument("--csv", required=True)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    zones = ZoneMap.from_dict(yaml.safe_load(open(a.zones)))
    rows = [(float(r["t"]), float(r["gt_x"]), float(r["gt_y"]), float(r["gt_yaw"])) for r in csv.DictReader(open(a.csv))]
    t = np.array([r[0] for r in rows])
    xy = np.array([[r[1], r[2]] for r in rows])
    v = np.r_[0.0, np.hypot(*np.diff(xy, axis=0).T) / np.maximum(np.diff(t), 1e-3)]

    intrusions = 0
    for _, x, y, yaw in rows:
        pts = body_points(x, y, yaw)
        for _, poly in zones.keepout:
            if points_in_polygon([p[0] for p in pts], [p[1] for p in pts], poly).any():
                intrusions += 1
                break
    res = {"samples": len(rows), "keepout_intrusion_samples": intrusions, "zones": {}}
    names = [n for n, _, _ in zones.speed] + [None]
    current = [zones.speed_at(x, y)[1] for _, x, y, _ in rows]
    entered = {}
    for i, z in enumerate(current):
        if i == 0 or z != current[i - 1]:
            entered[i] = t[i]
    last_entry = 0.0
    per = {n: [] for n in names}
    for i, z in enumerate(current):
        if i in entered:
            last_entry = entered[i]
        if t[i] - last_entry >= 1.5:
            per[z].append(v[i])
    for n in names:
        pct = 100.0 if n is None else next(p for m, _, p in zones.speed if m == n)
        s = np.array(per[n]) if per[n] else np.array([0.0])
        res["zones"][n or "bolge disi"] = {"percent": pct, "limit_mps": round(MAX_SPEED * pct / 100, 3),
                                          "p95_mps": round(float(np.percentile(s, 95)), 3),
                                          "max_mps": round(float(s.max()), 3), "samples": len(per[n])}
    print(yaml.safe_dump(res, sort_keys=False))
    if a.out:
        with open(a.out, "w") as f:
            yaml.safe_dump(res, f, sort_keys=False)


if __name__ == "__main__":
    main()
