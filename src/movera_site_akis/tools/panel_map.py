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
import struct
import zlib

import yaml

SITE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.join(SITE, "..", "..")


def panel_dir():
    for d in (os.environ.get("MOVERA_WEB_DIR"),
              os.path.expanduser("~/Masaüstü/Fleet_Manegment_Web"),
              os.path.join(ROOT, "web")):
        if d and os.path.isdir(os.path.join(d, "public")):
            return os.path.join(d, "public")
    raise SystemExit("panel klasoru bulunamadi: MOVERA_WEB_DIR=<Fleet_Manegment_Web yolu> verin")


def read_pgm(path):
    """Ikili PGM (P5, 8 bit) -> (genislik, yukseklik, piksel baytlari); yorum satirlarini atlar."""
    with open(path, "rb") as f:
        data = f.read()
    fields, pos = [], 0
    while len(fields) < 4:
        while data[pos:pos + 1].isspace():
            pos += 1
        if data[pos:pos + 1] == b"#":
            pos = data.index(b"\n", pos) + 1
            continue
        end = pos
        while not data[end:end + 1].isspace():
            end += 1
        fields.append(data[pos:end])
        pos = end
    if fields[0] != b"P5" or int(fields[3]) > 255:
        raise SystemExit(f"desteklenmeyen PGM (yalniz P5, 8 bit): {path}")
    w, h = int(fields[1]), int(fields[2])
    pixels = data[pos + 1:pos + 1 + w * h]
    if len(pixels) != w * h:
        raise SystemExit(f"PGM eksik: {path}")
    return w, h, pixels


def write_png(path, w, h, rows):
    """RGBA satirlarindan PNG (Pillow gerekmez)."""
    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + r for r in rows)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def convert(map_yaml, name, pub):
    with open(map_yaml) as f:
        meta = yaml.safe_load(f)
    ox, oy, oyaw = (float(v) for v in meta["origin"])
    if abs(oyaw) > 1e-6:
        raise SystemExit(f"harita orijini donuk (yaw={oyaw}); panel yalniz oteleme destekler")
    image = os.path.join(os.path.dirname(os.path.abspath(map_yaml)), meta["image"])
    if not image.endswith(".pgm"):
        raise SystemExit(f"yalniz PGM harita destekli: {image}")
    W, H, pixels = read_pgm(image)
    if meta.get("negate", 0):
        pixels = bytes(255 - v for v in pixels)
    # Dolu hucre koyu, bos ve bilinmeyen saydam (generate_port.write_panel_map ile ayni gorunum)
    dark, clear = bytes((38, 48, 58, 255)), bytes((255, 255, 255, 0))
    lut = [dark if v < 50 else clear for v in range(256)]
    rows = [b"".join(lut[v] for v in pixels[y * W:(y + 1) * W]) for y in range(H)]
    png = os.path.join(pub, f"{name}.png")
    write_png(png, W, H, rows)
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
