"""Konumlama hatasi istatistigi (ROS bagimsiz, birim testli)."""

import math
from collections import defaultdict


class ErrorStats:
    """Bolge ve kaynak kirilimli RMS / maksimum / p95 konum hatasi."""

    def __init__(self):
        self.samples = defaultdict(list)

    def add(self, err, *keys):
        self.samples["all"].append(err)
        for k in keys:
            if k:
                self.samples[k].append(err)

    @staticmethod
    def _summary(v):
        if not v:
            return None
        s = sorted(v)
        return {"n": len(v), "rms": round(math.sqrt(sum(e * e for e in v) / len(v)), 3),
                "p95": round(s[min(len(s) - 1, int(0.95 * len(s)))], 3), "max": round(s[-1], 3)}

    def summary(self):
        return {k: self._summary(v) for k, v in sorted(self.samples.items())}
