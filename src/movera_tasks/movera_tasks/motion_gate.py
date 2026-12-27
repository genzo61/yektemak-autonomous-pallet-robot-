"""Acil durdurma ve yeniden baslatma izni (ROS'suz cekirdek, birim testli).

Acil durdurmanin kaldirilmasi TEK BASINA hareket baslatmaz (ISO 13850 / IEC 60204-1 ilkesi):

  hareket serbest --estop--> DURDU --estop kaldirildi--> IZIN BEKLIYOR --yeniden baslatma izni--> serbest

Izin ayri ve acik bir operator eylemidir; acil durdurma etkinken verilen izin gecersizdir ve
sonraya saklanmaz. command_mux, robot_agent ve autopilot_node ayni kurali uygular.

Bu yazilim kilididir; donanimsal acil durdurma devresinin YERINE GECMEZ (docs/AUTONOMY_SAFETY_REPORT.md).
"""

from dataclasses import dataclass
from typing import Optional, Tuple

ESTOP_REASON = "acil durdurma"
RESTART_REASON = "yeniden baslatma izni bekleniyor"
MANUAL_REASON = "manuel mod"
# Goreli manevralari da (yanasma, lift) durduran kilitler; konum kilidi bunlardan degildir.
HARD_LOCKS = (ESTOP_REASON, RESTART_REASON, MANUAL_REASON)


@dataclass
class RestartGate:
    estop: bool = False
    restart_required: bool = False

    @property
    def locked(self) -> bool:
        return self.estop or self.restart_required

    @property
    def reason(self) -> Optional[str]:
        if self.estop:
            return ESTOP_REASON
        return RESTART_REASON if self.restart_required else None

    def set_estop(self, on: bool):
        self.estop = bool(on)
        if self.estop:
            self.restart_required = True

    def authorize(self) -> Tuple[bool, str]:
        """Yeniden baslatma izni. (izin sonrasi hareket serbest mi, aciklama)."""
        if self.estop:
            return False, "acil durdurma etkin: once kaldirilmali"
        if not self.restart_required:
            return True, "bekleyen kilit yok"
        self.restart_required = False
        return True, "yeniden baslatma izni verildi"
