#!/usr/bin/env python3
"""Sehpa tasima kosusunu gercek konumlara gore degerlendirir (simulasyon).

site.launch.py mode:=tasks calisirken (ya da bittikten hemen sonra, simulasyon acikken) kosulur:

  python3 tools/cart_tasks_check.py --tasks src/movera_site_mixed/config/mixed_site_tasks.yaml \
      --out-dir ~/.ros/movera_mixed_site --world movera_mixed_site

Gorev ozeti (tasks_result.yaml) tum gorevleri icerene kadar bekler, sonra:
  * her sehpanin Gazebo'daki son pozunu birakma istasyonuyla karsilastirir (birakma dogrulugu),
  * trajectory_*.csv'den arabanin sehpanin altinda durdugu anlardaki gercek pozunu, sehpanin
    konuldugu gercek pozla karsilastirir (sehpa altina girme dogrulugu).
Sonuc tablosu ekrana ve out_dir/tasks_check.md'ye yazilir; --done verilirse o dosya olusturulur.
"""

import argparse
import csv
import glob
import math
import os
import re
import subprocess
import sys
import time

import yaml


def wrap(a):
    return math.atan2(math.sin(a), math.cos(a))


def gz_pose(name):
    out = subprocess.run(["gz", "model", "-m", name, "-p"], capture_output=True, text=True, timeout=20).stdout
    nums = re.findall(r"\[([^\]]+)\]", out)
    if len(nums) < 2:
        return None
    xyz = [float(v) for v in nums[-2].split()]
    rpy = [float(v) for v in nums[-1].split()]
    return xyz[0], xyz[1], rpy[2]


def sym_yaw_err(a, b):
    """Sehpa 180 derece simetrik."""
    e = abs(wrap(a - b))
    return min(e, math.pi - e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--world", required=True)
    ap.add_argument("--timeout", type=float, default=3600.0)
    ap.add_argument("--done", default="")
    a = ap.parse_args()
    out_dir = os.path.expanduser(a.out_dir)
    with open(a.tasks) as f:
        cfg = yaml.safe_load(f)
    result = os.path.join(out_dir, "tasks_result.yaml")
    n_tasks = len(cfg["tasks"])
    end = time.time() + a.timeout
    res = None
    while time.time() < end:
        if os.path.exists(result):
            with open(result) as f:
                res = yaml.safe_load(f) or {}
            if len(res.get("tasks", [])) >= n_tasks:
                break
        time.sleep(5)
    if res is None or len(res.get("tasks", [])) < n_tasks:
        print("gorev ozeti tamamlanmadi")
        sys.exit(1)
    time.sleep(3)

    stations = {k: tuple(v) for k, v in cfg["stations"].items()}
    stands = {k: (v[0], v[1], math.radians(v[2])) for k, v in cfg.get("stands", {}).items()}
    trajs = glob.glob(os.path.join(out_dir, "trajectory_*.csv"))
    rows = list(csv.DictReader(open(trajs[0]))) if trajs else []

    lines = ["| Gorev | Sonuc | Sure (s) | Sehpa altinda: gercek merkez hatasi | Birakma: istasyona gore |",
             "|---|---|---|---|---|"]
    for t in res["tasks"]:
        pick, drop = t["task"].split(":")
        # bu istasyondaki sehpa: istasyona en yakin konulmus sehpa
        sname = min(stands, key=lambda s: math.hypot(stands[s][0] - stations[pick][0],
                                                     stands[s][1] - stations[pick][1])) if stands else None
        dock_txt = drop_txt = "-"
        if sname:
            sx, sy, syaw = stands[sname]
            under = [r for r in rows
                     if math.hypot(float(r["gt_x"]) - sx, float(r["gt_y"]) - sy) < 0.3
                     and math.hypot(float(r["vx"]), float(r["vy"])) < 0.005 and abs(float(r["wz"])) < 0.005]
            if under:
                # yalniz ilk duruş (sehpanin altina girip kaldirmadan once); sonra araba sehpayla doner
                t0 = float(under[0]["t"])
                under = [r for r in under if float(r["t"]) < t0 + 5.0]
                gx = sorted(float(r["gt_x"]) for r in under)[len(under) // 2]
                gy = sorted(float(r["gt_y"]) for r in under)[len(under) // 2]
                gyaw = sorted(float(r["gt_yaw"]) for r in under)[len(under) // 2]
                c, s = math.cos(syaw), math.sin(syaw)
                ex, ey = c * (gx - sx) + s * (gy - sy), -s * (gx - sx) + c * (gy - sy)
                dock_txt = (f"{ex * 100:+.1f} cm ileri, {ey * 100:+.1f} cm yan, "
                            f"{math.degrees(sym_yaw_err(gyaw, syaw)):.2f} derece")
            p = gz_pose(sname)
            if p is not None:
                dx, dy, dyaw = stations[drop]
                drop_txt = (f"{math.hypot(p[0] - dx, p[1] - dy) * 100:.1f} cm, "
                            f"{math.degrees(sym_yaw_err(p[2], dyaw)):.1f} derece "
                            f"(sehpa {sname}: {p[0]:.2f}, {p[1]:.2f})")
        lines.append(f"| {t['task']} | {'tamam' if t['ok'] else 'HATA: ' + t['message']} | {t['sim_time_s']} | "
                     f"{dock_txt} | {drop_txt} |")
    text = "\n".join(lines)
    print(text)
    with open(os.path.join(out_dir, "tasks_check.md"), "w") as f:
        f.write(text + "\n")
    if a.done:
        open(a.done, "w").close()
    sys.exit(0 if all(t["ok"] for t in res["tasks"]) else 1)


if __name__ == "__main__":
    main()
