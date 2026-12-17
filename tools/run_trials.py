#!/usr/bin/env python3
"""Tekrarli deneme: ayni senaryoyu N kez temiz bir simulasyonla kosar, basari orani ve dagilim cikarir.

  python3 tools/run_trials.py --name mixed_hybrid --n 10 --out /tmp/trials \\
      --done NAV_MISSION_DONE -- movera_site_mixed site.launch.py
  python3 tools/run_trials.py --name mixed_tasks --n 5 --out /tmp/trials --done TUM_GOREVLER_BITTI \\
      -- movera_site_mixed site.launch.py mode:=tasks
  python3 tools/run_trials.py --name cross_on --n 10 --out /tmp/trials --done SAFETY_CHECK_DONE \\
      --client "python3 tools/safety_check.py --scenario cross --out {dir}/safety.yaml" \\
      -- movera_site_mixed site.launch.py mission:=false

Her deneme: 'ros2 launch <argumanlar> gui:=false out_dir:=<dir>' yeni bir surec grubunda baslar,
--done metni launch.log'a (ya da --client ciktisina) dusunce ya da --timeout dolunca grup
kapatilir. Sonuclar out_dir'deki dosyalardan okunur:
  nav_result*.yaml   (navigasyon gorevi)  hedef basina basari, sure, varis hatasi
  tasks_result.yaml  (sehpa tasima)       gorev basina basari, sure
  safety.yaml        (tools/safety_check) hedefe varis, en kucuk bosluk, temas
  fault.yaml         (tools/fault_check)  hata senaryosunun basari olcutu (passed), hedefe varis
  trajectory_*.csv   govde hizalamasi (capraz aci)
  launch.log         [ERROR] satirlari
Ozet <out>/<name>/summary.yaml ve summary.md'ye yazilir. Hesaplar movera_tasks.trial_metrics'te.
"""

import argparse
import csv
import glob
import os
import shlex
import signal
import subprocess
import sys
import time
from collections import Counter

import yaml
from movera_tasks.trial_metrics import crab_angles, percentile, summarize

READY_TEXT = "Managed nodes are active"     # Nav2 lifecycle_manager: navigasyon hazir


def read_yaml(path):
    try:
        with open(path) as f:
            return yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError):
        return None


def trial_result(d):
    """Deneme dizininden {"ok", "goals": [...], ek alanlar}."""
    res = {"ok": False, "goals": []}
    navs = sorted(glob.glob(os.path.join(d, "nav_result*.yaml")))
    tasks = read_yaml(os.path.join(d, "tasks_result.yaml"))
    safety = read_yaml(os.path.join(d, "safety.yaml"))
    fault = read_yaml(os.path.join(d, "fault.yaml"))
    if fault:
        res["goals"] = [{"ok": bool(fault.get("passed")), "time": fault.get("total_s"),
                         "error": (fault.get("arrival_error_cm") or 0.0) / 100.0}]
        res["fault"] = {k: fault.get(k) for k in fault if k not in ("events", "goal", "reloc")}
    elif navs:
        r = read_yaml(navs[0]) or {}
        res["goals"] = [{"ok": bool(g.get("succeeded")), "time": g.get("sim_time_s"),
                         "error": (g.get("arrival_error_cm") or 0.0) / 100.0} for g in r.get("goals", [])]
    elif tasks:
        res["goals"] = [{"ok": bool(t.get("ok")), "time": t.get("sim_time_s"), "error": None,
                         "message": t.get("message")} for t in tasks.get("tasks", [])]
    elif safety:
        res["goals"] = [{"ok": bool(safety.get("reached")) and not safety.get("contact"),
                         "time": safety.get("duration_s"), "error": safety.get("goal_error_m")}]
        res["min_clearance_m"] = safety.get("min_clearance_m")
        res["contact"] = safety.get("contact")
    res["ok"] = bool(res["goals"]) and all(g["ok"] for g in res["goals"])
    rows = []
    for path in glob.glob(os.path.join(d, "trajectory_*.csv")):
        with open(path) as f:
            rows = [(float(r["t"]), float(r["gt_x"]), float(r["gt_y"]), float(r["gt_yaw"]))
                    for r in csv.DictReader(f)]
        break
    crab = crab_angles(rows[::5])
    res["crab_p50_deg"] = percentile(crab, 50)
    res["crab_over30"] = (sum(1 for c in crab if c > 30) / len(crab)) if crab else None
    errors = Counter()
    try:
        with open(os.path.join(d, "launch.log"), errors="replace") as f:
            for line in f:
                if "sending signal 'SIGINT'" in line or "user interrupted" in line:
                    break       # kapanis (deneme bitti): sonraki 'process has died' satirlari sayilmaz
                if "[ERROR]" in line:
                    errors[line.split("]: ", 1)[-1].strip()[:80]] += 1
    except OSError:
        pass
    res["errors"] = dict(errors)
    return res


def wait_for(path, text, deadline, proc=None):
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            with open(path, errors="replace") as f:
                if text in f.read():
                    return True
        except OSError:
            pass
        time.sleep(3)
    return False


def stop_group(proc):
    if proc.poll() is not None:
        return
    for sig, wait in ((signal.SIGINT, 15), (signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(wait)
            return
        except subprocess.TimeoutExpired:
            continue


def run_trial(d, launch_args, done, client, timeout):
    os.makedirs(d, exist_ok=True)
    log = open(os.path.join(d, "launch.log"), "w")
    launch = subprocess.Popen(["ros2", "launch", *launch_args, "gui:=false", f"out_dir:={d}"],
                              stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    deadline = time.monotonic() + timeout
    cl = None
    try:
        if client:
            if not wait_for(os.path.join(d, "launch.log"), READY_TEXT, deadline, launch):
                return
            with open(os.path.join(d, "client.log"), "w") as clog:
                cl = subprocess.Popen(shlex.split(client.format(dir=d)), stdout=clog,
                                      stderr=subprocess.STDOUT, start_new_session=True)
                try:
                    cl.wait(max(1.0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    pass
        else:
            wait_for(os.path.join(d, "launch.log"), done, deadline, launch)
        time.sleep(3)
    finally:
        if cl is not None:
            stop_group(cl)
        stop_group(launch)
        log.close()
        # kapanmayan gz sunucusu bir sonraki denemeyi bozar
        subprocess.run(["pkill", "-9", "-f", "gz sim"], check=False)
        time.sleep(3)


def fmt(v, scale=1.0, nd=1):
    return "-" if v is None else f"{v * scale:.{nd}f}"


def write_summary(base, name, args, trials):
    s = summarize(trials)
    clear = [t["min_clearance_m"] for t in trials if t.get("min_clearance_m") is not None]
    crab = [t["crab_p50_deg"] for t in trials if t.get("crab_p50_deg") is not None]
    errors = Counter()
    for t in trials:
        errors.update(t.get("errors", {}))
    s.update({
        "name": name,
        "launch": " ".join(args),
        "contacts": sum(1 for t in trials if t.get("contact")),
        "min_clearance_m": {"min": min(clear) if clear else None, "p50": percentile(clear, 50)},
        "crab_p50_deg": {"p50": percentile(crab, 50), "max": max(crab) if crab else None},
        "error_lines": dict(errors.most_common(8)),
        "per_trial": trials,
    })
    with open(os.path.join(base, "summary.yaml"), "w") as f:
        yaml.safe_dump(s, f, sort_keys=False, allow_unicode=True)
    md = [f"# {name}", "", f"`ros2 launch {' '.join(args)}`", "",
          "| Deneme | Hedef | Hedef suresi p50 / p95 (s) | Varis hatasi p50 / p95 / maks (cm) | Capraz aci p50 (derece) |",
          "|---|---|---|---|---|",
          f"| {s['trials_ok']}/{s['trials']} | {s['goals_ok']}/{s['goals']} | "
          f"{fmt(s['goal_time_s']['p50'])} / {fmt(s['goal_time_s']['p95'])} | "
          f"{fmt(s['arrival_error_m']['p50'], 100)} / {fmt(s['arrival_error_m']['p95'], 100)} / "
          f"{fmt(s['arrival_error_m']['max'], 100)} | {fmt(s['crab_p50_deg']['p50'])} |", ""]
    if clear:
        md += [f"Engel boslugu: en kucuk {min(clear):.2f} m, medyan {percentile(clear, 50):.2f} m; "
               f"temas {s['contacts']}/{s['trials']}.", ""]
    md += ["Deneme basina:", ""]
    for i, t in enumerate(trials, 1):
        goals = " ".join(("+" if g["ok"] else "x") for g in t["goals"]) or "sonuc yok"
        extra = f", bosluk {t['min_clearance_m']:.2f} m" if t.get("min_clearance_m") is not None else ""
        md.append(f"* {i}: {'tamam' if t['ok'] else 'BASARISIZ'} [{goals}]{extra}, ERROR {sum(t['errors'].values())}")
    if errors:
        md += ["", "En sik ERROR satirlari:", ""] + [f"* {n} x `{k}`" for k, n in errors.most_common(8)]
    with open(os.path.join(base, "summary.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    return s


def main():
    argv = sys.argv[1:]
    if "--" not in argv:
        sys.exit(__doc__)
    i = argv.index("--")
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--out", required=True)
    ap.add_argument("--done", default="NAV_MISSION_DONE", help="launch.log'da bitisi gosteren metin")
    ap.add_argument("--client", default="", help="Nav2 hazir olunca calisan komut; {dir} deneme dizini")
    ap.add_argument("--timeout", type=float, default=1200.0, help="deneme basina duvar saati siniri (s)")
    a = ap.parse_args(argv[:i])
    launch_args = argv[i + 1:]
    if subprocess.run(["pgrep", "-f", "gz sim"], capture_output=True).returncode == 0:
        sys.exit("Zaten calisan bir Gazebo var; denemeler her seferinde onu kapatir. Once: pkill -9 -f 'gz sim'")
    base = os.path.join(os.path.abspath(os.path.expanduser(a.out)), a.name)
    os.makedirs(base, exist_ok=True)
    trials = []
    for k in range(1, a.n + 1):
        d = os.path.join(base, f"trial_{k:02d}")
        t0 = time.monotonic()
        run_trial(d, launch_args, a.done, a.client, a.timeout)
        r = trial_result(d)
        trials.append(r)
        print(f"[{a.name}] deneme {k}/{a.n}: {'tamam' if r['ok'] else 'BASARISIZ'} "
              f"({sum(g['ok'] for g in r['goals'])}/{len(r['goals'])}), {time.monotonic() - t0:.0f} s", flush=True)
        write_summary(base, a.name, launch_args, trials)
    s = write_summary(base, a.name, launch_args, trials)
    print(f"[{a.name}] {s['trials_ok']}/{s['trials']} deneme, {s['goals_ok']}/{s['goals']} hedef -> "
          f"{os.path.join(base, 'summary.md')}", flush=True)


if __name__ == "__main__":
    main()
