#!/usr/bin/env python3
"""MOVERA karma saha (kapali depo + acik avlu) dunyasi uretici - tek robot, MOVERA Cart.

46 x 24 m. Amac kapali alandan acik alana ve geri gecerken konum kaynaginin
(2D LiDAR + harita <-> RTK-GNSS) kesintisiz degismesini denemek:

    KAPALI DEPO (18 x 18 m, cati var -> RTK yok)
        kuzey duvari boyunca dolu raf sirasi, guney duvarinda palet yiginlari,
        4 kolon (aralar >= 4.3 m: 2.4 m govde donebilir), sarj noktasi (HOME)
    KAPI (5 m) + GECIS BOLGESI (bina yani -> RTK FLOAT, cok yollu yansima)
    ACIK AVLU (26 x 24 m)
        konteyner yigini (kuzeyde, golgesi RTK FLOAT), isik direkleri, cit direkleri
        (LiDAR icin seyrek nirengi), yuk alma/birakma alanlari

Calistir:  python3 src/movera_site_mixed/tools/generate_mixed_site.py
Uretilenler (hepsi src/movera_site_mixed altinda):
    worlds/mixed_site.world
    maps/mixed_site.pgm + .yaml
        LiDAR tarama yuksekligindeki (0.24 m) engeller = navigasyon + AMCL haritasi. Harita
        dunya geometrisinden uretilir ve GNSS datumuna baglidir ('map' = dunya cercevesi).
        Gercek sahada bu, SLAM haritasinin olculmus iki noktayla GNSS'e baglanmasina karsilik gelir.
    config/mixed_site_stations.yaml   datum, gnss_zones (RTK tavanlari), localization_zones (hakem)
    config/mixed_site_route.yaml      harita cikarma rotasi, Nav2 gorev noktalari, baslangic pozu,
                                      map_origin
    <panel>/public/mixed_site.png + .json   panel haritasi (MOVERA_WEB_DIR, varsayilan web/)

Dunya orijini = harita orijini = GNSS datumu (ENU).
"""

import math
import os
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)                                    # src/movera_site_mixed
sys.path.insert(0, os.path.join(SITE, "..", "..", "tools"))     # depo kokundeki ortak araclar
import generate_port as gp  # noqa: E402  (SDF yardimcilari: box, cyl, floor, frame, mat ...)

NAME = "mixed_site"
LIDAR_Z = 0.24                 # movera_cart.yaml lidar.height
RES = 0.05
X0, X1, Y0, Y1 = -2.0, 44.0, -12.0, 12.0     # harita siniri

# Bina: ic olculer, duvar, kapi (dogu duvarinda)
BX0, BX1, BY0, BY1 = 0.0, 18.0, -9.0, 9.0
WALL_T, WALL_H = 0.3, 5.0
DOOR_Y = (-2.5, 2.5)

DATUM = {"lat": 40.9650, "lon": 27.0000}
HOME = (3.5, 0.0, 0.0)

COLS = [(6.0, 3.5), (12.0, 3.5), (6.0, -3.5), (12.0, -3.5)]
RACK = (2.0, 15.0, 7.0, BY1)                 # x0, x1, y0, y1 (kuzey duvari boyunca, 2 m derin)
CONTAINERS = [(28.0, 9.6, 2), (34.3, 9.6, 1), (40.6, 9.6, 2)]   # x, y, kat
POLES = [(24.0, -9.5), (40.0, -9.5), (41.0, 3.0), (23.5, 6.5)]
FENCE = (BX1 + WALL_T, 43.6, -11.6, 11.6)     # x0, x1, y0, y1

# RTK kalite tavanlari (movera_gnss.rtk_model): en kotu olan gecerli
GNSS_ZONES = [
    {"name": "depo ici (cati)", "rect": [BX0 - 0.3, BY0 - 0.3, BX1 + 0.3, BY1 + 0.3], "cap": "NONE"},
    {"name": "bina yani", "rect": [BX1 + 0.3, BY0 - 2.0, BX1 + 4.0, BY1 + 2.0], "cap": "FLOAT"},
    {"name": "konteyner golgesi", "rect": [24.5, 7.0, 44.0, Y1], "cap": "FLOAT"},
]

# Konum hakemi (movera_localization) bolgeleri. Varsayilan: outdoor.
#   indoor      LiDAR+harita birincil; GNSS gelse bile reddedilir (cok yollu yansima)
#   transition  ikisi birden; tutarsizlikta RTK FIX kazanir, AMCL yeniden tohumlanir
#   outdoor     RTK birincil; LiDAR kovaryansi buyutulur (seyrek nirengi)
LOCALIZATION_ZONES = [
    {"name": "depo", "rect": [BX0, BY0, BX1 - 1.5, BY1], "type": "indoor"},
    {"name": "kapi", "rect": [BX1 - 1.5, BY0, BX1 + 5.0, BY1], "type": "transition"},
]

# Nav2 gorevi: depo ici -> avlu (acik gok) -> konteyner golgesi -> depoya donus -> sarj
NAV_GOALS = [
    [10.0, -5.5, 0.0],
    [30.0, -6.0, 0.0],
    [37.0, 4.0, math.pi],
    [9.0, 0.0, math.pi],
    [HOME[0], HOME[1], 0.0],
]

# Harita cikarma rotasi (elle surus yerine): [x, y, mod], mod 'path' = yola bak.
# Depo icinde dongu -> kapi -> avluda dongu + orta gecis -> depoya donus ve ilk donguyu tekrar
# (dongu kapanisi). Avluda RTK FIX: georef ciftleri buradan gelir.
SURVEY = [
    [HOME[0], HOME[1], "path"], [9.0, 0.0, "path"], [15.0, 0.0, "path"],
    [15.0, -5.5, "path"], [3.0, -5.5, "path"], [3.0, 5.0, "path"], [15.0, 5.0, "path"], [15.0, 0.0, "path"],
    [21.0, 0.0, "path"], [26.0, -7.0, "path"], [39.0, -7.0, "path"], [39.0, 5.0, "path"],
    [26.0, 5.0, "path"], [26.0, -2.0, "path"], [36.0, -2.0, "path"], [36.0, 1.0, "path"],
    [21.0, 0.0, "path"], [15.0, 0.0, "path"], [15.0, -5.5, "path"], [9.0, -5.5, "path"],
    [9.0, 0.0, "path"], [HOME[0] + 1.5, HOME[1], "path"],
]

CONCRETE = (0.66, 0.66, 0.64)
ASPHALT = (0.30, 0.31, 0.33)
WALL = (0.82, 0.83, 0.85)
STEEL = (0.20, 0.33, 0.62)
BEAM = (0.93, 0.45, 0.08)
WOOD = (0.62, 0.46, 0.27)
CARTON = (0.72, 0.56, 0.36)
GRAY = (0.55, 0.57, 0.60)


# --------------------------------------------------------------------------- yapilar
def building():
    b = ""
    t, h = WALL_T, WALL_H
    zc = h / 2
    b += gp.box((BX0 - t / 2, (BY0 + BY1) / 2, zc), (t, BY1 - BY0 + 2 * t, h), WALL)
    b += gp.box(((BX0 + BX1) / 2, BY1 + t / 2, zc), (BX1 - BX0 + 2 * t, t, h), WALL)
    b += gp.box(((BX0 + BX1) / 2, BY0 - t / 2, zc), (BX1 - BX0 + 2 * t, t, h), WALL)
    lo, hi = DOOR_Y
    b += gp.box((BX1 + t / 2, (BY0 + lo) / 2, zc), (t, lo - BY0, h), WALL)
    b += gp.box((BX1 + t / 2, (hi + BY1) / 2, zc), (t, BY1 - hi, h), WALL)
    b += gp.box((BX1 + t / 2, 0.0, h - 0.5), (t, hi - lo, 1.0), WALL)                    # kapi ustu
    b += gp.box((BX1 + 0.45, 0.0, h - 1.15), (0.6, hi - lo + 0.6, 0.3), BEAM, collide=False)  # kepenk kutusu
    # duvar kolonlari (her 6 m): uzun duz duvar boyunca nirengi
    for x in (6.0, 12.0):
        for y, s in ((BY0, 1), (BY1, -1)):
            b += gp.box((x, y + s * 0.15, zc), (0.40, 0.30, h), (0.70, 0.71, 0.73))
    for x, y in COLS:
        b += gp.box((x, y, zc), (0.40, 0.40, h), (0.70, 0.71, 0.73))
        b += gp.box((x, y, 0.5), (0.60, 0.60, 1.0), gp.YEL)
    # cati (gorsel; RTK'yi rtk_model 'depo ici' bolgesi keser)
    b += gp.box(((BX0 + BX1) / 2, (BY0 + BY1) / 2, h + 0.05), (BX1 - BX0 + 2 * t, BY1 - BY0 + 2 * t, 0.1),
                (0.62, 0.62, 0.64), collide=False, shadow=False)
    return b


def racks():
    """Kuzey duvari boyunca raf: zemin gozleri dolu paletli (LiDAR duz bir cephe gorur, alttan
    gecis yok -> yasak bolgeye gerek yok), ust katlar gorsel."""
    x0, x1, y0, y1 = RACK
    b = ""
    n = int(round((x1 - x0) / 2.6))
    xs = [x0 + i * (x1 - x0) / n for i in range(n + 1)]
    for x in xs:
        for y in (y0 + 0.05, y1 - 0.05):
            b += gp.box((x, y, 2.3), (0.10, 0.10, 4.6), STEEL)
    for a, c in zip(xs[:-1], xs[1:]):
        for z in (1.5, 3.0, 4.5):
            for y in (y0 + 0.05, y1 - 0.05):
                b += gp.box(((a + c) / 2, y, z), (c - a, 0.06, 0.12), BEAM, collide=False)
        for k in (-1, 1):                     # zemin gozu: iki palet + yuk
            px = (a + c) / 2 + k * 0.62
            b += gp.box((px, (y0 + y1) / 2, 0.075), (1.1, y1 - y0 - 0.25, 0.15), WOOD)
            b += gp.box((px, (y0 + y1) / 2, 0.70), (1.05, y1 - y0 - 0.3, 1.1), CARTON)
            for z in (1.56, 3.06):
                b += gp.box((px, (y0 + y1) / 2, z + 0.55), (1.05, y1 - y0 - 0.3, 1.0), CARTON, collide=False)
    # guney duvarinda palet yiginlari (hazirlama alani)
    for x in (2.5, 4.0, 13.0, 14.5):
        b += gp.box((x, BY0 + 0.6, 0.075), (1.2, 0.8, 0.15), WOOD)
        b += gp.box((x, BY0 + 0.6, 0.75), (1.12, 0.74, 1.2), CARTON)
    return b


def yard():
    b = ""
    fx0, fx1, fy0, fy1 = FENCE

    def posts(xa, ya, xb, yb, step=3.0):
        out = ""
        n = max(1, int(math.hypot(xb - xa, yb - ya) / step))
        for i in range(n + 1):
            s = i / n
            out += gp.cyl((xa + s * (xb - xa), ya + s * (yb - ya), 1.0), 0.05, 2.0, GRAY)
        L = math.hypot(xb - xa, yb - ya)
        yaw = math.atan2(yb - ya, xb - xa)
        out += gp.box(((xa + xb) / 2, (ya + yb) / 2, 1.1), (L, 0.02, 1.6), GRAY, yaw=yaw, collide=False)
        return out
    # Cit: sadece direkler (tel orgu LiDAR'da gorunmez) -> acik alanda seyrek nirengi
    b += posts(fx0, fy0, fx1, fy0)
    b += posts(fx1, fy0, fx1, fy1)
    b += posts(fx0, fy1, fx1, fy1)
    b += posts(BX1 + WALL_T, BY0 - WALL_T, fx0, fy0, step=2.0)
    b += posts(BX1 + WALL_T, BY1 + WALL_T, fx0, fy1, step=2.0)
    for i, (x, y, n) in enumerate(CONTAINERS):
        for k in range(n):
            b += gp.container(x, y, k, gp.CONTAINER_COLORS[(i * 3 + k) % len(gp.CONTAINER_COLORS)])
    for (x, y) in POLES:
        b += gp.cyl((x, y, 4.0), 0.12, 8.0, (0.6, 0.6, 0.62))
        b += gp.box((x, y, 0.2), (0.5, 0.5, 0.4), gp.YEL)
    # avluda bekleyen paletler (yuk alma alani)
    for x, y in ((33.0, -9.5), (34.4, -9.5), (36.0, -9.5)):
        b += gp.box((x, y, 0.075), (1.2, 0.8, 0.15), WOOD)
        b += gp.box((x, y, 0.65), (1.12, 0.74, 1.0), (0.80, 0.84, 0.86))
    # RTK baz istasyonu anteni (bina catisinda, gorsel)
    b += gp.cyl((1.5, 7.5, WALL_H + 0.8), 0.04, 1.4, (0.85, 0.85, 0.85), collide=False)
    b += gp.box((1.5, 7.5, WALL_H + 1.55), (0.35, 0.35, 0.12), (0.95, 0.95, 0.95), collide=False)
    return b


def markings():
    b = ""
    b += gp.floor((BX0 + BX1) / 2, (BY0 + BY1) / 2, BX1 - BX0, BY1 - BY0, CONCRETE, 0.0015)
    b += gp.floor((BX1 + X1) / 2, (Y0 + Y1) / 2, X1 - BX1, Y1 - Y0, ASPHALT, 0.0015)
    b += gp.floor(BX1 + 0.15, 0.0, 0.3, DOOR_Y[1] - DOOR_Y[0], gp.YEL, 0.0025)       # esik
    b += gp.frame(HOME[0], HOME[1], 2.8, 1.8, gp.ZONE_COLOR["charge"])
    for gx, gy, _ in NAV_GOALS[:-1]:
        b += gp.frame(gx, gy, 2.8, 1.8, gp.ZONE_COLOR["storage"])
    for x in range(21, 42, 3):                                                         # avlu yolu
        b += gp.floor(x + 0.75, -2.0, 1.5, 0.12, (0.92, 0.92, 0.92), 0.003)
    return b


def world_sdf():
    return f"""<?xml version="1.0"?>
<!-- src/movera_site_mixed/tools/generate_mixed_site.py ile uretildi. Elle duzenlemek yerine uretici dosyayi degistirin. -->
<sdf version="1.9">
  <world name="movera_mixed_site">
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
      <max_step_size>0.002</max_step_size>
      <real_time_factor>1.0</real_time_factor>
      <real_time_update_rate>500</real_time_update_rate>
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
          <geometry><plane><normal>0 0 1</normal><size>80 50</size></plane></geometry>
          <surface><friction><ode><mu>1.0</mu><mu2>1.0</mu2></ode></friction></surface>
        </collision>
        <visual name="visual">
          <cast_shadows>false</cast_shadows>
          <geometry><plane><normal>0 0 1</normal><size>80 50</size></plane></geometry>
          {gp.mat((0.40, 0.45, 0.38))}
        </visual>
      </link>
    </model>
{gp.static_model("mixed_building", building() + racks())}{gp.static_model("mixed_yard", yard())}{gp.static_model("mixed_markings", markings())}
  </world>
</sdf>
"""


# --------------------------------------------------------------------------- harita
def rasterize(path_base):
    W, H = int(round((X1 - X0) / RES)), int(round((Y1 - Y0) / RES))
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
    with open(path_base + ".pgm", "wb") as f:
        f.write(f"P5\n{W} {H}\n255\n".encode())
        f.write(bytes(img))
    with open(path_base + ".yaml", "w") as f:
        f.write(f"image: {os.path.basename(path_base)}.pgm\nmode: trinary\nresolution: {RES}\n"
                f"origin: [{X0}, {Y0}, 0]\nnegate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.25\n\n"
                f"# src/movera_site_mixed/tools/generate_mixed_site.py: dunya geometrisinin z = {LIDAR_Z} m kesiti.\n"
                "# 'map' cercevesi = dunya = GNSS datumu (ENU). Navigasyon ve AMCL bu haritayi kullanir.\n")
    # panel haritasi (filo ayari mixed_site_fleet.yaml: map: mixed_site); map = dunya
    gp.write_panel_map(NAME, img, W, H, (X0, Y0), RES)
    print(f"harita: {W}x{H}, {len(gp.OBST)} engel")


# --------------------------------------------------------------------------- ayarlar
def write_config():
    cfg = os.path.join(SITE, "config")
    os.makedirs(cfg, exist_ok=True)
    stations = {
        "scenario": NAME,
        "datum": DATUM,
        "home": list(HOME),
        "stations": {},
        "gnss_zones": GNSS_ZONES,
        "localization_zones": LOCALIZATION_ZONES,
    }
    with open(os.path.join(cfg, f"{NAME}_stations.yaml"), "w") as f:
        f.write("# src/movera_site_mixed/tools/generate_mixed_site.py ile uretildi. Dunya ile ayni olmali.\n"
                "# rtk_simulator (gnss_zones), navsat_transform (datum), localization_arbiter (localization_zones)\n")
        yaml.safe_dump(stations, f, sort_keys=False, allow_unicode=True)
    route = {
        "world": NAME,
        "home": list(HOME),
        "map_origin": [0.0, 0.0, 0.0],          # harita dunya (GNSS datum) cercevesinde
        "lidar_z": LIDAR_Z,
        "route": SURVEY,
        "nav_goals": [[round(v, 5) for v in g] for g in NAV_GOALS],
        "keepout": [],
    }
    with open(os.path.join(cfg, f"{NAME}_route.yaml"), "w") as f:
        f.write("# src/movera_site_mixed/tools/generate_mixed_site.py ile uretildi. Dunya ile ayni olmali.\n"
                "# route: harita cikarma rotasi [x, y, mod] (dunya); nav_goals: [x, y, yaw] map (= dunya)\n"
                "# SLAM haritasinin 'map' cercevesi home'dur; georef sonrasi map_origin (= dunya) olur\n")
        yaml.safe_dump(route, f, sort_keys=False)


def main():
    gp.OBST.clear()
    gp._n[0] = 0
    gp.LIDAR_Z = LIDAR_Z
    os.makedirs(os.path.join(SITE, "worlds"), exist_ok=True)
    with open(os.path.join(SITE, "worlds", f"{NAME}.world"), "w") as f:
        f.write(world_sdf())
    maps = os.path.join(SITE, "maps")
    os.makedirs(maps, exist_ok=True)
    rasterize(os.path.join(maps, NAME))
    write_config()
    print(f"tamam: {NAME}")


if __name__ == "__main__":
    main()
