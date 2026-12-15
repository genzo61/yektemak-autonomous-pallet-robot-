"""RViz izleme yazisi: robotun durum konularindan kisa, okunur satirlar (ROS'suz cekirdek).

Girdiler, gelmeyen konu None kalir ve satiri yazilmaz:
  loc      localization/status JSON (hakem): source, zone_name, gnss_mode, lidar_dev, gnss_dev,
           speed_limit
  gnss     gnss/quality JSON: mode, sigma, sats
  mission  mission/status ya da survey/status metni
  loaded   load_state (bool)
  speed    yer hizi (m/s)
"""

import json

MAX_LINE = 48


def _json(text):
    if text is None:
        return None
    if isinstance(text, dict):
        return text
    try:
        out = json.loads(text)
    except (TypeError, ValueError):
        return None
    return out if isinstance(out, dict) else None


def _short(text, n=MAX_LINE):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 3] + "..."


def survey_text(text):
    """survey/status ('progress 0.38') -> 'Haritalama rotasi %38'; bilinmeyen bicim aynen."""
    parts = str(text).split()
    if len(parts) == 2 and parts[0] == "progress":
        try:
            return f"Haritalama rotasi %{float(parts[1]) * 100:.0f}"
        except ValueError:
            pass
    return str(text)


def format_status(loc=None, gnss=None, mission=None, loaded=None, speed=None):
    """Durum satirlari (liste). Hicbir girdi yoksa bos liste."""
    lines = []
    loc = _json(loc)
    gnss = _json(gnss)
    if loc:
        zone = loc.get("zone_name") or loc.get("zone") or "?"
        line = f"Konum: {loc.get('source', '?')} ({zone})"
        devs = [f"{k} {loc[key] * 100:.0f} cm" for k, key in (("lidar", "lidar_dev"), ("gnss", "gnss_dev"))
                if isinstance(loc.get(key), (int, float)) and loc[key] > 0]
        if devs:
            line += ", sapma " + " / ".join(devs)
        lines.append(line)
    if gnss:
        line = f"GNSS: {gnss.get('mode', '?')}"
        if isinstance(gnss.get("sigma"), (int, float)):
            line += f" {gnss['sigma'] * 100:.0f} cm"
        if gnss.get("sats") is not None:
            line += f", {gnss['sats']} uydu"
        lines.append(line)
    elif loc and loc.get("gnss_mode"):
        lines.append(f"GNSS: {loc['gnss_mode']}")
    motion = []
    if speed is not None:
        motion.append(f"Hiz {abs(speed):.2f} m/s")
    if loc and isinstance(loc.get("speed_limit"), (int, float)) and 0 < loc["speed_limit"] < 100:
        motion.append(f"sinir %{loc['speed_limit']:.0f}")
    if loaded is not None:
        motion.append("YUKLU" if loaded else "bos")
    if motion:
        lines.append(", ".join(motion))
    if mission:
        lines.append("Gorev: " + _short(mission))
    return lines
