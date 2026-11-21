"""Istasyon <-> ERP lokasyon kodu eslemesi. ROS bagimsiz.

Esleme dosyasi (config/erp_locations.yaml):

  site: FAC01
  locations:
    IN_1: FAC-IN-01

Ayni kod iki istasyona verilemez. Dosyada olup istasyon listesinde olmayan istasyon
acilista hata verir (yanlis senaryo dosyasi erken yakalanir).
"""

import os
from typing import Dict, Iterable, Optional

import yaml


class LocationMap:

    def __init__(self, site: str = "", mapping: Optional[Dict[str, str]] = None,
                 stations: Optional[Iterable[str]] = None):
        self.site = site or ""
        self.to_erp: Dict[str, str] = {}
        self.to_station: Dict[str, str] = {}
        known = set(stations) if stations is not None else None
        for st, code in (mapping or {}).items():
            code = str(code)
            if known is not None and st not in known:
                raise ValueError(f"ERP eslemesinde bilinmeyen istasyon: {st}")
            if code in self.to_station:
                raise ValueError(f"ERP lokasyon kodu tekrar ediyor: {code} "
                                 f"({self.to_station[code]}, {st})")
            self.to_erp[st] = code
            self.to_station[code] = st

    @classmethod
    def load(cls, path, stations=None):
        if not path:
            return cls()
        if not os.path.exists(path):
            raise FileNotFoundError(f"ERP lokasyon dosyasi yok: {path}")
        with open(path) as f:
            d = yaml.safe_load(f) or {}
        return cls(d.get("site", ""), d.get("locations") or {}, stations)

    def erp_of(self, station):
        return self.to_erp.get(station)

    def station_of(self, code):
        return self.to_station.get(code)
