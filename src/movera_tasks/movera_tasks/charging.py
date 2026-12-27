"""Sarj istasyonu dogrulamasi (ROS'suz cekirdek, birim testli).

Dort ayri olay birbirinden ayrilir; birinin olmasi digerini kanitlamaz:
  arrived   Nav2 istasyona vardi (tolerans ~10 cm)
  docked    ince konumlama temas toleransi icinde bitti (kestirilen poza gore)
  contact   sarj temasi var
  charging  akim gercekten akiyor (hardware: 'charging' bayragi YETMEZ, current_a >= min_current de gerekir)

Sarj gorevinin basari olcutu: arrived VE docked VE (charging YA DA pil dolu).

contact / charging bilgisinin kaynagi (feedback):
  simulated  Gercek olcum YOK. Hizalama tutuyorsa temas varsayilir; robot hizalandigi yerden
             (odometriye gore) kayarsa temas kopmus sayilir.
  hardware   Sarj cihazi / BMS surucusu 'charger/feedback' konusuna olcum yayinlar (parse_feedback).
             Olcum bayatsa ya da gelmiyorsa sarj YOK sayilir; simulasyon tahmini kullanilmaz.
"""

import json
import math
from dataclasses import dataclass, field
from typing import Optional, Tuple

FULL = 99.5      # %: bunun ustunde akim beklenmez


def parse_feedback(text: str) -> Optional[dict]:
    """'charger/feedback' JSON: {"contact": bool, "charging": bool, "current_a": sayi, "voltage_v": sayi}.
    current_a: pile giren akim, arti isaretli; yoksa sarj dogrulanmis sayilmaz. voltage_v istege bagli.
    Gecersiz mesaj None."""
    try:
        d = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(d, dict) or not all(isinstance(d.get(k), bool) for k in ("contact", "charging")):
        return None
    for k in ("current_a", "voltage_v"):
        v = d.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)):
            return None
    return {k: d.get(k) for k in ("contact", "charging", "current_a", "voltage_v")}


@dataclass
class ChargeMonitor:
    source: str = "simulated"           # simulated | hardware
    feedback_timeout: float = 2.0       # s: donanim olcumu bundan eskiyse yok sayilir
    slip_tolerance: float = 0.10        # m: simulasyonda hizalandigi yerden bu kadar kayinca temas kopar
    min_current: float = 0.5            # A: donanimda bundan az akim sarj sayilmaz
    docked: bool = False
    _made: bool = field(default=False, repr=False)      # bu parkta temas en az bir kez kuruldu
    _at: Optional[Tuple[float, float]] = field(default=None, repr=False)
    _fb: Optional[dict] = field(default=None, repr=False)
    _fb_t: float = field(default=-math.inf, repr=False)

    def __post_init__(self):
        if self.source not in ("simulated", "hardware"):
            raise ValueError(f"charge_feedback: simulated | hardware, gelen: {self.source}")

    def set_docked(self, xy: Tuple[float, float]):
        self.docked, self._at, self._made = True, (xy[0], xy[1]), False

    def undock(self):
        self.docked, self._at, self._made = False, None, False

    def on_feedback(self, t: float, fb: Optional[dict]):
        self._fb, self._fb_t = fb, t

    def contact(self, t: float, xy: Tuple[float, float]) -> bool:
        if not self.docked:
            return False
        if self.source == "hardware":
            return self._measured(t, "contact")
        return math.hypot(xy[0] - self._at[0], xy[1] - self._at[1]) <= self.slip_tolerance

    def lost(self, t: float, xy: Tuple[float, float]) -> bool:
        """Kurulmus temas koptu mu? Hic kurulmamis temas kopma degildir (CHARGE_NOT_CONFIRMED)."""
        if self.contact(t, xy):
            self._made = True
            return False
        return self.docked and self._made

    def charging(self, t: float, xy: Tuple[float, float], battery: float) -> bool:
        if battery >= FULL or not self.contact(t, xy):
            return False
        if self.source != "hardware":
            return True
        return self._measured(t, "charging") and (self._fb["current_a"] or 0.0) >= self.min_current

    def _measured(self, t: float, key: str) -> bool:
        return self._fb is not None and 0.0 <= t - self._fb_t <= self.feedback_timeout and self._fb[key]

    def view(self, t: float, xy: Tuple[float, float], battery: float, fault: Optional[str] = None) -> dict:
        """Filoya giden durum: hangi bilginin olculdugu 'source' ile ayrilir."""
        return {"docked": self.docked, "contact": self.contact(t, xy),
                "charging": self.charging(t, xy, battery), "source": self.source, "fault": fault}


def charge_outcome(docked: bool, contact: bool, charging: bool, battery: float) -> Tuple[Optional[str], str]:
    """Istasyona varmis robot icin sarj gorevi sonucu: (None = basarili | hata kodu, aciklama)."""
    if not docked:
        return "DOCK_FAILED", "istasyona ulasildi ama hizalanamadi: sarj baslamadi, operator gerekli"
    if charging or battery >= FULL:
        return None, "sarj basladi" if charging else "istasyonda, pil dolu"
    if not contact:
        return "CHARGE_NOT_CONFIRMED", "hizalandi ama sarj temasi dogrulanmadi, operator gerekli"
    return "CHARGE_NOT_CONFIRMED", "temas var ama sarj akimi dogrulanmadi, operator gerekli"
