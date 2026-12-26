#!/usr/bin/env python3
"""Bolge denetimi: kaydedilen gercek yoldan (trajectory_*.csv) yasak bolge ihlali ve bolge hizlari.

  python3 tools/zone_check.py --zones src/movera_site_mixed/config/mixed_site_zones.yaml \\
      --csv /tmp/t/trajectory_hybrid.csv [--robot cart|small|port_large] [--load auto|always|never] \\
      [--load-offset 0.05,0.0] [--out zone.yaml]

Yasak bolge: robotun yonlu izdusumu (govde, yukluyse yuk da) ile bolge cokgeninin GERCEK kesisimi;
kayitlar arasi ara pozlar da denetlenir (donerken supurulen alan). Olculer robot modelinden gelir.
--load auto: CSV'deki 'loaded' sutunu; sutun yoksa ya da bilinmiyorsa YUKLU sayilir (guvenli taraf).
--load-offset: yuk merkezinin robot merkezine gore kaymasi (m, robot cercevesi).
Hiz: her bolgede gercek hizin p95 / maksimumu (bolge siniri gecisinde fren payi icin ilk 1.5 s atlanir).
Cikis kodu: ihlal varsa ya da kayit bossa 1.
"""

import argparse
import csv
import math
import os
import sys

import numpy as np
import yaml
from movera_mapping.zones import Shape, ZoneMap, swept_poses
from movera_tasks.robot_profile import cart_dims, load_profile, profile_dims, profiles_dir

MAX_SPEED = 0.8      # cart_nav2_overrides.yaml vx_max (m/s)


def robot_shape(robot, load_offset=(0.0, 0.0)):
    if robot == "cart":
        with open(os.path.join(profiles_dir(), "..", "cart", "movera_cart.yaml")) as f:
            d = cart_dims(yaml.safe_load(f))
    else:
        d = profile_dims(load_profile(robot))
    return Shape((d["robot_length"] / 2, d["robot_width"] / 2), (d["load_length"] / 2, d["load_width"] / 2),
                 tuple(load_offset))


def is_loaded(row, mode):
    if mode != "auto":
        return mode == "always"
    try:
        v = float(row["loaded"])
    except (KeyError, TypeError, ValueError):
        return True
    return v != 0.0          # nan (bilinmiyor) da yuklu sayilir


def keepout_violations(zones, shape, samples):
    """samples: [(t, x, y, yaw, loaded)] -> ihlal eden kayitlar [(t, bolge, yuklu)]."""
    out, prev = [], None
    for t, x, y, yaw, loaded in samples:
        poses = [(x, y, yaw)] if prev is None else swept_poses(prev, (x, y, yaw))
        zone = next((z for z in (zones.intrusion(q, shape, loaded) for q in poses) if z), None)
        if zone:
            out.append((t, zone, loaded))
        prev = (x, y, yaw)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zones", required=True)
    ap.add_argument("--csv", required=True)
    ap.add_argument("--robot", default="cart", help="cart | robot profili (small, port_large)")
    ap.add_argument("--load", choices=["auto", "always", "never"], default="auto")
    ap.add_argument("--load-offset", default="0,0", help="yuk merkezi kaymasi x,y (m)")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    zones = ZoneMap.from_dict(yaml.safe_load(open(a.zones)))
    shape = robot_shape(a.robot, [float(v) for v in a.load_offset.split(",")])
    with open(a.csv) as f:
        rows = [(float(r["t"]), float(r["gt_x"]), float(r["gt_y"]), float(r["gt_yaw"]), is_loaded(r, a.load))
                for r in csv.DictReader(f)]
    if not rows or not all(math.isfinite(v) for r in rows for v in r[:4]):
        sys.exit("kayit bos ya da gecersiz: denetim yapilamadi")
    t = np.array([r[0] for r in rows])
    xy = np.array([[r[1], r[2]] for r in rows])
    v = np.r_[0.0, np.hypot(*np.diff(xy, axis=0).T) / np.maximum(np.diff(t), 1e-3)]

    bad = keepout_violations(zones, shape, rows)
    res = {"robot": a.robot, "ok": not bad, "samples": len(rows), "loaded_samples": sum(r[4] for r in rows),
           "keepout_intrusion_samples": len(bad), "keepout_intrusion_loaded": sum(v[2] for v in bad),
           "first_intrusion": {"t": round(bad[0][0], 2), "zone": bad[0][1]} if bad else None, "zones": {}}
    names = [n for n, _, _ in zones.speed] + [None]
    current = [zones.speed_at(x, y)[1] for _, x, y, _, _ in rows]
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
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
