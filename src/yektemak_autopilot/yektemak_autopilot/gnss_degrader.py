"""GNSS bozulma surucusu: rtk_model kalitesi -> ArduPilot SITL GPS parametreleri.

ROS'tan bagimsizdir. Bizim RTK modelimiz (bolge kisitlari, duzeltme kopmasi,
yakinsama) FIX/FLOAT/SINGLE/NONE ve sigma uretir. SITL GPS'inin kendi RTK
fix tipi yok (UBLOX hep 3D fix bildirir) ve yatay konumu gurultusuzdur. Bu
yuzden kaliteyi su parametrelerle EKF3'e yansitiriz (Rover-4.7.2 kaynagindan
dogrulandi, libraries/SITL/SIM_GPS.cpp):

  SIM_GPS1_ACC      alicinin bildirdigi yatay dogruluk (m). EKF3 GPS olcum
                    gurultusunu R = constrain(ACC, EK3_POSNE_M_NSE, 100)^2
                    olarak alir -> FLOAT/SINGLE'da belirsizlik gercekten buyur.
  SIM_GPS1_GLTCH_X/Y konum ofseti (DERECE, enlem/boylam). Sigma kadar yavas
                    degisen bir hata uretmek icin kullanilir.
  SIM_GPS1_NUMSATS  uydu sayisi
  SIM_GPS1_ENABLE   0 = sinyal yok (NONE), EKF olu hesapla devam eder

Hepsi calisma aninda degistirilebilir (SITL her GPS guncellemesinde okur).
"""

import math
import random

M_PER_DEG_LAT = 111320.0

# Mod -> (bildirilen dogruluk alt siniri m, ofset carpani)
MODE_TABLE = {
    "FIX": (0.02, 0.0),        # RTK fix: cm, ofset yok
    "FLOAT": (0.25, 1.0),
    "SINGLE": (1.5, 1.0),
}


def meters_to_deg(north_m, east_m, lat_deg):
    dlat = north_m / M_PER_DEG_LAT
    dlon = east_m / (M_PER_DEG_LAT * max(0.1, math.cos(math.radians(lat_deg))))
    return dlat, dlon


class GnssDegrader:
    """Kalite mesajlarindan SITL parametre degisikliklerini uretir.

    update() sadece degisen parametreleri dondurur (MAVLink trafigi az kalsin).
    Ofset, sigma buyuklugunde, tau saniyelik birinci derece Gauss-Markov surec.
    """

    def __init__(self, lat_deg, seed=None, tau=20.0, refresh=2.0, prefix="SIM_GPS1_"):
        self.lat = lat_deg
        self.rng = random.Random(seed)
        self.tau, self.refresh, self.p = tau, refresh, prefix
        self.offset = [0.0, 0.0]          # kuzey, dogu (m)
        self.last_t = None
        self.last_sent = {}
        self.last_offset_t = -1e9

    def target(self, q, t):
        mode = (q or {}).get("mode", "FIX")
        sats = int((q or {}).get("sats") or 0)
        sigma = (q or {}).get("sigma")
        p = self.p
        if mode == "NONE":
            return {p + "ENABLE": 0}
        acc_min, k = MODE_TABLE.get(mode, MODE_TABLE["SINGLE"])
        sigma = float(sigma) if sigma is not None else acc_min
        dt = 0.0 if self.last_t is None else max(0.0, t - self.last_t)
        self.last_t = t
        a = math.exp(-dt / self.tau) if dt > 0 else 1.0
        s = k * sigma
        for i in range(2):
            self.offset[i] = a * self.offset[i] + math.sqrt(max(0.0, 1 - a * a)) * self.rng.gauss(0.0, s)
        if k == 0.0:
            self.offset = [0.0, 0.0]
        out = {p + "ENABLE": 1, p + "ACC": round(max(acc_min, sigma), 3),
               p + "NUMSATS": max(4, min(30, sats or 12))}
        if t - self.last_offset_t >= self.refresh or k == 0.0:
            dlat, dlon = meters_to_deg(self.offset[0], self.offset[1], self.lat)
            out[p + "GLTCH_X"] = round(dlat, 9)
            out[p + "GLTCH_Y"] = round(dlon, 9)
            self.last_offset_t = t
        return out

    def update(self, q, t):
        """Gonderilmesi gereken (degisen) parametreler."""
        changed = {}
        for k, v in self.target(q, t).items():
            old = self.last_sent.get(k)
            if old is None or (abs(old - v) > 1e-9 if isinstance(v, float) else old != v):
                changed[k] = v
        self.last_sent.update(changed)
        return changed
