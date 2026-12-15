#!/usr/bin/env python3
"""MOVERA acik alan (outdoor) dunyasi uretici - tek robot, MOVERA Cart, sadece RTK-GNSS.

50 x 34 m citle cevrili konteyner / stok sahasi. Cati yok; konum RTK + teker + IMU (EKF):

    BATI    (x 0-8)    sarj noktasi (HOME), saha ofisi (konteyner kabin)
    ORTA    (x 9-34)   iki sira konteyner yigini (1-3 kat), aralarinda 11 m ana yol;
                       yiginlarin dibinde RTK FLOAT (gok yarim kapali, cok yollu yansima)
    DOGU    (x 36-50)  yukleme sundurmasi (cati -> FLOAT), park etmis romork, bekleyen paletler
    CEVRE              cit direkleri, isik direkleri

Calistir:  python3 src/movera_site_outdoor/tools/generate_outdoor_site.py
Uretilenler (hepsi src/movera_site_outdoor altinda):
    worlds/outdoor_site.world
    maps/outdoor_site.pgm + .yaml
        LiDAR tarama yuksekligindeki (0.24 m) engeller. Konum icin degil (AMCL yok), Nav2
        planlayicisinin sabit engelleri bilmesi icin. 'map' = dunya = GNSS datumu (ENU).
    config/outdoor_site_stations.yaml   datum, gnss_zones (RTK tavanlari)
    config/outdoor_site_route.yaml      Nav2 gorev noktalari, baslangic pozu, map_origin
"""

import math
import os
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)                                    # src/movera_site_outdoor
sys.path.insert(0, os.path.join(SITE, "..", "..", "tools"))     # depo kokundeki ortak araclar
import generate_port as gp  # noqa: E402  (SDF yardimcilari: box, cyl, floor, frame, mat ...)

NAME = "outdoor_site"
LIDAR_Z = 0.24                 # movera_cart.yaml lidar.height
RES = 0.05
X0, X1, Y0, Y1 = -1.0, 51.0, -18.0, 18.0     # harita siniri
FENCE = (0.0, 50.0, -17.0, 17.0)             # x0, x1, y0, y1

DATUM = {"lat": 40.9700, "lon": 27.0100}
HOME = (4.0, 0.0, 0.0)

CONT_X = [12.0, 18.3, 24.6, 30.9]
CONT_ROWS = [7.0, -7.0]
CANOPY = (38.0, 48.0, 4.0, 14.0)             # x0, x1, y0, y1: yukleme sundurmasi
POLES = [(8.0, 15.5), (36.0, 15.5), (8.0, -15.5), (36.0, -15.5), (48.5, -2.0)]
OFFICE = (4.0, 12.5)

# RTK kalite tavanlari (movera_gnss.rtk_model): en kotu olan gecerli. Cati olmayan sahada NONE yok.
GNSS_ZONES = [
    {"name": "kuzey yigin dibi", "rect": [8.5, 4.5, 34.5, 10.0], "cap": "FLOAT"},
    {"name": "guney yigin dibi", "rect": [8.5, -10.0, 34.5, -4.5], "cap": "FLOAT"},
    {"name": "yukleme sundurmasi", "rect": [CANOPY[0] - 0.5, CANOPY[2] - 0.5, CANOPY[1] + 0.5, CANOPY[3] + 0.5],
     "cap": "FLOAT"},
]

# Nav2 gorevi: ana yol -> dogu -> guney yigin arkasi -> kuzey yigin arkasi -> sarj
NAV_GOALS = [
    [22.0, 0.0, 0.0],
    [43.0, -6.0, -math.pi / 2],
    [26.0, -12.5, math.pi],
    [12.0, 12.5, 0.0],
    [HOME[0], HOME[1], 0.0],
]

ASPHALT = (0.30, 0.31, 0.33)
GRAVEL = (0.52, 0.50, 0.46)
GRAY = (0.55, 0.57, 0.60)
WOOD = (0.62, 0.46, 0.27)


# --------------------------------------------------------------------------- yapilar
def fence_posts(xa, ya, xb, yb, step=3.0):
    out = ""
    n = max(1, int(math.hypot(xb - xa, yb - ya) / step))
    for i in range(n + 1):
        s = i / n
        out += gp.cyl((xa + s * (xb - xa), ya + s * (yb - ya), 1.0), 0.05, 2.0, GRAY)
    L = math.hypot(xb - xa, yb - ya)
    yaw = math.atan2(yb - ya, xb - xa)
    out += gp.box(((xa + xb) / 2, (ya + yb) / 2, 1.1), (L, 0.02, 1.6), GRAY, yaw=yaw, collide=False)
    return out


def site():
    b = ""
    fx0, fx1, fy0, fy1 = FENCE
    # Cit: sadece direkler (tel orgu LiDAR'da gorunmez); bati kenarinda 6 m giris kapisi
    b += fence_posts(fx0, fy0, fx1, fy0) + fence_posts(fx1, fy0, fx1, fy1) + fence_posts(fx0, fy1, fx1, fy1)
    b += fence_posts(fx0, fy0, fx0, -3.0) + fence_posts(fx0, 3.0, fx0, fy1)
    i = 0
    for row_y in CONT_ROWS:
        for k, x in enumerate(CONT_X):
            levels = 1 + ((k * 5 + int(row_y)) % 3)
            for lv in range(levels):
                b += gp.container(x, row_y, lv, gp.CONTAINER_COLORS[(i + lv * 3) % len(gp.CONTAINER_COLORS)])
            i += 1
    # saha ofisi (kabin konteyner) + merdiven
    ox, oy = OFFICE
    b += gp.box((ox, oy, 1.3), (6.0, 2.5, 2.6), (0.90, 0.90, 0.86))
    b += gp.box((ox, oy - 1.55, 0.4), (1.2, 0.6, 0.8), GRAY)
    # yukleme sundurmasi: 4 dikme + cati (gorsel)
    cx0, cx1, cy0, cy1 = CANOPY
    for x in (cx0, cx1):
        for y in (cy0, cy1):
            b += gp.box((x, y, 3.0), (0.3, 0.3, 6.0), (0.35, 0.38, 0.42))
    b += gp.box(((cx0 + cx1) / 2, (cy0 + cy1) / 2, 6.05), (cx1 - cx0 + 0.6, cy1 - cy0 + 0.6, 0.1),
                (0.65, 0.66, 0.68), collide=False, shadow=False)
    # sundurma altinda romork (kasasi 1.2 m'de; LiDAR tekerleri ve destek ayaklarini gorur)
    tx, ty = (cx0 + cx1) / 2, cy1 - 2.5
    b += gp.box((tx, ty, 1.35), (9.0, 2.5, 0.3), (0.25, 0.27, 0.30))
    for x in (tx + 2.5, tx + 3.6):
        for y in (ty - 1.0, ty + 1.0):
            b += gp.cyl((x, y, 0.5), 0.5, 1.0, (0.08, 0.08, 0.08))      # basit teker (dik silindir)
    for y in (ty - 0.9, ty + 0.9):
        b += gp.box((tx - 2.0, y, 0.6), (0.15, 0.15, 1.2), GRAY)          # destek ayaklari
    # bekleyen paletler (sundurma onunde)
    for x in (40.0, 41.5, 43.0):
        b += gp.box((x, cy0 - 1.5, 0.075), (1.2, 0.8, 0.15), WOOD)
        b += gp.box((x, cy0 - 1.5, 0.65), (1.12, 0.74, 1.0), (0.80, 0.84, 0.86))
    for (x, y) in POLES:
        b += gp.cyl((x, y, 4.0), 0.12, 8.0, (0.6, 0.6, 0.62))
        b += gp.box((x, y, 0.2), (0.5, 0.5, 0.4), gp.YEL)
    # RTK baz istasyonu (ofis catisinda, gorsel)
    b += gp.cyl((ox + 2.0, oy, 3.3), 0.04, 1.4, (0.85, 0.85, 0.85), collide=False)
    b += gp.box((ox + 2.0, oy, 4.05), (0.35, 0.35, 0.12), (0.95, 0.95, 0.95), collide=False)
    return b


def markings():
    b = ""
    fx0, fx1, fy0, fy1 = FENCE
    b += gp.floor((fx0 + fx1) / 2, (fy0 + fy1) / 2, fx1 - fx0, fy1 - fy0, GRAVEL, 0.0015)
    b += gp.floor((fx0 + fx1) / 2, 0.0, fx1 - fx0, 9.0, ASPHALT, 0.002)              # ana yol
    for x in range(2, 48, 3):
        b += gp.floor(x + 0.75, 0.0, 1.5, 0.12, (0.92, 0.92, 0.92), 0.003)
    b += gp.frame(HOME[0], HOME[1], 2.8, 1.8, gp.ZONE_COLOR["charge"])
    for gx, gy, _ in NAV_GOALS[:-1]:
        b += gp.frame(gx, gy, 2.8, 1.8, gp.ZONE_COLOR["storage"])
    return b


def world_sdf():
    return f"""<?xml version="1.0"?>
<!-- src/movera_site_outdoor/tools/generate_outdoor_site.py ile uretildi. Elle duzenlemek yerine uretici dosyayi degistirin. -->
<sdf version="1.9">
  <world name="movera_outdoor_site">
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
          <geometry><plane><normal>0 0 1</normal><size>90 60</size></plane></geometry>
          <surface><friction><ode><mu>1.0</mu><mu2>1.0</mu2></ode></friction></surface>
        </collision>
        <visual name="visual">
          <cast_shadows>false</cast_shadows>
          <geometry><plane><normal>0 0 1</normal><size>90 60</size></plane></geometry>
          {gp.mat((0.40, 0.45, 0.38))}
        </visual>
      </link>
    </model>
{gp.static_model("outdoor_yard", site())}{gp.static_model("outdoor_markings", markings())}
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
                f"# src/movera_site_outdoor/tools/generate_outdoor_site.py: dunya geometrisinin z = {LIDAR_Z} m kesiti.\n"
                "# 'map' cercevesi = dunya = GNSS datumu (ENU). Nav2 sabit engel katmani (konum RTK'dan).\n")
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
        "localization_zones": [],
    }
    with open(os.path.join(cfg, f"{NAME}_stations.yaml"), "w") as f:
        f.write("# src/movera_site_outdoor/tools/generate_outdoor_site.py ile uretildi. Dunya ile ayni olmali.\n"
                "# rtk_simulator (gnss_zones), navsat_transform (datum)\n")
        yaml.safe_dump(stations, f, sort_keys=False, allow_unicode=True)
    route = {
        "world": NAME,
        "home": list(HOME),
        "map_origin": [0.0, 0.0, 0.0],          # harita dunya (GNSS datum) cercevesinde
        "lidar_z": LIDAR_Z,
        "nav_goals": [[round(v, 5) for v in g] for g in NAV_GOALS],
        "keepout": [],
    }
    with open(os.path.join(cfg, f"{NAME}_route.yaml"), "w") as f:
        f.write("# src/movera_site_outdoor/tools/generate_outdoor_site.py ile uretildi. Dunya ile ayni olmali.\n"
                "# nav_goals: [x, y, yaw] map (= dunya) cercevesinde\n")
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
