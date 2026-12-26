"""Deneme olcumleri (ROS'suz): guvenlik mesafesi, govde hizalamasi ve tekrarli deneme ozetleri.

tools/safety_check.py ve tools/run_trials.py bunlari kullanir; birim testli.
"""

import math


def wrap(a):
    return (a + math.pi) % (2.0 * math.pi) - math.pi


def rect_circle_clearance(rx, ry, ryaw, half_l, half_w, cx, cy, r):
    """Yonlu dikdortgen (robot govdesi) ile daire (engel) arasindaki bosluk, m. <= 0 temas demek."""
    c, s = math.cos(ryaw), math.sin(ryaw)
    dx, dy = cx - rx, cy - ry
    lx, ly = c * dx + s * dy, -s * dx + c * dy          # daire merkezi govde cercevesinde
    qx, qy = abs(lx) - half_l, abs(ly) - half_w
    outside = math.hypot(max(qx, 0.0), max(qy, 0.0))
    inside = min(max(qx, qy), 0.0)
    return outside + inside - r


def crab_angles(samples, min_speed=0.3):
    """Govde ile hareket yonu arasindaki aci (derece, 0..90; ileri / geri fark etmez).

    samples: (t, x, y, yaw) dizisi, zamana gore sirali. Hiz min_speed'in altindaki araliklar atlanir.
    """
    out = []
    for (t0, x0, y0, yaw0), (t1, x1, y1, _) in zip(samples, samples[1:]):
        dt = t1 - t0
        if dt <= 0.0 or math.hypot(x1 - x0, y1 - y0) / dt < min_speed:
            continue
        a = abs(math.degrees(wrap(math.atan2(y1 - y0, x1 - x0) - yaw0)))
        out.append(min(a, 180.0 - a))
    return out


def percentile(values, q):
    """Dogrusal aradegerli yuzdelik (q: 0..100). Bos liste -> None."""
    v = sorted(values)
    if not v:
        return None
    k = (len(v) - 1) * q / 100.0
    lo = math.floor(k)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def summarize(trials):
    """Tekrarli deneme ozeti.

    trials: her deneme icin {"ok": bool, "goals": [{"ok": bool, "time": s, "error": m}, ...]}
    Donus: deneme ve hedef basari oranlari, basarili hedeflerde sure ve varis hatasi yuzdelikleri.
    """
    goals = [g for t in trials for g in t.get("goals", [])]
    good = [g for g in goals if g.get("ok")]
    times = [g["time"] for g in good if g.get("time") is not None]
    errors = [g["error"] for g in good if g.get("error") is not None]
    trial_times = [sum(g.get("time") or 0.0 for g in t.get("goals", [])) for t in trials if t.get("ok")]

    def pct(v):
        return {"p50": percentile(v, 50), "p95": percentile(v, 95), "max": max(v) if v else None}
    return {
        "trials": len(trials),
        "trials_ok": sum(1 for t in trials if t.get("ok")),
        "goals": len(goals),
        "goals_ok": len(good),
        "goal_time_s": pct(times),
        "arrival_error_m": pct(errors),
        "trial_time_s": pct(trial_times),
    }


FLEET_FINAL = ("done", "failed", "cancelled")
FLEET_OUTCOMES = ("done", "failed", "cancelled", "timed_out", "rejected", "missing")


def fleet_trial(result, plan=None):
    """fleet_result.yaml (movera_fleet_bridge order_client) dogrulamasi.

    result: dosyanin icerigi. plan: beklenen siparisler ({"orders", "expect_rejected"}; saha filo
    yaml'i ya da out_dir/fleet_layout.yaml), verilirse sonucta hic gorunmeyen teslimatlar da bulunur.
    Ozet alanlarina guvenilmez: sayilar listelerden yeniden hesaplanir, uyusmazlik hatadir.

    Donus: {"ok", "goals": [...], "fleet": {sonuc sayilari, ret sayilari}, "problems": [...]}
    """
    problems = []
    if not isinstance(result, dict):
        return {"ok": False, "goals": [], "fleet": {}, "problems": ["fleet_result: okunamadi ya da sozluk degil"]}
    need = ("orders", "done", "rejections", "rejections_ok", "ok", "order_list", "rejection_list")
    lack = [k for k in need if k not in result]
    if lack:
        problems.append(f"fleet_result: eksik alan {', '.join(lack)}")

    def rows(key):
        v = result.get(key)
        if not isinstance(v, list) or not all(isinstance(r, dict) and r.get("ref") for r in v):
            if key in result:
                problems.append(f"fleet_result: {key} gecersiz")
            return []
        return v
    orders, rejections = rows("order_list"), rows("rejection_list")
    plan = plan if isinstance(plan, dict) else {}
    counts = dict.fromkeys(FLEET_OUTCOMES, 0)
    goals = []

    def add(ref, outcome, o):
        counts[outcome] += 1
        start, end = o.get("accepted_s"), o.get("finished_s")
        goals.append({"ok": outcome == "done", "ref": ref, "outcome": outcome, "robot": o.get("robot"),
                      "time": end - start if outcome == "done" and None not in (start, end) else None,
                      "error": None, "message": o.get("message") or "", "failure_code": o.get("failure_code")})
    for o in orders:
        st = o.get("state")
        if st in FLEET_FINAL:
            if st == "done" and not (o.get("id") and o.get("robot")):
                problems.append(f"{o['ref']}: 'done' ama siparis kimligi ya da robotu yok")
            add(o["ref"], st, o)
        else:
            add(o["ref"], "rejected" if st == "rejected" or not o.get("id") else "timed_out", o)
    seen = [o["ref"] for o in orders]
    if len(set(seen)) != len(seen):
        problems.append("order_list: ayni siparis birden fazla")
    for o in plan.get("orders") or []:
        if o["external_ref"] not in seen:
            add(o["external_ref"], "missing", {})
    rej_ok = sum(1 for r in rejections if r.get("expected") and r.get("expected") == r.get("got"))
    unexpected = [r["ref"] for r in rejections if not r.get("expected") or r.get("expected") != r.get("got")]
    missing_rej = [o["external_ref"] for o in plan.get("expect_rejected") or []
                   if o["external_ref"] not in [r["ref"] for r in rejections]]
    for ref in unexpected:
        problems.append(f"{ref}: beklenen ret gelmedi")
    for ref in missing_rej:
        problems.append(f"{ref}: ret denemesi sonucta yok")
    if not goals:
        problems.append("hic siparis yok")
    all_ok = bool(goals) and all(g["ok"] for g in goals) and not unexpected
    for key, val in (("orders", len(orders)), ("done", counts["done"]), ("rejections", len(rejections)),
                     ("rejections_ok", rej_ok)):
        if key in result and (isinstance(result[key], bool) or result[key] != val):
            problems.append(f"{key}: ozet {result[key]}, liste {val}")
    if "ok" in result and result["ok"] is not True and all_ok:
        problems.append("ok: ozet basarisiz, liste basarili")
    if result.get("ok") is True and not all_ok:
        problems.append("ok: ozet basarili, liste basarisiz")
    return {"ok": all_ok and not problems, "goals": goals, "problems": problems,
            "fleet": {**counts, "rejections_expected": rej_ok, "rejections_wrong": len(unexpected) + len(missing_rej),
                      "robots": sorted({g["robot"] for g in goals if g["ok"] and g["robot"]})}}
