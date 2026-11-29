"""Launch yardimcisi: zaten calisan bir Gazebo varsa baslatmayi durdurur.

Eski bir gz sim acik kalmissa yeni launch'in robotlari ESKI dunyaya eklenebilir
(gz transport ayni agdaki sunucuyu bulur). Robotlar baska bir dunyanin haritasiyla
konum bulmaya calisir, sacma yerlerde gorunur ve tikanir. Bunu sessizce yasamak
yerine acikca durduruyoruz.
"""

import subprocess

from launch.actions import LogInfo, Shutdown


def check_no_running_gazebo(context, *args, **kwargs):
    try:
        out = subprocess.run(["pgrep", "-f", r"gz sim|gzserver"],
                             capture_output=True, text=True).stdout.split()
    except FileNotFoundError:
        return []
    if not out:
        return []
    msg = ("\n\n*** ZATEN CALISAN BIR GAZEBO VAR (pid: " + ", ".join(out) + ") ***\n"
           "Robotlar o eski dunyaya eklenir ve harita ile dunya uyusmaz.\n"
           "Once kapatin:   pkill -9 -f 'gz sim'\n"
           "sonra launch'i tekrar calistirin.\n")
    return [LogInfo(msg=msg), Shutdown(reason="Calisan eski Gazebo bulundu")]
