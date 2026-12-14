"""Movera KARMA saha uretici: kapali depo + kapi + acik avlu (tek robot, hibrit konumlama).

32 x 18 m kucuk test sahasi (liman 64 x 40 m idi). Amac kapali alandan acik alana ve geri
gecerken konum kaynaginin (2D LiDAR + harita <-> RTK-GNSS) kesintisiz degismesini denemek:

    KAPALI DEPO (12 x 12 m, cati var -> RTK yok)
        raf sirasi, kolonlar, iki alma paleti (IN_1, IN_2), park noktasi (HOME)
    KAPI (3.2 m) + GECIS BOLGESI (bina yani -> RTK FLOAT, cok yollu yansima)
    ACIK AVLU (18 x 18 m)
        iki birakma istasyonu (OUT_1 acik gok, OUT_2 konteyner golgesinde FLOAT),
        konteyner yigini, isik direkleri, cit direkleri (LiDAR icin seyrek nirengi)

Calistir:  python3 tools/generate_mixed.py
Uretilenler:
    src/movera_gazebo/worlds/mixed.world
    src/movera_navigation/maps/mixed.pgm + mixed.yaml     (dunya geometrisinden, LiDAR yuksekligi)
    src/movera_fleet_bridge/config/mixed_stations.yaml    (datum, istasyonlar, gnss_zones,
                                                           localization_zones)
    src/movera_tasks/config/mixed_mission.yaml            (tek robot gorev listesi)

Dunya orijini = harita orijini = GNSS datumu (ENU). Gercek sahada bu, haritanin bir kez
olculmus iki noktayla (bina kosesi + avlu) GNSS'e baglanmasina karsilik gelir.
"""

import math
import os
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import generate_port as gp  # noqa: E402  (SDF yardimcilari: box, cyl, floor, frame, mat ...)

SRC = gp.SRC
sys.path.insert(0, os.path.join(SRC, "movera_tasks"))
from movera_tasks.robot_profile import agent_params, load_profile  # noqa: E402

NAME = "mixed"
PROFILE_NAME = "small"
X0, X1, Y0, Y1 = -2.0, 30.0, -8.0, 10.0
RES = 0.05

# Bina: ic olculer, duvar kalinligi, kapi (dogu duvarinda)
BX0, BX1, BY0, BY1 = 0.0, 12.0, -6.0, 6.0
WALL_T, WALL_H = 0.2, 4.0
DOOR_Y = (-1.6, 1.6)

DATUM = {"lat": 40.9650, "lon": 27.0000}

HOME = (2.0, 0.0, 0.0)
# Istasyon pozu = palet merkezi + robotun palete girerken bakacagi yon
STATIONS = {
    "IN_1": (7.0, -3.0, 0.0, "inbound"),
    "IN_2": (7.0, 2.4, 0.0, "inbound"),
    "OUT_1": (22.0, -3.0, 0.0, "outbound"),
    "OUT_2": (22.0, 3.0, 0.0, "outbound"),
}
INITIAL_PALLETS = ["IN_1", "IN_2"]
TASKS = ["IN_1:OUT_1", "IN_2:OUT_2"]

# RTK kalite tavanlari (movera_gnss.rtk_model): en kotu olan gecerli
GNSS_ZONES = [
    {"name": "depo ici (cati)", "rect": [BX0 - 0.3, BY0 - 0.3, BX1 + 0.3, BY1 + 0.3], "cap": "NONE"},
    {"name": "bina yani", "rect": [BX1 + 0.3, BY0 - 1.0, BX1 + 3.5, BY1 + 1.0], "cap": "FLOAT"},
    {"name": "konteyner golgesi", "rect": [17.0, 1.8, 27.0, Y1], "cap": "FLOAT"},
]

# Konum hakemi (movera_localization) bolgeleri. Varsayilan: outdoor.
#   indoor      LiDAR+harita birincil; GNSS gelse bile reddedilir (cok yollu yansima)
#   transition  ikisi birden; tutarsizlikta RTK FIX kazanir, AMCL yeniden tohumlanir
#   outdoor     RTK birincil; LiDAR kovaryansi buyutulur (seyrek nirengi)
LOCALIZATION_ZONES = [
    {"name": "depo", "rect": [BX0, BY0, BX1 - 1.5, BY1], "type": "indoor"},
    {"name": "kapi", "rect": [BX1 - 1.5, BY0, BX1 + 4.0, BY1], "type": "transition"},
]

CONTAINERS = [(20.0, 7.4, 0.0, 2), (26.3, 7.4, 0.0, 1)]   # x, y, yaw, kat
POLES = [(16.0, -6.5), (28.5, -6.5), (16.0, 8.5), (28.5, 1.0)]
GRAY = (0.55, 0.57, 0.60)
CONCRETE = (0.70, 0.70, 0.68)
ASPHALT = (0.30, 0.31, 0.33)


def building():
    b = ""
    wall = (0.80, 0.80, 0.76)
    t, h = WALL_T, WALL_H
    zx = h / 2
    # bati, kuzey, guney duvarlari
    b += gp.box((BX0 - t / 2, (BY0 + BY1) / 2, zx), (t, BY1 - BY0 + 2 * t, h), wall)
    b += gp.box(((BX0 + BX1) / 2, BY1 + t / 2, zx), (BX1 - BX0, t, h), wall)
    b += gp.box(((BX0 + BX1) / 2, BY0 - t / 2, zx), (BX1 - BX0, t, h), wall)
    # dogu duvari: kapi boslugu
    lo, hi = DOOR_Y
    b += gp.box((BX1 + t / 2, (BY0 + lo) / 2, zx), (t, lo - BY0 + t, h), wall)
    b += gp.box((BX1 + t / 2, (hi + BY1) / 2, zx), (t, BY1 - hi + t, h), wall)
    b += gp.box((BX1 + t / 2, 0.0, h - 0.4), (t, hi - lo, 0.8), wall)              # kapi ustu
    b += gp.box((BX1 + 0.35, 0.0, h - 0.15), (0.5, hi - lo + 0.6, 0.15), (0.9, 0.55, 0.1),
                collide=False)                                                      # kepenk kutusu
    # Raf sirasi (kuzey duvari boyunca): direkler LiDAR yuksekliginde nirengi verir
    posts = [1.5 + 1.8 * i for i in range(6)]
    for x in posts:
        for y in (BY1 - 0.3, BY1 - 1.3):
            b += gp.box((x, y, 1.2), (0.09, 0.09, 2.4), (0.15, 0.30, 0.65))
    for x in posts[:-1]:                     # raf katlari sadece direkler arasinda
        for z in (0.15, 1.2, 2.2):
            b += gp.box((x + 0.9, BY1 - 0.8, z), (1.8, 1.0, 0.05), (0.95, 0.55, 0.10), collide=False)
    # Bina ici kolonlar + guney duvarinda malzeme yiginlari
    for (x, y) in [(4.0, -1.3), (9.5, -1.3), (4.0, 1.3)]:
        b += gp.box((x, y, zx), (0.3, 0.3, h), (0.6, 0.6, 0.6))
    for x in (1.5, 3.0, 10.5):
        b += gp.box((x, BY0 + 0.5, 0.5), (1.0, 0.7, 1.0), (0.55, 0.42, 0.28))
    return b


def yard():
    b = ""
    # Cit: sadece direkler (tel orgu LiDAR'da gorunmez) -> acik alanda seyrek nirengi
    def posts(x0, y0, x1, y1, step=3.0):
        out = ""
        n = max(1, int(math.hypot(x1 - x0, y1 - y0) / step))
        for i in range(n + 1):
            s = i / n
            out += gp.cyl((x0 + s * (x1 - x0), y0 + s * (y1 - y0), 1.0), 0.05, 2.0, GRAY)
        L = math.hypot(x1 - x0, y1 - y0)
        yaw = math.atan2(y1 - y0, x1 - x0)
        out += gp.box(((x0 + x1) / 2, (y0 + y1) / 2, 1.1), (L, 0.02, 1.6), GRAY, yaw=yaw, collide=False)
        return out
    xe, ye0, ye1 = X1 - 0.3, Y0 + 0.3, Y1 - 0.3
    b += posts(BX1 + WALL_T, ye0, xe, ye0)
    b += posts(xe, ye0, xe, ye1)
    b += posts(BX1 + WALL_T, ye1, xe, ye1)
    for (x, y, yaw, n) in CONTAINERS:
        for k in range(n):
            b += gp.container(x, y, k, gp.CONTAINER_COLORS[(int(x) + k) % len(gp.CONTAINER_COLORS)], yaw)
    for (x, y) in POLES:
        b += gp.cyl((x, y, 4.0), 0.12, 8.0, (0.6, 0.6, 0.62))
        b += gp.box((x, y, 0.2), (0.5, 0.5, 0.4), gp.YEL)
    # RTK baz istasyonu anteni (bina catisinda, gorsel)
    b += gp.cyl((1.0, 5.0, WALL_H + 0.7), 0.04, 1.4, (0.85, 0.85, 0.85), collide=False)
    b += gp.box((1.0, 5.0, WALL_H + 1.45), (0.35, 0.35, 0.12), (0.95, 0.95, 0.95), collide=False)
    return b


def markings():
    b = ""
    b += gp.floor((BX0 + BX1) / 2, (BY0 + BY1) / 2, BX1 - BX0, BY1 - BY0, CONCRETE, 0.0015)
    b += gp.floor((BX1 + X1) / 2, (Y0 + Y1) / 2, X1 - BX1, Y1 - Y0, ASPHALT, 0.0015)
    b += gp.floor(BX1 + 0.1, 0.0, 0.3, DOOR_Y[1] - DOOR_Y[0], gp.YEL, 0.0025)       # esik
    ld = PROFILE["load"]
    for _, (x, y, _, kind) in STATIONS.items():
        c = gp.ZONE_COLOR["inbound" if kind == "inbound" else "outbound"]
        b += gp.frame(x, y, ld["length"] + 0.25, ld["width"] + 0.25, c)
    b += gp.frame(HOME[0], HOME[1], 1.0, 0.7, gp.ZONE_COLOR["charge"])
    for x in range(14, 29, 3):                                                         # avlu yolu
        b += gp.floor(x + 0.75, 0.0, 1.5, 0.12, (0.92, 0.92, 0.92), 0.003)
    return b


def world_sdf():
    pallets = ""
    for i, n in enumerate(INITIAL_PALLETS, 1):
        x, y, yaw, _ = STATIONS[n]
        pallets += gp.include(PROFILE["load"]["model"], f"pallet_{i}", x, y, yaw)
    return f"""<?xml version="1.0"?>
<!-- tools/generate_mixed.py ile uretildi. Elle duzenlemek yerine uretici dosyayi degistirin. -->
<sdf version="1.9">
  <world name="movera_mixed">
    <gravity>0 0 -9.81</gravity>
    <spherical_coordinates>
      <surface_model>EARTH_WGS84</surface_model>
      <world_frame_orientation>ENU</world_frame_orientation>
      <latitude_deg>{DATUM["lat"]}</latitude_deg>
      <longitude_deg>{DATUM["lon"]}</longitude_deg>
      <elevation>0</elevation>
      <heading_deg>0</heading_deg>
    </spherical_coordinates>
    <plugin filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>
    <plugin filename="gz-sim-user-commands-system" name="gz::sim::systems::UserCommands"/>
    <plugin filename="gz-sim-scene-broadcaster-system" name="gz::sim::systems::SceneBroadcaster"/>
    <plugin filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors">
      <render_engine>ogre2</render_engine>
    </plugin>
    <plugin filename="gz-sim-imu-system" name="gz::sim::systems::Imu"/>
    <physics name="default_physics" type="dart">
      <dart><collision_detector>bullet</collision_detector></dart>
      <max_step_size>0.001</max_step_size>
      <real_time_factor>1.0</real_time_factor>
      <real_time_update_rate>1000</real_time_update_rate>
    </physics>
    <scene>
      <ambient>0.65 0.65 0.68 1</ambient>
      <background>0.62 0.75 0.90 1</background>
      <shadows>false</shadows>
    </scene>
    <light type="directional" name="sun">
      <cast_shadows>false</cast_shadows>
      <pose>0 0 40 0 0 0</pose>
      <diffuse>0.9 0.88 0.82 1</diffuse>
      <specular>0.2 0.2 0.2 1</specular>
      <direction>-0.45 0.3 -0.85</direction>
    </light>
    <model name="ground_plane">
      <static>true</static>
      <link name="link">
        <collision name="collision">
          <geometry><plane><normal>0 0 1</normal><size>80 60</size></plane></geometry>
          <surface><friction><ode><mu>1.0</mu><mu2>1.0</mu2></ode></friction></surface>
        </collision>
        <visual name="visual">
          <cast_shadows>false</cast_shadows>
          <geometry><plane><normal>0 0 1</normal><size>80 60</size></plane></geometry>
          {gp.mat((0.40, 0.45, 0.38))}
        </visual>
      </link>
    </model>
{gp.static_model("mixed_site", building() + yard())}{gp.static_model("mixed_markings", markings())}{pallets}
  </world>
</sdf>
"""


def rasterize():
    W, H = int((X1 - X0) / RES), int((Y1 - Y0) / RES)
    img = bytearray([254]) * (W * H)
    for (cx, cy, sx, sy, yaw) in gp.OBST:
        c, s = math.cos(yaw), math.sin(yaw)
        hx, hy = sx / 2, sy / 2
        ext = abs(c) * hx + abs(s) * hy, abs(s) * hx + abs(c) * hy
        i0, i1 = int((cx - ext[0] - X0) / RES), int((cx + ext[0] - X0) / RES) + 1
        j0, j1 = int((cy - ext[1] - Y0) / RES), int((cy + ext[1] - Y0) / RES) + 1
        for i in range(max(0, i0), min(W, i1)):
            wx = X0 + (i + 0.5) * RES - cx
            for j in range(max(0, j0), min(H, j1)):
                wy = Y0 + (j + 0.5) * RES - cy
                lx, ly = c * wx + s * wy, -s * wx + c * wy
                if abs(lx) <= hx + RES / 2 and abs(ly) <= hy + RES / 2:
                    img[(H - 1 - j) * W + i] = 0
    maps = os.path.join(SRC, "movera_navigation", "maps")
    with open(os.path.join(maps, f"{NAME}.pgm"), "wb") as f:
        f.write(f"P5\n{W} {H}\n255\n".encode())
        f.write(bytes(img))
    with open(os.path.join(maps, f"{NAME}.yaml"), "w") as f:
        f.write(f"image: {NAME}.pgm\nmode: trinary\nresolution: {RES}\norigin: [{X0}, {Y0}, 0]\n"
                "negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.25\n\n"
                "# tools/generate_mixed.py ile dunya geometrisinden uretildi (LiDAR yuksekligindeki engeller).\n")
    print(f"harita: {W}x{H}, {len(gp.OBST)} engel")


def write_stations():
    d = {
        "scenario": NAME,
        "map": NAME,
        "world": NAME,
        "profile": PROFILE_NAME,
        "datum": DATUM,
        "home": list(HOME),
        "stations": {n: {"x": x, "y": y, "yaw": round(yaw, 5), "type": k}
                     for n, (x, y, yaw, k) in STATIONS.items()},
        "initial_pallets": {n: f"pallet_{i}" for i, n in enumerate(INITIAL_PALLETS, 1)},
        "gnss_zones": GNSS_ZONES,
        "localization_zones": LOCALIZATION_ZONES,
    }
    path = os.path.join(SRC, "movera_fleet_bridge", "config", f"{NAME}_stations.yaml")
    with open(path, "w") as f:
        f.write("# tools/generate_mixed.py ile uretildi. Dunya ile ayni olmali.\n")
        yaml.safe_dump(d, f, sort_keys=False, allow_unicode=True)


def write_mission():
    ap = agent_params(PROFILE, "front_rear")
    keep = ("predock_distance", "lidar_x", "dock_speed", "dock_gate_lateral", "dock_gate_heading",
            "undock_distance", "lift_up", "lift_release", "loaded_speed_percent", "footprint_empty",
            "footprint_loaded", "runner_spacing", "runner_end_to_center", "runner_width",
            "spacing_tolerance", "dock_max_range")
    params = {"use_sim_time": True, "home": [float(v) for v in HOME],
              "station_names": list(STATIONS),
              "stations": {n: [float(x), float(y), float(yaw)] for n, (x, y, yaw, _) in STATIONS.items()},
              "tasks": TASKS, "return_home": True, "dock_retries": 2,
              **{k: ap[k] for k in keep}}
    path = os.path.join(SRC, "movera_tasks", "config", f"{NAME}_mission.yaml")
    with open(path, "w") as f:
        f.write("# tools/generate_mixed.py ile uretildi. Karma saha (kapali depo -> acik avlu) gorevleri.\n"
                "# Dugum namespace altinda calistigi icin anahtar /** (her ad alani).\n")
        yaml.safe_dump({"/**": {"ros__parameters": params}}, f, sort_keys=False)


def main():
    global PROFILE
    PROFILE = load_profile(PROFILE_NAME)
    gp.OBST.clear()
    gp._n[0] = 0
    with open(os.path.join(SRC, "movera_gazebo", "worlds", f"{NAME}.world"), "w") as f:
        f.write(world_sdf())
    rasterize()
    write_stations()
    write_mission()
    print(f"tamam: {NAME}")


PROFILE = None

if __name__ == "__main__":
    main()
