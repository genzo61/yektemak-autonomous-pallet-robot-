"""Robot profili: tek dogruluk kaynagi.

Profil dosyalari movera_description/config/profiles/<ad>.yaml. Bu modul
ROS'tan bagimsizdir (birim testi var); launch dosyalari, robot_agent ve
dunya ureticileri turetilmis degerleri buradan alir.

  p = load_profile("port_large")          # ya da dosya yolu
  d = derive(p, layout="corners")
  d["footprint_empty"]   -> [xmax, ymax, xmin, ymin]
"""

import math
import os

import yaml

PROFILE_NAMES = ("small", "port_large")


def profiles_dir():
    """Kaynak agacinda ya da kurulu pakette profil klasoru."""
    try:
        from ament_index_python.packages import get_package_share_directory
        d = os.path.join(get_package_share_directory("movera_description"), "config", "profiles")
        if os.path.isdir(d):
            return d
    except Exception:   # noqa: BLE001  (ROS yoksa ya da paket kurulu degilse)
        pass
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.normpath(os.path.join(here, "..", "..", "movera_description", "config", "profiles"))


def profile_path(name_or_path):
    if name_or_path.endswith(".yaml") or os.sep in name_or_path:
        return name_or_path
    return os.path.join(profiles_dir(), f"{name_or_path}.yaml")


def load_profile(name_or_path="small"):
    with open(profile_path(name_or_path)) as f:
        p = yaml.safe_load(f)
    w = p["wheel"]
    w.setdefault("y", p["body"]["width"] / 2.0 + w["width"] / 2.0)
    return p


def payload_kg(p):
    """Anma tasima kapasitesi (kg). Profilde yoksa None (sinirsiz)."""
    v = p.get("payload_kg")
    return None if v is None else float(v)


def port_world_name(profile_name):
    """Liman dunyasi / istasyon dosyasi adi: small -> port, port_large -> port_large."""
    if profile_name == "small":
        return "port"
    return "port_" + profile_name.split("_", 1)[-1] if "_" in profile_name else f"port_{profile_name}"


def lift_pid(p, load_mass=None):
    """Lift pozisyon PID'i: kp = m w^2, kd = 2 z w m, ki = ki_ratio kp.
    m = platform + yuk (yuklu haldeki kutle ayar noktasi)."""
    lf = p["lift"]
    m = lf["mass"] + (p["load"]["mass"] if load_mass is None else load_mass)
    wn, z = lf["natural_freq"], lf["damping_ratio"]
    kp = m * wn * wn
    return {"kp": round(kp, 1), "kd": round(2.0 * z * wn * m, 1),
            "ki": round(lf["ki_ratio"] * kp, 1), "i_max": round(0.075 * kp, 1)}


def rect(x_front, half_w, x_rear=None):
    """[xmax, ymax, xmin, ymin]"""
    return [round(x_front, 3), round(half_w, 3), round(-(x_front if x_rear is None else x_rear), 3),
            round(-half_w, 3)]


def polygon(r):
    """[xmax, ymax, xmin, ymin] -> Nav2 footprint metni"""
    x1, y1, x0, y0 = r
    return f"[[{x1}, {y1}], [{x1}, {y0}], [{x0}, {y0}], [{x0}, {y1}]]"


def derive(p, layout="corners"):
    """Profilden turetilen, birden fazla yerde kullanilan degerler."""
    b, lf, ld, fp, dk, lim, li = (p[k] for k in ("body", "lift", "load", "footprint", "dock",
                                                 "limits", "lidar"))
    lidar_x = round(b["length"] / 2.0 + li["x_offset"], 3)
    rear = fp["front"] if layout == "corners" else fp["rear_front_rear_layout"]
    empty = rect(fp["front"], fp["half_width"], rear)
    loaded = rect(ld["length"] / 2.0 + fp["loaded_margin"], ld["width"] / 2.0 + fp["loaded_margin"])
    m = fp["self_box_margin"]
    self_box = [round(-(rear + m), 3), round(fp["front"] + m, 3),
                round(-(fp["half_width"] + m), 3), round(fp["half_width"] + m, 3)]
    lm = fp["load_box_margin"]
    load_box = [round(-(ld["length"] / 2 + lm), 3), round(ld["length"] / 2 + lm, 3),
                round(-(ld["width"] / 2 + lm), 3), round(ld["width"] / 2 + lm, 3)]
    spacing = round(ld["inner_gap"] + ld["runner_width"], 3)
    # Robotun en genis yeri tekerler ya da govde; raylar arasinda pay kalmali
    robot_w = max(b["width"], 2 * p["wheel"]["y"] + p["wheel"]["width"])
    collapsed = b["ground_clearance"] + b["height"] + lf["clearance"] + lf["height"]
    turn_d = 2.0 * math.hypot(loaded[0], loaded[1])
    return {
        "lidar_x": lidar_x,
        "corner_x": lidar_x,
        "footprint_empty": empty,
        "footprint_loaded": loaded,
        "self_box": self_box,
        "load_box": load_box,
        "runner_spacing": spacing,
        "runner_end_to_center": round(ld["runner_length"] / 2.0, 3),
        "spacing_tolerance": dk["spacing_tolerance"],
        "dock_max_range": round(dk["predock_distance"] + ld["runner_length"] / 2.0 + 1.0, 2),
        "lateral_clearance": round((ld["inner_gap"] - robot_w) / 2.0, 3),
        "collapsed_height": round(collapsed, 3),
        "vertical_clearance": round(ld["runner_height"] - collapsed, 3),
        "lift_pid": lift_pid(p),
        "turn_diameter_loaded": round(turn_d, 2),
        "station_spacing_min": round(ld["length"] + turn_d, 2),
        "v_loaded": round(lim["v_max"] * lim["loaded_speed_percent"] / 100.0, 2),
    }


def check(p):
    """Fiziksel tutarlilik: robot yukun altina sigiyor mu, lift yuku kaldiriyor mu."""
    d = derive(p)
    errs = []
    if d["lateral_clearance"] < 0.03:
        errs.append(f"raylar arasi yan pay cok az: {d['lateral_clearance']:.3f} m")
    if d["vertical_clearance"] < 0.01:
        errs.append(f"robot tabla altina sigmiyor: {d['vertical_clearance']:.3f} m")
    if p["lift"]["up"] - d["vertical_clearance"] < 0.05:
        errs.append("lift yuku yerden en az 5 cm kaldirmiyor")
    # collision_monitor durma cokgeni (bos on + 0.30) hazirlik noktasindaki palete degmemeli
    gap = p["dock"]["predock_distance"] - p["load"]["runner_length"] / 2.0
    if p["footprint"]["front"] + 0.30 >= gap:
        errs.append(f"durma cokgeni hazirlik noktasinda palete degiyor ({gap:.2f} m)")
    cap = payload_kg(p)
    if cap is not None and cap < p["load"]["mass"]:
        errs.append(f"payload_kg ({cap:.0f}) simule palet kutlesinden kucuk ({p['load']['mass']:.0f})")
    if p["lift"]["up"] > p["lift"]["stroke"]:
        errs.append("lift_up stroktan buyuk")
    m = p["lift"]["mass"] + p["load"]["mass"]
    if p["lift"]["effort"] < 60.0 * m:
        # Kuvvet doyarsa PID integrali sisip lift strok sonuna vurur (olculdu)
        errs.append(f"lift kuvveti yetersiz: {p['lift']['effort']} N < 60 x {m:.0f} kg")
    return errs


def agent_params(p, layout="corners"):
    """robot_agent / mission_manager parametreleri (senaryo yaml'i bunlari ezebilir)."""
    d = derive(p, layout)
    dk, lf, lim, bt = p["dock"], p["lift"], p["limits"], p["battery"]
    return {
        "predock_distance": dk["predock_distance"],
        "lidar_x": d["lidar_x"],
        "dock_speed": dk["speed"],
        "dock_gate_lateral": dk["gate_lateral"],
        "dock_gate_heading": dk["gate_heading"],
        "undock_distance": dk["undock_distance"],
        "lift_up": lf["up"],
        "lift_release": lf["release"],
        "loaded_speed_percent": lim["loaded_speed_percent"],
        "footprint_empty": [float(v) for v in d["footprint_empty"]],
        "footprint_loaded": [float(v) for v in d["footprint_loaded"]],
        "runner_spacing": d["runner_spacing"],
        "runner_end_to_center": d["runner_end_to_center"],
        "runner_width": p["load"]["runner_width"],
        "spacing_tolerance": d["spacing_tolerance"],
        "dock_max_range": d["dock_max_range"],
        "battery_per_meter": bt["per_meter"],
        "battery_idle_per_s": bt["idle_per_s"],
        "battery_charge_per_s": bt["charge_per_s"],
    }


def cart_stand_half(c):
    """MOVERA Cart yuk sehpasinin dis yari olculeri (x, y), movera_cart.yaml sozlugunden."""
    b, st = c["body"], c["stand"]
    return (b["length"] / 2 + st["gap_x"] + st["leg_size"], b["width"] / 2 + st["gap_y"] + st["leg_size"])


CART_PROFILE = "movera_cart"      # filo / panel icin model adi (config/cart/movera_cart.yaml)


def profile_dims(p):
    """Filo backend'ine giden olculer (m): govde ve tasinan yuk ayri."""
    return {"robot_length": float(p["body"]["length"]), "robot_width": float(p["body"]["width"]),
            "load_length": float(p["load"]["length"]), "load_width": float(p["load"]["width"])}


def cart_dims(c):
    """MOVERA Cart icin ayni sozluk: yuk, sehpanin dis olculeridir (govdeden genis)."""
    sx, sy = cart_stand_half(c)
    return {"robot_length": float(c["body"]["length"]), "robot_width": float(c["body"]["width"]),
            "load_length": round(2 * sx, 3), "load_width": round(2 * sy, 3)}


def swept_radius(footprint):
    """[xmax, ymax, xmin, ymin] footprint'in base_link etrafinda donerken supurdugu yaricap (m)."""
    x1, y1, x0, y0 = footprint
    return round(math.hypot(max(abs(x1), abs(x0)), max(abs(y1), abs(y0))), 3)


def cart_agent_params(c, footprint_half=(1.27, 0.77), margin=0.02):
    """MOVERA Cart (load_type=stand) icin mission_manager / robot_agent parametreleri.

    c: movera_cart.yaml sozlugu. footprint_half: Nav2'deki bos araba footprint'inin yari
    olculeri (cart_nav2_overrides.yaml). Hazirlik noktasi: arabanin onu sehpanin on
    ayaklarindan 40 cm geride. Birakinca araba ayni mesafe kadar geri cikar.
    """
    b, st, lf = c["body"], c["stand"], c["lift"]
    sx, sy = cart_stand_half(c)
    fx, fy = footprint_half
    predock = sx + fx + 0.40
    lx, ly = max(fx, sx) + margin, max(fy, sy) + margin
    return {
        "load_type": "stand",
        "lift_joint": "lift_deck_joint",
        "lift_up": float(lf["stroke"]),
        # sehpa yere basinca tabla ~clearance'ta durur (sehpa kilitliyken daha asagi inemez)
        "lift_release": round(float(st["clearance"]) * 0.75, 4),
        "predock_distance": round(predock, 3),
        "undock_distance": -round(predock, 3),
        "escape_distance": round(predock, 3),
        "dock_scan_topic": "scan_dock",
        "dock_scan_offset_x": 0.0,
        "lidar_x": 0.0,
        "dock_speed": 0.15,
        "dock_speed_inside": 0.12,
        # ayak - araba payi yanda gap_y, onde gap_x; kapi toleranslari bunun cok altinda
        "dock_gate_lateral": round(min(0.05, float(st["gap_y"]) / 4), 3),
        "dock_gate_heading": round(min(0.035, float(st["gap_x"]) / float(b["length"])), 4),
        "dock_retries": 2,
        "dock_max_range": 8.0,
        "loaded_speed_percent": 50.0,
        "footprint_empty": [fx, fy, -fx, -fy],
        "footprint_loaded": [round(lx, 3), round(ly, 3), -round(lx, 3), -round(ly, 3)],
        "stand_leg_dx": round(2 * sx - st["leg_size"], 3),
        "stand_leg_dy": round(2 * sy - st["leg_size"], 3),
        "stand_leg_size": float(st["leg_size"]),
        # mecanum: Nav2'den sonra birakma / sarj noktasina ince yaklasma
        "fine_position": True,
    }
