"""Kucuk, bagimliliksiz (sadece numpy) istatistik ve makine ogrenmesi yapitaslari.

scikit-learn yerine bilerek elle yazildi: modeller kucuk (birkac bin ornek), egitim milisaniyeler surer,
Docker imaji hafif kalir ve her formul burada okunabilir.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

Array = NDArray[np.float64]


# ---------------------------------------------------------------------- dogrusal model
@dataclass
class Ridge:
    """L2 duzenlilestirilmis dogrusal regresyon (ozellikler standartlastirilir, kesisim cezalanmaz)."""

    alpha: float = 1.0
    coef: Array | None = None
    intercept: float = 0.0
    mean: Array | None = None
    scale: Array | None = None

    def fit(self, X: Array, y: Array) -> Ridge:
        X = np.asarray(X, dtype=float)
        y = np.asarray(y, dtype=float)
        self.mean = X.mean(axis=0)
        sd = X.std(axis=0)
        self.scale = np.where(sd > 1e-9, sd, 1.0)
        Z = (X - self.mean) / self.scale
        y_mean = float(y.mean())
        A = Z.T @ Z + self.alpha * np.eye(Z.shape[1])
        self.coef = np.linalg.solve(A, Z.T @ (y - y_mean))
        self.intercept = y_mean
        return self

    def predict(self, X: Array) -> Array:
        assert self.coef is not None and self.mean is not None and self.scale is not None
        Z = (np.asarray(X, dtype=float) - self.mean) / self.scale
        return Z @ self.coef + self.intercept


def r2_score(y: Array, pred: Array) -> float:
    ss_res = float(np.sum((y - pred) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    return 1.0 - ss_res / ss_tot if ss_tot > 1e-12 else 0.0


def kfold_eval(X: Array, y: Array, alpha: float = 1.0, k: int = 5, seed: int = 7) -> dict[str, float]:
    """K-katli capraz dogrulama: model ve taban cizgisi (egitim ortalamasi) icin MAE, model icin R2."""
    n = len(y)
    k = max(2, min(k, n))
    idx = np.random.default_rng(seed).permutation(n)
    folds = np.array_split(idx, k)
    pred = np.empty(n)
    base = np.empty(n)
    for f in folds:
        train = np.setdiff1d(idx, f, assume_unique=True)
        m = Ridge(alpha).fit(X[train], y[train])
        pred[f] = m.predict(X[f])
        base[f] = y[train].mean()
    return {
        "mae": float(np.mean(np.abs(y - pred))),
        "baseline_mae": float(np.mean(np.abs(y - base))),
        "r2": r2_score(y, pred),
    }


def linear_trend(x: Array, y: Array) -> tuple[float, float, float]:
    """En kucuk kareler dogrusu: (egim, kesisim, R2)."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if len(x) < 2 or float(np.ptp(x)) < 1e-12:
        return 0.0, float(y.mean()) if len(y) else 0.0, 0.0
    slope, intercept = np.polyfit(x, y, 1)
    return float(slope), float(intercept), r2_score(y, slope * x + intercept)


# ---------------------------------------------------------------------- zaman serisi
@dataclass
class HoltWinters:
    """Toplamsal Holt-Winters (seviye + egilim + mevsim). Parametreler kucuk bir izgarada bir adim
    ileri hata kareleri toplami en kucuk olacak sekilde secilir."""

    season: int = 24
    alpha: float = 0.3
    beta: float = 0.01
    gamma: float = 0.2
    level: float = 0.0
    trend: float = 0.0
    seasonals: Array | None = None
    resid_sd: float = 0.0
    n: int = 0

    def _run(self, y: Array, a: float, b: float, g: float) -> tuple[float, float, Array, Array]:
        m = self.season
        level = float(np.mean(y[:m]))
        trend = float((np.mean(y[m : 2 * m]) - np.mean(y[:m])) / m) if len(y) >= 2 * m else 0.0
        seas = np.array(y[:m], dtype=float) - level
        fitted = np.empty(len(y))
        for t, obs in enumerate(y):
            s = seas[t % m]
            fitted[t] = level + trend + s
            prev = level
            level = a * (obs - s) + (1 - a) * (level + trend)
            trend = b * (level - prev) + (1 - b) * trend
            seas[t % m] = g * (obs - level) + (1 - g) * s
        return level, trend, seas, fitted

    def fit(self, y: Array) -> HoltWinters:
        y = np.asarray(y, dtype=float)
        if len(y) < 2 * self.season:
            raise ValueError("en az iki mevsimlik veri gerekli")
        best: tuple[float, float, float, float] | None = None
        for a in (0.05, 0.15, 0.3, 0.5):
            for b in (0.0, 0.01, 0.05):
                for g in (0.05, 0.15, 0.3):
                    *_, fitted = self._run(y, a, b, g)
                    sse = float(np.sum((y[self.season :] - fitted[self.season :]) ** 2))
                    if best is None or sse < best[0]:
                        best = (sse, a, b, g)
        assert best is not None
        _, self.alpha, self.beta, self.gamma = best
        self.level, self.trend, self.seasonals, fitted = self._run(y, self.alpha, self.beta, self.gamma)
        resid = y[self.season :] - fitted[self.season :]
        self.resid_sd = float(np.std(resid)) if len(resid) else 0.0
        self.n = len(y)
        return self

    def forecast(self, h: int) -> Array:
        assert self.seasonals is not None
        steps = np.arange(1, h + 1)
        seas = np.array([self.seasonals[(self.n + i - 1) % self.season] for i in steps])
        return self.level + self.trend * steps + seas


def seasonal_naive(y: Array, season: int, h: int) -> Array:
    """Taban cizgisi: bir mevsim onceki deger."""
    y = np.asarray(y, dtype=float)
    return np.array([y[len(y) - season + (i % season)] for i in range(h)])


# ---------------------------------------------------------------------- dayanikli istatistik
def robust_z(value: float, reference: Array, floor: float) -> float:
    """Medyan / MAD tabanli z skoru. `floor`: olcek alt siniri (gurultusuz referansta sonsuz skor olmasin)."""
    ref = np.asarray(reference, dtype=float)
    if len(ref) == 0:
        return 0.0
    med = float(np.median(ref))
    mad = 1.4826 * float(np.median(np.abs(ref - med)))
    return (value - med) / max(mad, floor)


# ---------------------------------------------------------------------- kuyruk teorisi
def erlang_c(lam: float, mu: float, c: int) -> float:
    """M/M/c kuyrugunda gelen isin beklemek zorunda kalma olasiligi (Erlang C). rho >= 1 ise 1."""
    if c <= 0 or mu <= 0:
        return 1.0
    a = lam / mu
    rho = a / c
    if rho >= 1.0:
        return 1.0
    # Sayisal kararlilik icin terimler yinelemeli hesaplanir
    term = 1.0
    total = 1.0
    for k in range(1, c):
        term *= a / k
        total += term
    term *= a / c  # a^c / c!
    top = term / (1 - rho)
    return top / (total + top)


def mmc_metrics(lam: float, mu: float, c: int, target_wait: float) -> dict[str, float | None]:
    """M/M/c ozetleri: kullanim, bekleme olasiligi, ortalama bekleme, P(bekleme > hedef)."""
    rho = lam / (c * mu) if c * mu > 0 else math.inf
    if rho >= 1.0:
        return {"utilization": rho, "p_wait": 1.0, "mean_wait": None, "p_wait_over_target": 1.0}
    pw = erlang_c(lam, mu, c)
    wq = pw / (c * mu - lam)
    p_over = pw * math.exp(-(c * mu - lam) * target_wait)
    return {"utilization": rho, "p_wait": pw, "mean_wait": wq, "p_wait_over_target": p_over}
