"""Filo zekasi modelleri: ETA regresyonu, talep tahmini, anomali tespiti, batarya sagligi, filo boyutlandirma.

Girdiler duz sozluklerdir (gorev kayitlari, telemetri sayaclari); cekirdege ya da kalicilik katmanina
bagimli degildir, bu yuzden sentetik veriyle de test edilebilir.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import numpy as np

from movera_fleet.intelligence.ml import (
    HoltWinters,
    Ridge,
    kfold_eval,
    linear_trend,
    mmc_metrics,
    robust_z,
    seasonal_naive,
)
from movera_fleet.intelligence.telemetry import RobotCounters

ZONES = ("inbound", "storage", "production", "outbound")
MIN_ETA_SAMPLES = 20
HOUR = 3600.0
DAY = 86400.0


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class StationGeo:
    x: float
    y: float
    zone: str | None


def completed(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sure bilgisi tam olan tamamlanmis tasima gorevleri."""
    out = []
    for t in tasks:
        if t.get("kind", "transport") != "transport" or t.get("state") != "done":
            continue
        c, s, f = t.get("created_at"), t.get("started_at"), t.get("finished_at")
        if c and s and f and f > s >= c:
            out.append(t)
    return out


# ---------------------------------------------------------------------- ETA
class EtaModel:
    """Gorev yurutme suresi (baslangic -> teslim) icin ridge regresyon.

    Ozellikler: alma-birakma mesafesi, alma/birakma bolgesi (one-hot), oncelik, gunun saati (sin/cos).
    Robot kimligi bilerek ozellik degil: robot basina artiklar (gercek - tahmin) yavaslayan robotu ortaya cikarir.
    """

    FEATURES = (
        ["distance_m"]
        + [f"pick_{z}" for z in ZONES]
        + [f"drop_{z}" for z in ZONES]
        + ["priority", "hour_sin", "hour_cos"]
    )

    def __init__(self, stations: dict[str, StationGeo], alpha: float = 1.0):
        self.stations = stations
        self.alpha = alpha
        self.model: Ridge | None = None
        self.metrics: dict[str, Any] = {"status": "insufficient_data", "samples": 0}
        self.mean_wait = 0.0
        self.mean_exec = 0.0
        self.residual_sd = 0.0

    def features(self, t: dict[str, Any], when: float | None = None) -> list[float] | None:
        a, b = self.stations.get(str(t.get("pick"))), self.stations.get(str(t.get("drop")))
        if a is None or b is None:
            return None
        when = when or t.get("started_at") or t.get("created_at") or 0.0
        hour = (when % DAY) / HOUR
        return (
            [math.hypot(a.x - b.x, a.y - b.y)]
            + [1.0 if a.zone == z else 0.0 for z in ZONES]
            + [1.0 if b.zone == z else 0.0 for z in ZONES]
            + [float(t.get("priority", 5) or 5), math.sin(2 * math.pi * hour / 24), math.cos(2 * math.pi * hour / 24)]
        )

    def fit(self, tasks: list[dict[str, Any]]) -> EtaModel:
        rows, ys, waits = [], [], []
        for t in completed(tasks):
            f = self.features(t)
            if f is None:
                continue
            rows.append(f)
            ys.append(t["finished_at"] - t["started_at"])
            waits.append(t["started_at"] - t["created_at"])
        n = len(ys)
        self.metrics = {"status": "insufficient_data", "samples": n, "min_samples": MIN_ETA_SAMPLES}
        if n < MIN_ETA_SAMPLES:
            self.model = None
            return self
        X, y = np.array(rows), np.array(ys)
        cv = kfold_eval(X, y, self.alpha)
        self.model = Ridge(self.alpha).fit(X, y)
        resid = y - self.model.predict(X)
        self.residual_sd = float(np.std(resid))
        self.mean_exec = float(y.mean())
        self.mean_wait = float(np.mean(waits))
        assert self.model.coef is not None
        weights = np.abs(self.model.coef)
        total = float(weights.sum()) or 1.0
        ranked = sorted(zip(self.FEATURES, weights, strict=True), key=lambda kv: -float(kv[1]))
        importance = [{"feature": name, "weight": round(float(w) / total, 3)} for name, w in ranked]
        self.metrics = {
            "status": "ok",
            "samples": n,
            "mae_s": round(cv["mae"], 1),
            "baseline_mae_s": round(cv["baseline_mae"], 1),
            "improvement": round(1 - cv["mae"] / cv["baseline_mae"], 3) if cv["baseline_mae"] > 0 else 0.0,
            "r2": round(cv["r2"], 3),
            "mean_exec_s": round(self.mean_exec, 1),
            "mean_wait_s": round(self.mean_wait, 1),
            "importance": importance[:6],
        }
        return self

    def predict(self, t: dict[str, Any], when: float | None = None) -> float | None:
        if self.model is None:
            return None
        f = self.features(t, when)
        if f is None:
            return None
        return max(5.0, float(self.model.predict(np.array([f]))[0]))

    def residual_ratios(self, tasks: list[dict[str, Any]]) -> list[tuple[dict[str, Any], float]]:
        """(gorev, gercek/tahmin) ciftleri."""
        out = []
        for t in completed(tasks):
            p = self.predict(t)
            if p:
                out.append((t, (t["finished_at"] - t["started_at"]) / p))
        return out


# ---------------------------------------------------------------------- talep tahmini
class DemandForecaster:
    """Saatlik siparis sayisi tahmini: gunluk mevsimsellikli Holt-Winters; az veride mevsimsel naif."""

    def __init__(self, season: int = 24):
        self.season = season

    @staticmethod
    def hourly_counts(tasks: list[dict[str, Any]], since: float, until: float) -> tuple[list[float], np.ndarray]:
        start = math.floor(since / HOUR) * HOUR
        hours = [start + i * HOUR for i in range(int(math.ceil((until - start) / HOUR)))]
        counts = np.zeros(len(hours))
        for t in tasks:
            if t.get("kind", "transport") != "transport":
                continue
            c = t.get("created_at")
            if c and start <= c < start + len(hours) * HOUR:
                counts[int((c - start) // HOUR)] += 1
        return hours, counts

    def _holt_winters(self, y: np.ndarray, t: np.ndarray, future: np.ndarray) -> tuple[np.ndarray, float]:
        model = HoltWinters(season=self.season).fit(y)
        return model.forecast(len(future)), model.resid_sd

    @staticmethod
    def _profile_features(t: np.ndarray) -> np.ndarray:
        """Gunun saati one-hot + hafta sonu x saat etkilesimi (hafta ici / hafta sonu profilleri)."""
        hour = ((t % DAY) // HOUR).astype(int)
        weekend = (((t // DAY) + 3) % 7 >= 5).astype(float)  # 1970-01-01 Persembe
        onehot = np.eye(24)[hour]
        return np.hstack([onehot, onehot * weekend[:, None], weekend[:, None]])

    def _profile(self, y: np.ndarray, t: np.ndarray, future: np.ndarray) -> tuple[np.ndarray, float]:
        X = self._profile_features(t)
        model = Ridge(alpha=0.5).fit(X, y)
        resid = y - model.predict(X)
        return model.predict(self._profile_features(future)), float(np.std(resid))

    def _naive(self, y: np.ndarray, t: np.ndarray, future: np.ndarray) -> tuple[np.ndarray, float]:
        m = self.season
        diff = y[m:] - y[:-m]
        return seasonal_naive(y, m, len(future)), float(np.std(diff)) if len(diff) else 0.0

    def run(
        self, tasks: list[dict[str, Any]], now: float, horizon: int = 24, lookback_days: int = 14
    ) -> dict[str, Any]:
        hours, counts = self.hourly_counts(tasks, now - lookback_days * DAY, now)
        # Ilk siparisten onceki bos saatler (sistem henuz calismiyorken) modele girmesin
        nz = np.nonzero(counts)[0]
        if len(nz):
            hours, counts = hours[nz[0] :], counts[nz[0] :]
        else:
            hours, counts = [], np.zeros(0)
        # Son (yarim) saat egitime girmez
        hist_h, hist = hours[:-1], counts[:-1]
        next_hour = hours[-1] if hours else math.floor(now / HOUR) * HOUR
        future = [next_hour + i * HOUR for i in range(horizon)]
        m = self.season
        result: dict[str, Any] = {
            "history": [{"hour": iso(h), "orders": int(c)} for h, c in zip(hist_h[-48:], hist[-48:], strict=True)],
            "horizon_h": horizon,
        }
        if len(hist) < 2 * m:
            mean = float(hist.mean()) if len(hist) else 0.0
            result.update(
                method="mean",
                status="insufficient_data",
                forecast=[
                    {"hour": iso(h), "orders": round(mean, 2), "low": 0.0, "high": round(mean * 2, 2)} for h in future
                ],
            )
            return result
        hist_t = np.array(hist_h, dtype=float)
        fut_t = np.array(future, dtype=float)
        # Aday modeller son gun disarida birakilarak geri test edilir; en dusuk MAE'li secilir ve tum veriyle
        # yeniden egitilir (kucuk olcekli otomatik model secimi).
        candidates: dict[str, Callable[[np.ndarray, np.ndarray, np.ndarray], tuple[np.ndarray, float]]] = {
            "holt_winters": self._holt_winters,
            "profile_regression": self._profile,
            "seasonal_naive": self._naive,
        }
        backtest: dict[str, float] = {}
        if len(hist) >= 3 * m:
            train, test = hist[:-m], hist[-m:]
            for name, fn in candidates.items():
                bt, _ = fn(train, hist_t[:-m], hist_t[-m:])
                backtest[name] = round(float(np.mean(np.abs(test - np.clip(bt, 0, None)))), 2)
            method = min(backtest, key=lambda k: backtest[k])
        else:
            method = "holt_winters"
        pred, sd = candidates[method](hist, hist_t, fut_t)
        pred = np.clip(pred, 0, None)
        band = 1.2816 * sd  # %80 tahmin araligi
        peak_i = int(np.argmax(pred))
        result.update(
            method=method,
            status="ok",
            forecast=[
                {
                    "hour": iso(h),
                    "orders": round(float(p), 2),
                    "low": round(max(0.0, float(p) - band), 2),
                    "high": round(float(p) + band, 2),
                }
                for h, p in zip(future, pred, strict=True)
            ],
            total_next_24h=round(float(pred[:24].sum()), 1),
            peak={"hour": iso(future[peak_i]), "orders": round(float(pred[peak_i]), 2)},
            backtest=backtest or None,
        )
        return result


# ---------------------------------------------------------------------- robot ozellikleri (gunluk)
def drain_rate(series: list[tuple[float, float, str]], since: float, until: float) -> float | None:
    """Gorevdeyken batarya tuketimi (%/saat). Ardisik 'busy' ornekleri arasindaki dususler toplanir."""
    drop = 0.0
    dur = 0.0
    prev: tuple[float, float, str] | None = None
    for s in series:
        if not (since <= s[0] < until):
            prev = s if s[0] < since else prev
            continue
        if prev is not None and prev[2] == "busy" and s[2] == "busy":
            dt = s[0] - prev[0]
            db = prev[1] - s[1]
            if 0 < dt <= 600 and db >= 0:
                drop += db
                dur += dt
        prev = s
    if dur < 0.25 * HOUR:
        return None
    return drop / (dur / HOUR)


def daily_robot_features(
    robot: str,
    tasks: list[dict[str, Any]],
    ratios: list[tuple[dict[str, Any], float]],
    counters: RobotCounters | None,
    day_start: float,
) -> dict[str, float | None]:
    day_end = day_start + DAY
    mine = [t for t in tasks if t.get("robot") == robot and day_start <= (t.get("finished_at") or 0) < day_end]
    done = sum(1 for t in mine if t.get("state") == "done")
    failed = sum(1 for t in mine if t.get("state") == "failed")
    r = [v for t, v in ratios if t.get("robot") == robot and day_start <= t["finished_at"] < day_end]
    series = list(counters.series) if counters else []
    return {
        "exec_ratio": float(np.median(r)) if len(r) >= 3 else None,
        "failure_rate": failed / (done + failed) if done + failed >= 3 else None,
        "drain_rate": drain_rate(series, day_start, day_end),
        "tasks": float(done),
    }


FEATURE_INFO = {
    "exec_ratio": ("Gorev suresi / ETA tahmini", 0.05, "gorevleri beklenenden yavas tamamliyor", "beklenenden hizli"),
    "failure_rate": ("Basarisiz gorev orani", 0.03, "basarisiz gorev orani yukseldi", "basarisizlik azaldi"),
    "drain_rate": ("Gorevde batarya tuketimi (%/saat)", 1.0, "batarya normalden hizli tukeniyor", "tuketim dustu"),
}


class AnomalyDetector:
    """Robot basina gunluk ozelliklerin dayanikli z skoru.

    Her ozellik iki referansa gore puanlanir: robotun kendi onceki gunleri (zaman icinde bozulma) ve ayni
    gun filodaki diger robotlar (en az 3 robot varsa). Skor = en buyuk |z|; 3.0 ustu anomali, 2.0 ustu uyari.
    """

    def __init__(self, days: int = 7, threshold: float = 3.0, warn: float = 2.0):
        self.days = days
        self.threshold = threshold
        self.warn = warn

    def run(
        self,
        robots: list[str],
        tasks: list[dict[str, Any]],
        ratios: list[tuple[dict[str, Any], float]],
        counters: dict[str, RobotCounters],
        now: float,
    ) -> list[dict[str, Any]]:
        today = math.floor(now / DAY) * DAY
        # Bugun yeterince veri yoksa (gece yarisi hemen sonrasi) son tam gun degerlendirilir
        days = [today - i * DAY for i in range(self.days, -1, -1)]
        table: dict[str, dict[float, dict[str, float | None]]] = {
            r: {d: daily_robot_features(r, tasks, ratios, counters.get(r), d) for d in days} for r in robots
        }
        eval_day = today
        if all(table[r][today]["tasks"] in (None, 0.0) for r in robots) and len(days) > 1:
            eval_day = days[-2]
        out = []
        for r in robots:
            cur = table[r][eval_day]
            findings: list[dict[str, Any]] = []
            score = 0.0
            for key, (label, floor, up_text, down_text) in FEATURE_INFO.items():
                v = cur.get(key)
                if v is None:
                    continue
                own = [table[r][d][key] for d in days if d < eval_day and table[r][d][key] is not None]
                peers = [table[p][eval_day][key] for p in robots if p != r and table[p][eval_day][key] is not None]
                zs = []
                if len(own) >= 3:
                    zs.append(("own", robust_z(v, np.array(own, dtype=float), floor)))
                if len(peers) >= 2:
                    zs.append(("fleet", robust_z(v, np.array(peers, dtype=float), floor)))
                if not zs:
                    continue
                ref, z = max(zs, key=lambda kv: abs(kv[1]))
                score = max(score, abs(z))
                if abs(z) >= self.warn:
                    findings.append(
                        {
                            "feature": key,
                            "label": label,
                            "value": round(float(v), 3),
                            "baseline": round(
                                float(np.median(np.array(own if ref == "own" else peers, dtype=float))), 3
                            ),
                            "z": round(float(z), 2),
                            "reference": ref,
                            "text": up_text if z > 0 else down_text,
                        }
                    )
            level = "anomaly" if score >= self.threshold else "warning" if score >= self.warn else "normal"
            out.append(
                {
                    "robot": r,
                    "score": round(score, 2),
                    "level": level,
                    "day": iso(eval_day)[:10],
                    "findings": sorted(findings, key=lambda f: -abs(f["z"])),
                    "trend": [
                        {
                            "day": iso(d)[:10],
                            **{k: (round(float(v), 3) if v is not None else None) for k, v in table[r][d].items()},
                        }
                        for d in days
                    ],
                }
            )
        return sorted(out, key=lambda a: -a["score"])


# ---------------------------------------------------------------------- batarya sagligi
class BatteryHealth:
    """Gunluk gorev-ici tuketim hizindan saglik (SoH) tahmini ve egilimi.

    SoH ~ referans tuketim / guncel tuketim (ayni is icin daha hizli bosalan batarya kapasite kaybetmistir).
    Referans: filodaki en iyi robotun ilk gunlerinin medyani. Egilim dogrusal; %80 esigine kalan gun tahmin edilir.
    """

    def __init__(self, days: int = 14, eol: float = 80.0):
        self.days = days
        self.eol = eol

    def run(self, robots: list[str], counters: dict[str, RobotCounters], now: float) -> list[dict[str, Any]]:
        today = math.floor(now / DAY) * DAY
        days = [today - i * DAY for i in range(self.days - 1, -1, -1)]
        rates: dict[str, list[tuple[float, float]]] = defaultdict(list)
        for r in robots:
            series = list(counters[r].series) if r in counters else []
            for d in days:
                v = drain_rate(series, d, d + DAY)
                if v is not None and v > 0:
                    rates[r].append((d, v))
        early = [float(np.median([v for _, v in rates[r][:3]])) for r in robots if len(rates[r]) >= 3]
        reference = min(early) if early else None
        out = []
        for r in robots:
            c = counters.get(r)
            item: dict[str, Any] = {
                "robot": r,
                "cycles": c.cycles if c else 0,
                "soh": None,
                "trend_per_day": None,
                "days_to_eol": None,
                "status": "insufficient_data",
                "history": [],
            }
            pts = rates.get(r, [])
            if reference and len(pts) >= 3:
                soh = [(d, min(100.0, 100.0 * reference / v)) for d, v in pts]
                xs = np.array([(d - days[0]) / DAY for d, _ in soh])
                ys = np.array([s for _, s in soh])
                slope, intercept, r2 = linear_trend(xs, ys)
                current = float(np.median(ys[-2:]))
                item["soh"] = round(current, 1)
                item["trend_per_day"] = round(slope, 2)
                if slope < -0.05 and current > self.eol:
                    item["days_to_eol"] = round((current - self.eol) / -slope, 1)
                item["status"] = (
                    "replace"
                    if current <= self.eol
                    else "watch"
                    if current < 88 or (item["days_to_eol"] or 1e9) < 30
                    else "good"
                )
                item["history"] = [{"day": iso(d)[:10], "soh": round(s, 1)} for d, s in soh]
                item["fit_r2"] = round(r2, 3)
            out.append(item)
        return out


# ---------------------------------------------------------------------- filo boyutlandirma
def fleet_sizing(
    rate_per_h: float,
    service_s: float,
    availability: float,
    target_wait_s: float,
    max_robots: int,
    current: int,
    max_utilization: float = 0.85,
) -> dict[str, Any]:
    """M/M/c (Erlang C) ile robot sayisina gore kullanim ve bekleme. Robot basina etkin hizmet hizi
    = (3600 / ortalama gorev suresi) * kullanilabilirlik (sarj ve bakim payi)."""
    lam = max(rate_per_h, 0.0) / HOUR
    mu = (1.0 / max(service_s, 1.0)) * max(min(availability, 1.0), 0.05)
    rows = []
    recommended = None
    for c in range(1, max_robots + 1):
        m = mmc_metrics(lam, mu, c, target_wait_s)
        util = float(m["utilization"] or 0.0)
        wait = m["mean_wait"]
        ok = wait is not None and wait <= target_wait_s and util <= max_utilization
        if ok and recommended is None:
            recommended = c
        rows.append(
            {
                "robots": c,
                "utilization": round(min(util, 9.99), 3),
                "p_wait": round(float(m["p_wait"] or 0), 3),
                "mean_wait_s": round(wait, 1) if wait is not None else None,
                "p_wait_over_target": round(float(m["p_wait_over_target"] or 0), 3),
                "meets_target": ok,
            }
        )
    return {
        "rate_per_h": round(rate_per_h, 2),
        "service_s": round(service_s, 1),
        "availability": round(availability, 3),
        "target_wait_s": target_wait_s,
        "max_utilization": max_utilization,
        "current_robots": current,
        "recommended_robots": recommended,
        "table": rows,
    }
