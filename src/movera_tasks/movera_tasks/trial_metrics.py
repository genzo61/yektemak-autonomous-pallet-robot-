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
