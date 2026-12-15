#!/usr/bin/env python3
"""MOVERA Cart yuk sehpasi modelini uretir (Gazebo, SDF).

  python3 tools/generate_cart_stand.py

Araba sehpanin 4 ayagi arasina girer, ust tablasini kaldirir, sehpa ayaklari yerden kesilir.
Olculer arabadan (src/movera_description/config/cart/movera_cart.yaml) turetilir:

  ic acikilik   araba boyu + 2 x 0.10 m, araba eni + 2 x 0.20 m (LiDAR pahi + yanasma payi)
  alt bosluk    tabla ust yuzeyi (deck_top) + 0.02 m: inik araba altina surtunmeden girer,
                tabla stroke kadar kalkinca sehpa stroke - 0.02 m yukselir
  ayaklar       0.10 x 0.10 m kutu profil; LiDAR tarama duzlemini (0.24 m) keser, yanasirken
                hizalama icin gorulur

Ustte iki palet + koli yuku (sabit, sehpayla tek govde). Model adi 'stand' ile baslamali
(arabanin sehpa kilidi bu onekle arar): dunyaya <name>stand_1</name> ile ekleyin.

Uretilen: src/movera_gazebo/models/movera_cart_stand/{model.config, model.sdf}
"""

import os

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src")
CFG = os.path.join(SRC, "movera_description", "config", "cart", "movera_cart.yaml")
OUT = os.path.join(SRC, "movera_gazebo", "models", "movera_cart_stand")

TOP_T = 0.06
STAND_MASS = 120.0
PALLET = (1.2, 0.8, 0.144)
CARGO_H = 0.9
CARGO_MASS = 250.0          # palet basina


def box(name, pose, size, rgb, collide=True):
    p = " ".join(f"{v:.4f}" for v in pose) + " 0 0 0"
    s = " ".join(f"{v:.4f}" for v in size)
    c = (f'        <collision name="{name}_c"><pose>{p}</pose><geometry><box><size>{s}</size></box>'
         f'</geometry>\n          <surface><friction><ode><mu>0.8</mu><mu2>0.8</mu2></ode></friction></surface>'
         f'</collision>\n') if collide else ""
    r, g, b = rgb
    v = (f'        <visual name="{name}_v"><pose>{p}</pose><geometry><box><size>{s}</size></box></geometry>'
         f'<material><ambient>{r} {g} {b} 1</ambient><diffuse>{r} {g} {b} 1</diffuse></material></visual>\n')
    return c + v


def main():
    with open(CFG) as f:
        c = yaml.safe_load(f)
    b, st = c["body"], c["stand"]
    LEG, GAP_X, GAP_Y, CLEARANCE = st["leg_size"], st["gap_x"], st["gap_y"], st["clearance"]
    in_x, in_y = b["length"] + 2 * GAP_X, b["width"] + 2 * GAP_Y
    L, W = in_x + 2 * LEG, in_y + 2 * LEG
    z0 = b["deck_top"] + CLEARANCE                 # tabla alt yuzeyi
    steel, orange = (0.20, 0.33, 0.62), (0.93, 0.45, 0.08)
    wood, carton, wrap = (0.62, 0.46, 0.27), (0.72, 0.56, 0.36), (0.80, 0.84, 0.86)

    body = ""
    # ayaklar (yerden tablaya)
    for sx in (-1, 1):
        for sy in (-1, 1):
            body += box(f"leg_{'f' if sx > 0 else 'r'}{'l' if sy > 0 else 'r'}",
                        (sx * (L - LEG) / 2, sy * (W - LEG) / 2, z0 / 2), (LEG, LEG, z0), steel)
    # ust tabla: cevre cercevesi + ortada araba tablasinin bastigi plaka
    body += box("top", (0, 0, z0 + TOP_T / 2), (L, W, TOP_T), steel)
    for sy in (-1, 1):                            # turuncu kenar seridi (gorsel)
        body += box(f"edge_{sy}", (0, sy * (W / 2 + 0.003), z0 + TOP_T / 2), (L, 0.006, TOP_T * 0.6), orange,
                    collide=False)
    # yuk: iki palet + koli
    zt = z0 + TOP_T
    cargo = ""
    for k, x in enumerate((-0.62, 0.62)):
        cargo += box(f"pallet_{k}", (x, 0, zt + PALLET[2] / 2), (PALLET[1], PALLET[0], PALLET[2]), wood)
        cargo += box(f"load_{k}", (x, 0, zt + PALLET[2] + CARGO_H / 2),
                     (PALLET[1] - 0.04, PALLET[0] - 0.04, CARGO_H), carton if k == 0 else wrap)
    m = STAND_MASS + 2 * CARGO_MASS
    # kutle merkezi: sehpa (tabla civari) + yuk (palet ustu) agirlikli
    zc = (STAND_MASS * (z0 + TOP_T / 2) + 2 * CARGO_MASS * (zt + PALLET[2] + CARGO_H / 2)) / m
    h = zt + PALLET[2] + CARGO_H
    ixx, iyy, izz = m * (W ** 2 + h ** 2) / 12, m * (L ** 2 + h ** 2) / 12, m * (L ** 2 + W ** 2) / 12

    sdf = f"""<?xml version="1.0"?>
<!-- tools/generate_cart_stand.py ile uretildi. Elle duzenlemek yerine ureticiyi degistirin. -->
<sdf version="1.9">
  <model name="movera_cart_stand">
    <link name="link">
      <inertial>
        <pose>0 0 {zc:.4f} 0 0 0</pose>
        <mass>{m:.1f}</mass>
        <inertia><ixx>{ixx:.2f}</ixx><iyy>{iyy:.2f}</iyy><izz>{izz:.2f}</izz>
          <ixy>0</ixy><ixz>0</ixz><iyz>0</iyz></inertia>
      </inertial>
{body}{cargo}    </link>
  </model>
</sdf>
"""
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "model.sdf"), "w") as f:
        f.write(sdf)
    with open(os.path.join(OUT, "model.config"), "w") as f:
        f.write(f"""<?xml version="1.0"?>
<model>
  <name>movera_cart_stand</name>
  <version>1.0</version>
  <sdf version="1.9">model.sdf</sdf>
  <description>MOVERA Cart yuk sehpasi {L:.2f} x {W:.2f} m, ic acikilik {in_x:.2f} x {in_y:.2f} m,
    alt bosluk {z0:.2f} m, {m:.0f} kg (iki palet yukuyle). tools/generate_cart_stand.py</description>
</model>
""")
    print(f"sehpa: {L:.2f} x {W:.2f} m, ic {in_x:.2f} x {in_y:.2f} m, alt bosluk {z0:.2f} m, {m:.0f} kg -> {OUT}")


if __name__ == "__main__":
    main()
