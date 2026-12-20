#!/usr/bin/env python3
"""MOVERA kapali depo (indoor SLAM) dunyasi uretici - tek robot, MOVERA Cart.

36 x 22 m tek holluk depo. Amac 2D LiDAR SLAM'i gercekci bir ortamda denemek:

    BATI   (x 0-8)    sarj istasyonu, ofis odasi (KB kosesi), hazirlama paletleri
    ORTA   (x 8-28)   3 sira cift tarafli raf (2 bloka bolunmus, ortada 2 m capraz koridor)
                      raf ayaklari + koruyucular, zeminde dolu/bos goz (LiDAR goz bosluklarindan
                      karsi koridoru gorur), 2.8 m koridorlar
    DOGU   (x 28-36)  4 yukleme kapisi (duvarda girinti), sevkiyat paletleri, park etmis forklift
    DUVARLAR          her 6 m'de bir kolon cikintisi (uzun duz duvar SLAM'i zorlar; gercekte de
                      yapisal kolonlar vardir)

Calistir:  python3 src/movera_site_indoor/tools/generate_warehouse.py
Uretilenler (hepsi src/movera_site_indoor altinda):
    worlds/indoor_warehouse.world
    maps/indoor_warehouse_truth.pgm + .yaml
        LiDAR tarama yuksekligindeki (0.24 m) gercek engeller. Navigasyon icin DEGIL, SLAM
        haritasinin kalitesini olcmek icin (ground truth).
    config/indoor_warehouse_route.yaml
        harita cikarma rotasi (elle surus yerine), Nav2 gorev noktalari ve baslangic pozu.
    config/indoor_warehouse_fleet.yaml
        filo modu (site.launch.py mode:=fleet): sehpa istasyonlari, ilk sehpalar, robot (cart1),
        ornek siparisler. DUNYA cercevesinde; launch SLAM 'map' cercevesine (home) cevirir.
    <panel>/public/indoor_warehouse.png + .json
        panel haritasi (MOVERA_WEB_DIR, varsayilan web/), SLAM 'map' cercevesinde (orijin = HOME).

Dunya orijini depo GB ic kosesi. Robot HOME'da baslar; SLAM haritasinin 'map' cercevesi
robotun baslangic pozudur (kalite olcumu bu donusumu kullanir).
"""

import math
import os
import random
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)                                    # src/movera_site_indoor
sys.path.insert(0, os.path.join(SITE, "..", "..", "tools"))     # depo kokundeki ortak araclar
import generate_port as gp  # noqa: E402  (SDF yardimcilari: box, cyl, floor, frame, mat ...)

NAME = "indoor_warehouse"
LIDAR_Z = 0.24                 # movera_cart.yaml lidar.height
RES = 0.05
X0, Y0, X1, Y1 = 0.0, 0.0, 36.0, 22.0       # ic olculer
MARGIN = 1.0                                 # gercek harita disariya 1 m pay
WALL_T, WALL_H = 0.30, 6.0

HOME = (3.5, 3.0, 0.0)

# raf bloklari: (x0, x1, y_merkez); blok derinligi 2 x 1.1 m (sirt sirta iki raf)
RACK_DEPTH = 1.1
RACK_ROWS = [6.0, 11.0, 16.0]
RACK_SPANS = [(8.6, 16.7), (21.0, 29.1)]   # arada 4.3 m capraz koridor: 2.4 m govde burada doner
BAY = 2.7
LEVELS = [1.55, 3.05, 4.55]                  # kiris yukseklikleri (zemin gozu paletli)

CORRIDORS = (7.2, 30.4, (RACK_SPANS[0][1] + RACK_SPANS[1][0]) / 2)   # W, E, C (rota ve hedefler)

COLS = [(4.0, 8.5), (4.0, 13.5), (33.5, 8.5), (33.5, 13.5)]
DOCK_DOORS_Y = [3.5, 8.0, 14.0, 18.5]
OFFICE = (0.0, 16.0, 5.5, 22.0)              # x0 y0 x1 y1, kapi dogu duvarinda

CONCRETE = (0.66, 0.66, 0.64)
WALL = (0.82, 0.83, 0.85)
STEEL = (0.20, 0.33, 0.62)
BEAM = (0.93, 0.45, 0.08)
GUARD = (0.98, 0.80, 0.05)
WOOD = (0.62, 0.46, 0.27)
CARTON = (0.72, 0.56, 0.36)
WRAP = (0.80, 0.84, 0.86)

RNG = random.Random(7)

# Filo modu (MOVERA Cart sehpa tasima). Dunya cercevesi; poz = sehpa merkezi, yon = arabanin sehpanin
# altina girdigi yon. Hazirlik noktasi bu yonde ~3.1 m geride (robot_profile.cart_agent_params
# predock_distance); birakinca araba ayni kadar geri cikar. Yuklu araba (2.84 x 2.04 m) raf arasi
# koridorlarda (2.8 m) donemez: istasyonlar bati bolgesinde, kuzey ana koridorda ve dogu bolgesinde.
FLEET_STATIONS = {
    "CH_CART": (HOME[0], HOME[1], HOME[2], "charge"),     # park / sarj (HOME)
    # bati: sarjin kuzeyi, kolon (4.0, 8.5) ile hazirlama paletlerinin onu; guneyden girilir
    "DEPO_A": (4.5, 6.2, math.pi / 2, "buffer"),
    # kuzey ana koridor bati ucu (raflar y 17.1'e kadar, kuzey duvari 22); batidan girilir
    "DEPO_B": (11.5, 19.6, 0.0, "buffer"),
    # dogu: sevkiyat paletleri (y <= 4.1) ile kolon (33.5, 8.5) arasi; geri cikista raf ucuna
    # (x 29.28) >= 18 cm kalir
    "SEVK_1": (33.8, 6.0, 0.0, "yard"),
    # kuzey ana koridor dogu kismi
    "SEVK_2": (24.0, 19.6, 0.0, "yard"),
}
# Baslangicta konan sehpalar [x, y, yaw_derece]: kayittan bilerek birkac cm / derece kaydirilmis
# (sehpayi insan / forklift koyar); araba gercek yeri LiDAR ile olcer.
FLEET_STANDS = {"stand_A": (4.62, 6.08, 93.0), "stand_B": (11.35, 19.72, -3.0)}
FLEET_INITIAL = {"DEPO_A": "stand_A", "DEPO_B": "stand_B"}


# --------------------------------------------------------------------------- yapilar
def walls():
    b = ""
    t, h = WALL_T, WALL_H
    zc = h / 2
    # bati, kuzey, guney duz; dogu duvari kapi girintili
    b += gp.box((X0 - t / 2, (Y0 + Y1) / 2, zc), (t, Y1 - Y0 + 2 * t, h), WALL)
    b += gp.box(((X0 + X1) / 2, Y1 + t / 2, zc), (X1 - X0 + 2 * t, t, h), WALL)
    b += gp.box(((X0 + X1) / 2, Y0 - t / 2, zc), (X1 - X0 + 2 * t, t, h), WALL)
    door_w, recess = 3.0, 0.45
    edges = [Y0] + [v for y in DOCK_DOORS_Y for v in (y - door_w / 2, y + door_w / 2)] + [Y1]
    for y_lo, y_hi in zip(edges[0::2], edges[1::2]):
        b += gp.box((X1 + t / 2, (y_lo + y_hi) / 2, zc), (t, y_hi - y_lo, h), WALL)
    for y in DOCK_DOORS_Y:
        # kapali seksiyonel kapi girintide; yanlarda tampon ve isaret
        b += gp.box((X1 + recess, y, 2.0), (0.08, door_w, 4.0), (0.55, 0.58, 0.62))
        for s in (-1, 1):
            b += gp.box((X1 + recess / 2, y + s * (door_w / 2 + 0.0), zc), (recess, 0.06, h), WALL)
            b += gp.box((X1 - 0.12, y + s * (door_w / 2 - 0.25), 0.5), (0.25, 0.35, 1.0), (0.1, 0.1, 0.1))
        b += gp.box((X1 - 0.05, y, 4.4), (0.05, door_w, 0.25), GUARD, collide=False)
    # duvar kolonlari (her 6 m)
    for x in range(6, 36, 6):
        for y, s in ((Y0, 1), (Y1, -1)):
            b += gp.box((x, y + s * 0.15, zc), (0.40, 0.30, h), (0.70, 0.71, 0.73))
    for y in (6.0, 12.0):
        b += gp.box((X0 + 0.15, y, zc), (0.30, 0.40, h), (0.70, 0.71, 0.73))
    # ic kolonlar + koruyucu
    for x, y in COLS:
        b += gp.box((x, y, zc), (0.40, 0.40, h), (0.70, 0.71, 0.73))
        b += gp.box((x, y, 0.5), (0.60, 0.60, 1.0), GUARD)
    # cati makaslari (gorsel)
    for x in range(3, 36, 6):
        b += gp.box((x, (Y0 + Y1) / 2, h - 0.3), (0.25, Y1 - Y0, 0.5), (0.5, 0.5, 0.52), collide=False)
    return b


def office():
    x0, y0, x1, y1 = OFFICE
    t, h = 0.15, 3.0
    b = ""
    b += gp.box(((x0 + x1) / 2, y0 + t / 2, 0.5), (x1 - x0, t, 1.0), (0.78, 0.78, 0.80))      # alt panel
    b += gp.box(((x0 + x1) / 2, y0 + t / 2, 2.0), (x1 - x0, 0.04, 2.0), (0.55, 0.70, 0.80),
                collide=False)                                                                     # cam (LiDAR ustunde)
    door = (19.0, 20.2)
    b += gp.box((x1 - t / 2, (y0 + door[0]) / 2, h / 2), (t, door[0] - y0, h), (0.78, 0.78, 0.80))
    b += gp.box((x1 - t / 2, (door[1] + y1) / 2, h / 2), (t, y1 - door[1], h), (0.78, 0.78, 0.80))
    b += gp.box((x1 - t / 2, sum(door) / 2, h - 0.25), (t, door[1] - door[0], 0.5), (0.78, 0.78, 0.80))
    b += gp.box(((x0 + x1) / 2, (y0 + y1) / 2, h + 0.05), (x1 - x0, y1 - y0, 0.1), (0.7, 0.7, 0.72),
                collide=False)
    # ic: masa, dolap
    b += gp.box((2.0, 19.5, 0.38), (1.6, 0.8, 0.76), (0.45, 0.35, 0.25))
    b += gp.box((0.4, 17.2, 1.0), (0.5, 1.6, 2.0), (0.6, 0.6, 0.62))
    return b


def pallet_with_load(x, y, yaw=0.0, h=None, color=None):
    """Zemindeki palet + yuk (LiDAR yuku gorur, palet ayaklari tarama duzleminin altinda)."""
    h = h if h is not None else RNG.uniform(0.6, 1.4)
    color = color or (CARTON if RNG.random() < 0.7 else WRAP)
    b = gp.box((x, y, 0.075), (1.2, 0.8, 0.15), WOOD, yaw=yaw)
    b += gp.box((x, y, 0.15 + h / 2), (1.12, 0.74, h), color, yaw=yaw)
    return b


def racks():
    b = ""
    for yc in RACK_ROWS:
        for x0, x1 in RACK_SPANS:
            n_bays = int(round((x1 - x0) / BAY))
            xs = [x0 + i * (x1 - x0) / n_bays for i in range(n_bays + 1)]
            for face in (-1, 1):
                yf = yc + face * RACK_DEPTH          # koridor tarafi ayak cizgisi
                yb = yc + face * 0.05                # sirt tarafi ayak cizgisi
                for x in xs:
                    for yy in (yf, yb):
                        b += gp.box((x, yy, 2.6), (0.10, 0.08, 5.2), STEEL)
                    # koridora bakan ayakta sari koruyucu
                    b += gp.box((x, yf + face * 0.08, 0.2), (0.22, 0.10, 0.4), GUARD)
                for z in LEVELS:
                    for yy in (yf, yb):
                        b += gp.box(((x0 + x1) / 2, yy, z), (x1 - x0, 0.05, 0.12), BEAM, collide=False)
                    # ust gozlerde yuk (gorsel)
                    for i in range(n_bays):
                        if RNG.random() < 0.8:
                            cx = (xs[i] + xs[i + 1]) / 2
                            hh = RNG.uniform(0.7, 1.2)
                            b += gp.box((cx, yc + face * 0.58, z + 0.06 + hh / 2),
                                        (BAY - 0.3, 0.95, hh),
                                        CARTON if RNG.random() < 0.6 else WRAP, collide=False)
                # zemin gozu: bazilari bos (LiDAR goz arasindan karsiya bakar)
                for i in range(n_bays):
                    if RNG.random() < 0.7:
                        cx = (xs[i] + xs[i + 1]) / 2
                        for k in (-0.6, 0.6):
                            b += pallet_with_load(cx + k, yc + face * 0.58, math.pi / 2, RNG.uniform(0.9, 1.3))
            # blok uclari: capraz bag levhasi (end-of-aisle koruma)
            for x in (x0 - 0.12, x1 + 0.12):
                b += gp.box((x, yc, 0.35), (0.12, 2 * RACK_DEPTH + 0.2, 0.7), GUARD)
    return b


def zones():
    """Hazirlama / sevkiyat paletleri, forklift, sarj istasyonu, cesitli."""
    b = ""
    # sarj istasyonu (bati duvari)
    b += gp.box((X0 + 0.25, HOME[1], 0.6), (0.4, 0.9, 1.2), (0.25, 0.27, 0.30))
    b += gp.box((X0 + 0.46, HOME[1], 0.9), (0.02, 0.4, 0.25), (0.15, 0.85, 0.35), collide=False,
                emissive=(0.1, 0.6, 0.2))
    # bati hazirlama alani
    for x, y in ((2.2, 8.5), (2.2, 10.0), (2.2, 11.5)):
        b += pallet_with_load(x, y, 0.0)
    # dogu sevkiyat seritleri
    for y0 in (2.4, 15.6):
        for i in range(3):
            for j in range(2):
                if (i, j) != (2, 1):
                    b += pallet_with_load(32.4 + i * 1.5, y0 + j * 1.1, math.pi / 2)
    # park etmis forklift (sasi + direk + catal)
    fx, fy = 33.6, 11.0
    b += gp.box((fx, fy, 0.55), (2.2, 1.1, 1.1), (0.95, 0.55, 0.05))
    b += gp.box((fx + 0.6, fy, 1.6), (0.9, 1.0, 1.0), (0.15, 0.15, 0.15), collide=False)
    b += gp.box((fx - 1.2, fy, 1.6), (0.15, 0.9, 3.2), (0.25, 0.25, 0.25))
    for s in (-0.3, 0.3):
        b += gp.box((fx - 1.85, fy + s, 0.06), (1.1, 0.12, 0.05), (0.2, 0.2, 0.2))
    # copler, yangin dolabi, merdiven
    for x, y in ((5.0, 0.6), (27.5, 21.0)):
        b += gp.cyl((x, y, 0.45), 0.3, 0.9, (0.15, 0.45, 0.2))
    b += gp.box((14.0, Y1 - 0.25, 1.0), (0.8, 0.3, 2.0), (0.8, 0.1, 0.1))
    b += gp.box((22.0, Y0 + 0.4, 0.9), (1.4, 0.6, 1.8), (0.4, 0.42, 0.45))
    # ofis onunde bariyer
    for y in (16.3, 17.6):
        b += gp.cyl((6.0, y, 0.5), 0.06, 1.0, GUARD)
    b += gp.box((6.0, 16.95, 0.9), (0.06, 1.3, 0.08), GUARD)
    return b


def markings():
    b = gp.floor((X0 + X1) / 2, (Y0 + Y1) / 2, X1 - X0, Y1 - Y0, CONCRETE, 0.0015)
    # yaya yolu ve koridor cizgileri
    for yc in RACK_ROWS:
        for x0, x1 in RACK_SPANS:
            for s in (-1, 1):
                b += gp.floor((x0 + x1) / 2, yc + s * (RACK_DEPTH + 0.25), x1 - x0, 0.08, GUARD, 0.003)
    b += gp.floor(18.0, 1.0, 34.0, 0.10, (0.2, 0.6, 0.25), 0.003)
    b += gp.frame(HOME[0], HOME[1], 2.8, 1.8, (0.95, 0.85, 0.25))
    for y in DOCK_DOORS_Y:
        b += gp.frame(X1 - 2.0, y, 3.0, 2.6, (0.95, 0.95, 0.95))
    return b


def world_sdf():
    return f"""<?xml version="1.0"?>
<!-- src/movera_site_indoor/tools/generate_warehouse.py ile uretildi. Elle duzenlemek yerine uretici dosyayi degistirin. -->
<sdf version="1.9">
  <world name="movera_indoor_warehouse">
    <gravity>0 0 -9.81</gravity>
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
      <ambient>0.60 0.60 0.62 1</ambient>
      <background>0.70 0.74 0.80 1</background>
      <shadows>false</shadows>
    </scene>
    <light type="directional" name="sun">
      <cast_shadows>false</cast_shadows>
      <pose>0 0 30 0 0 0</pose>
      <diffuse>0.9 0.9 0.88 1</diffuse>
      <specular>0.2 0.2 0.2 1</specular>
      <direction>-0.3 0.4 -0.85</direction>
    </light>
    <model name="ground_plane">
      <static>true</static>
      <link name="link">
        <collision name="collision">
          <geometry><plane><normal>0 0 1</normal><size>60 40</size></plane></geometry>
          <surface><friction><ode><mu>1.0</mu><mu2>1.0</mu2></ode></friction></surface>
        </collision>
        <visual name="visual">
          <cast_shadows>false</cast_shadows>
          <geometry><plane><normal>0 0 1</normal><size>60 40</size></plane></geometry>
          {gp.mat((0.45, 0.45, 0.44))}
        </visual>
      </link>
    </model>
{gp.static_model("warehouse_building", walls() + office())}{gp.static_model("warehouse_racks", racks())}{gp.static_model("warehouse_zones", zones())}{gp.static_model("warehouse_markings", markings())}
  </world>
</sdf>
"""


# --------------------------------------------------------------------------- gercek harita
def rasterize(path_base):
    ox, oy = X0 - MARGIN, Y0 - MARGIN
    W, H = int(round((X1 - X0 + 2 * MARGIN) / RES)), int(round((Y1 - Y0 + 2 * MARGIN) / RES))
    img = bytearray([254]) * (W * H)
    for (cx, cy, sx, sy, yaw) in gp.OBST:
        c, s = math.cos(yaw), math.sin(yaw)
        hx, hy = sx / 2, sy / 2
        ext = abs(c) * hx + abs(s) * hy, abs(s) * hx + abs(c) * hy
        i0, i1 = int((cx - ext[0] - ox) / RES), int((cx + ext[0] - ox) / RES) + 1
        j0, j1 = int((cy - ext[1] - oy) / RES), int((cy + ext[1] - oy) / RES) + 1
        for i in range(max(0, i0), min(W, i1)):
            wx = ox + (i + 0.5) * RES - cx
            for j in range(max(0, j0), min(H, j1)):
                wy = oy + (j + 0.5) * RES - cy
                lx, ly = c * wx + s * wy, -s * wx + c * wy
                if abs(lx) <= hx + 1e-9 and abs(ly) <= hy + 1e-9:
                    img[(H - 1 - j) * W + i] = 0
    with open(path_base + ".pgm", "wb") as f:
        f.write(f"P5\n{W} {H}\n255\n".encode())
        f.write(bytes(img))
    with open(path_base + ".yaml", "w") as f:
        f.write(f"image: {os.path.basename(path_base)}.pgm\nmode: trinary\nresolution: {RES}\n"
                f"origin: [{ox}, {oy}, 0]\nnegate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.25\n\n"
                f"# src/movera_site_indoor/tools/generate_warehouse.py: dunya geometrisinin z = {LIDAR_Z} m kesiti (ground truth).\n"
                "# SLAM haritasinin kalitesini olcmek icindir, navigasyonda kullanilmaz.\n")
    print(f"gercek harita: {W}x{H}, {len(gp.OBST)} engel")
    return img, W, H, (ox, oy)


def write_panel_map(img, W, H, origin):
    """Panel haritasi SLAM 'map' cercevesinde (filo ve robot pozlari orada). map = HOME pozu;
    HOME yonu 0 oldugundan cevirme yalniz oteleme: resim aynen kullanilir."""
    assert HOME[2] == 0.0, "panel haritasi yalniz oteleme destekler (HOME yaw = 0)"
    gp.write_panel_map(NAME, img, W, H, (origin[0] - HOME[0], origin[1] - HOME[1]), RES)


# --------------------------------------------------------------------------- rota
def route():
    """Harita cikarma rotasi. Her nokta [x, y, mod]; mod 'path' = yola bak,
    sayi = o yonde sabit dur (mecanum yana/geri kayma)."""
    S, N = 2.45, 19.55                           # guney ve kuzey ana koridor ortasi
    A1, A2 = 8.5, 13.5                           # raf arasi koridorlar
    W, E, C = CORRIDORS                          # bati, dogu, orta capraz koridor
    wp = [
        [HOME[0], HOME[1], "path"],
        # 1) buyuk dis dongu (saat yonu tersi): guney -> dogu -> kuzey -> bati -> baslangic
        [W, S, "path"], [E, S, "path"], [E, N, "path"], [W, N, "path"], [W, S, "path"],
        [W + 3.0, S, "path"],
        # 2) ic donguler: orta capraz koridor uzerinden iki raf arasi koridor
        [C, S, "path"], [C, A1, "path"], [W, A1, "path"], [W, A2, "path"], [C, A2, "path"],
        [C, N, "path"], [E, N, "path"], [E, A2, "path"], [C, A2, "path"], [C, A1, "path"],
        [E, A1, "path"], [E, S, "path"],
        # 3) dogu bolgesinde mecanum manevrasi: yuz kuzeye sabit; geri, saga kayma, sola kayma, geri
        [E, 6.0, math.pi / 2], [32.0, 6.0, math.pi / 2], [E, 6.0, math.pi / 2], [E, S, math.pi / 2],
        # 4) eve donus (guney koridor, ilk dongu kapanisi tekrar)
        [W + 3.0, S, "path"], [HOME[0] + 1.5, HOME[1], "path"],
    ]
    return wp


def write_route():
    # Nav2 gorev noktalari (x, y, yaw). Raf arasi koridorlar 2.8 m: 2.4 m govde orada donemez,
    # sadece boyuna surulur; donusler capraz ve ana koridorlarda. Koridordaki hedef koridor boyunca bakar.
    W, E, C = CORRIDORS
    goals = [
        [31.5, 6.0, 0.0], [C, 13.5, math.pi], [W, 19.5, math.pi], [24.5, 8.5, 0.0],
        [HOME[0], HOME[1], 0.0],
    ]
    d = {
        "world": NAME,
        "home": list(HOME),
        "lidar_z": LIDAR_Z,
        "route": [[round(x, 3), round(y, 3), m if isinstance(m, str) else round(m, 5)]
                  for x, y, m in route()],
        "nav_goals": [[round(v, 5) for v in g] for g in goals],
        # Navigasyon yasak bolgeleri [xmin, ymin, xmax, ymax]: raf bloklari. LiDAR gozlerin altini
        # gordugu icin SLAM haritasi raflari ayak noktalari olarak cikarir; planlayici aradan gecmesin.
        # Pay: uc koruma levhasi x0 - 0.18'e, ayak koruyuculari y'de RACK_DEPTH + 0.13'e kadar.
        "keepout": [[round(v, 3) for v in (x0 - 0.25, yc - RACK_DEPTH - 0.2, x1 + 0.25, yc + RACK_DEPTH + 0.2)]
                    for yc in RACK_ROWS for x0, x1 in RACK_SPANS],
    }
    path = os.path.join(SITE, "config", f"{NAME}_route.yaml")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("# src/movera_site_indoor/tools/generate_warehouse.py ile uretildi. Dunya ile ayni olmali.\n"
                "# route: [x, y, mod]  mod = path (yola bak) | yaw (sabit yon, mecanum yan kayma)\n")
        yaml.safe_dump(d, f, sort_keys=False)


def write_fleet():
    stations = {n: {"x": round(x, 4), "y": round(y, 4), "yaw": round(yaw, 5), "type": t, "load": "stand"}
                for n, (x, y, yaw, t) in FLEET_STATIONS.items()}
    d = {
        "scenario": NAME,
        "map": NAME,
        "frame": "world",
        "home": list(HOME),
        "stations": stations,
        "initial_pallets": dict(FLEET_INITIAL),
        "stands": {n: [x, y, yaw] for n, (x, y, yaw) in FLEET_STANDS.items()},
        "wait_points": {},
        "robots": {"cart1": {"kind": "movera_cart", "home": "CH_CART", "load_types": ["stand"]}},
        "expect_rejected": [
            {"external_ref": "IND-RED-1", "pick": "SEVK_1", "drop": "SEVK_2", "code": "PICK_EMPTY"},
            {"external_ref": "IND-RED-2", "pick": "DEPO_A", "drop": "DEPO_B", "code": "DROP_OCCUPIED"},
        ],
        "orders": [
            {"external_ref": "IND-STD-1", "pick": "DEPO_A", "drop": "SEVK_1"},
            {"external_ref": "IND-STD-2", "pick": "DEPO_B", "drop": "SEVK_2"},
        ],
    }
    path = os.path.join(SITE, "config", f"{NAME}_fleet.yaml")
    with open(path, "w") as f:
        f.write("# src/movera_site_indoor/tools/generate_warehouse.py ile uretildi. Dunya ile ayni olmali.\n"
                "# Kapali depo filosu (site.launch.py mode:=fleet): MOVERA Cart (cart1) sehpa tasir.\n"
                "# Cerceve: DUNYA (frame: world). Navigasyon SLAM haritasiyla calisir; SLAM 'map' cercevesi\n"
                "# robotun harita cikarmaya basladigi pozdur (home). Launch istasyonlari bu cerceveye cevirip\n"
                "# filoya out_dir/fleet_layout.yaml olarak verir. stands: Gazebo'ya konan sehpalar, dunya.\n"
                "# Istasyon pozu = sehpa merkezi; yon = arabanin sehpanin altina girdigi yon.\n"
                "# robots, expect_rejected, orders: launch ve siparis istemcisi (orders:=true) icin.\n")
        yaml.safe_dump(d, f, sort_keys=False)


def main():
    gp.OBST.clear()
    gp._n[0] = 0
    gp.LIDAR_Z = LIDAR_Z
    os.makedirs(os.path.join(SITE, "worlds"), exist_ok=True)
    with open(os.path.join(SITE, "worlds", f"{NAME}.world"), "w") as f:
        f.write(world_sdf())
    maps = os.path.join(SITE, "maps")
    os.makedirs(maps, exist_ok=True)
    img, W, H, origin = rasterize(os.path.join(maps, f"{NAME}_truth"))
    write_panel_map(img, W, H, origin)
    write_route()
    write_fleet()
    print(f"tamam: {NAME}")


if __name__ == "__main__":
    main()
