#!/usr/bin/env python3
"""Nav2 haritasini (yaml + pgm) web paneli haritasina cevirir: <panel>/public/<ad>.png + <ad>.json.

  python3 src/movera_site_akis/tools/panel_map.py                                   # hazir harita
  python3 src/movera_site_akis/tools/panel_map.py ~/movera_akis/akis_slam.yaml      # teleop SLAM haritan

Panel klasoru MOVERA_WEB_DIR (yoksa ~/Masaustu/Fleet_Manegment_Web, sonra depo kokundeki web/).
Harita 'map' cercevesinde olmali (akis'ta map = home pozu); filo ve robot pozlari da bu cercevede,
panel onlari haritanin ustune cizer. Filo, saha duzenindeki 'map: akis' ile hangi resmi yukleyecegini
panele soyler.
"""

import argparse
import json
import os

import yaml
from PIL import Image

SITE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.join(SITE, "..", "..")


def panel_dir():
    for d in (os.environ.get("MOVERA_WEB_DIR"),
              os.path.expanduser("~/Masaüstü/Fleet_Manegment_Web"),
              os.path.join(ROOT, "web")):
        if d and os.path.isdir(os.path.join(d, "public")):
            return os.path.join(d, "public")
    raise SystemExit("panel klasoru bulunamadi: MOVERA_WEB_DIR=<Fleet_Manegment_Web yolu> verin")


def convert(map_yaml, name, pub):
    with open(map_yaml) as f:
        meta = yaml.safe_load(f)
    ox, oy, oyaw = (float(v) for v in meta["origin"])
    if abs(oyaw) > 1e-6:
        raise SystemExit(f"harita orijini donuk (yaw={oyaw}); panel yalniz oteleme destekler")
    img = Image.open(os.path.join(os.path.dirname(os.path.abspath(map_yaml)), meta["image"])).convert("L")
    if meta.get("negate", 0):
        img = img.point(lambda v: 255 - v)
    # Dolu hucre koyu, bos ve bilinmeyen saydam (generate_port.write_panel_map ile ayni gorunum)
    rgba = Image.new("RGBA", img.size)
    rgba.putdata([(38, 48, 58, 255) if v < 50 else (255, 255, 255, 0) for v in img.getdata()])
    png = os.path.join(pub, f"{name}.png")
    rgba.save(png)
    W, H = img.size
    with open(os.path.join(pub, f"{name}.json"), "w") as f:
        json.dump({"origin": [round(ox, 4), round(oy, 4)], "resolution": float(meta["resolution"]),
                   "width": W, "height": H}, f)
    print(f"panel haritasi: {png} ({W} x {H}, orijin {ox:.2f}, {oy:.2f})")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("map_yaml", nargs="?", default=os.path.join(SITE, "maps", "akis_truth.yaml"))
    ap.add_argument("--name", default="akis", help="panel harita adi (filo duzenindeki 'map:')")
    a = ap.parse_args()
    convert(os.path.expanduser(a.map_yaml), a.name, panel_dir())


if __name__ == "__main__":
    main()
