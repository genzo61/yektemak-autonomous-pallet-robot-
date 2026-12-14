#!/usr/bin/env python3
"""MOVERA Cart gorsel mesh'lerini uretir (STL, ikili).

  python3 tools/generate_cart_meshes.py

Olculer src/movera_description/config/cart/movera_cart.yaml dosyasindan okunur.
Her renk ayri bir STL'dir (URDF malzemesi rengi verir). Parcalar dis bukey kati
cisimlerin birlesimidir; ucgen yonu her cismin kendi agirlik merkezine gore disa
cevrilir, boylece arka yuz ayiklamasinda delik gorunmez.

Koordinatlar: x ileri, y sol, z yukari, orijin robot merkezinin zemindeki izdusumu
(base_footprint). Tekerlek mesh'leri teker merkezine gore cizilir (eksen y).

Uretilen dosyalar (src/movera_description/meshes/cart/):
  chassis.stl      sari govde (LiDAR koselerinde pahli)
  deck.stl         sari ust tabla
  trim.stl         siyah: tamponlar, yan V-izgaralar, on panel, e-stop tabanlari
  logo.stl         beyaz: on paneldeki M harfi
  led.stl          yesil: alt cevre LED seridi
  hmi.stl          koyu gri: yan dokunmatik ekran kutusu
  screen.stl       mavi: ekran yuzeyi
  estop.stl        kirmizi: acil durdurma butonlari
  lidar.stl        koyu gri: LiDAR govdesi (lidar_link orijinli)
  lidar_window.stl siyah: LiDAR optik penceresi
  wheel_hub.stl    gri: mecanum gobek plakalari
  rollers_l.stl    siyah: +45 derece silindirler (on-sol / arka-sag teker)
  rollers_r.stl    siyah: -45 derece silindirler (on-sag / arka-sol teker)
"""

import math
import os
import struct

import numpy as np
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src")
CFG = os.path.join(SRC, "movera_description", "config", "cart", "movera_cart.yaml")
OUT = os.path.join(SRC, "movera_description", "meshes", "cart")


# --------------------------------------------------------------------------- kati cisimler
class Solid:
    """Dis bukey bir cisim: ucgen listesi (n, 3, 3)."""

    def __init__(self, tris):
        self.tris = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)

    def oriented(self):
        c = self.tris.reshape(-1, 3).mean(axis=0)
        t = self.tris.copy()
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        inward = np.einsum("ij,ij->i", n, t.mean(axis=1) - c) < 0
        t[inward] = t[inward][:, ::-1]
        return t

    def transformed(self, R=None, p=(0, 0, 0)):
        t = self.tris if R is None else self.tris @ np.asarray(R).T
        return Solid(t + np.asarray(p))


def rot_z(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def rot_x(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def rot_y(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def loft(lower, upper):
    """Ayni nokta sayili iki kapali halkayi (alt, ust) yan yuzlerle ve kapaklarla birlestirir."""
    lower, upper = np.asarray(lower, float), np.asarray(upper, float)
    n = len(lower)
    tris = []
    for i in range(n):
        j = (i + 1) % n
        tris += [(lower[i], lower[j], upper[j]), (lower[i], upper[j], upper[i])]
    for ring in (lower, upper):
        for i in range(1, n - 1):
            tris.append((ring[0], ring[i], ring[i + 1]))
    return Solid(tris)


def prism(poly, z0, z1, top_inset=0.0, bottom_inset=0.0):
    """Dis bukey 2B cokgenden kati; ust/alt kenar pahi icin icerden kucultulmus halka."""
    lo = [(x, y, z0) for x, y in inset(poly, bottom_inset)]
    hi = [(x, y, z1) for x, y in inset(poly, top_inset)]
    return loft(lo, hi)


def inset(poly, d):
    """Dis bukey (saat yonu tersi) cokgeni d kadar iceri ofsetler."""
    if d == 0.0:
        return list(poly)
    p = np.asarray(poly, float)
    n = len(p)
    lines = []
    for i in range(n):
        a, b = p[i], p[(i + 1) % n]
        e = (b - a) / np.linalg.norm(b - a)
        nrm = np.array([-e[1], e[0]])             # sol normal = ic (CCW)
        lines.append((a + nrm * d, e))
    out = []
    for i in range(n):
        (p1, d1), (p2, d2) = lines[i - 1], lines[i]
        A = np.array([d1, -d2]).T
        t = np.linalg.solve(A, p2 - p1)
        out.append(tuple(p1 + d1 * t[0]))
    return out


def box(center, size, R=None):
    sx, sy, sz = (s / 2 for s in size)
    rect = [(-sx, -sy), (sx, -sy), (sx, sy), (-sx, sy)]
    return prism(rect, -sz, sz).transformed(R, center)


def cylinder(r, h, n=32, z0=None):
    """z ekseni boyunca, merkez orijinde."""
    z0 = -h / 2 if z0 is None else z0
    ring = [(r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n)) for k in range(n)]
    return prism(ring, z0, z0 + h)


def revolve(profile, n=20):
    """profile = [(z, r)...] z ekseni etrafinda dondurulur (fici / silindir)."""
    tris = []
    rings = [[(r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n), z) for k in range(n)]
             for z, r in profile]
    for a, b in zip(rings[:-1], rings[1:]):
        for i in range(n):
            j = (i + 1) % n
            tris += [(a[i], a[j], b[j]), (a[i], b[j], b[i])]
    for ring in (rings[0], rings[-1]):
        for i in range(1, n - 1):
            tris.append((ring[0], ring[i], ring[i + 1]))
    return Solid(tris)


def rounded_rect(hx, hy, r, chamfer_corners=(), chamfer=0.0, seg=6):
    """CCW dis cizgi. Koseler: 0=on-sag(+x,-y) 1=on-sol(+x,+y) 2=arka-sol 3=arka-sag.
    chamfer_corners icindeki koseler 45 derece pahli, digerleri r yaricapla yuvarlak."""
    corners = [(hx, -hy, -math.pi / 2), (hx, hy, 0.0), (-hx, hy, math.pi / 2), (-hx, -hy, math.pi)]
    pts = []
    for k, (cx, cy, a0) in enumerate(corners):
        sx, sy = math.copysign(1, cx), math.copysign(1, cy)
        if k in chamfer_corners:
            # kose oncesi kenar (CCW sirasi) ve sonrasi
            if k in (0, 2):
                pts += [(cx, cy - sy * chamfer), (cx - sx * chamfer, cy)]
            else:
                pts += [(cx, cy - sy * chamfer), (cx - sx * chamfer, cy)]
            continue
        ox, oy = cx - sx * r, cy - sy * r
        for i in range(seg + 1):
            a = a0 + (math.pi / 2) * i / seg
            pts.append((ox + r * math.cos(a), oy + r * math.sin(a)))
    return dedupe(ccw(pts))


def ccw(pts):
    area = sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
               for i in range(len(pts)))
    return pts if area > 0 else pts[::-1]


def dedupe(pts):
    out = []
    for p in pts:
        if not out or math.dist(p, out[-1]) > 1e-6:
            out.append(p)
    if math.dist(out[0], out[-1]) < 1e-6:
        out.pop()
    return out


# --------------------------------------------------------------------------- STL
def write_stl(name, solids):
    tris = np.concatenate([s.oriented() for s in solids])
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    keep = ln[:, 0] > 1e-12
    tris, n = tris[keep], n[keep] / ln[keep]
    path = os.path.join(OUT, name)
    with open(path, "wb") as f:
        f.write(b"MOVERA cart mesh - tools/generate_cart_meshes.py".ljust(80, b" "))
        f.write(struct.pack("<I", len(tris)))
        rec = np.zeros(len(tris), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
        rec["n"], rec["v"] = n, tris
        f.write(rec.tobytes())
    return len(tris)


# --------------------------------------------------------------------------- parcalar
def chevron(x, z, h, w, t, side, depth=0.012):
    """Yan yuzde '>' bicimli V izgara (iki egik cubuk). side = +1 sol, -1 sag yuz."""
    out = []
    ang = math.atan2(h / 2, w)
    L = math.hypot(w, h / 2)
    for sgn in (+1, -1):
        cx, cz = x + w / 2, z + sgn * h / 4
        R = rot_x(0) @ rot_y(sgn * ang)
        out.append(box((cx, 0, cz), (L, depth, t), R))
    return out


def build(c):
    b, w = c["body"], c["wheel"]
    hx, hy = b["length"] / 2, b["width"] / 2
    z0, z1, zd, zt = b["bottom"], b["deck_bottom"], b["deck_bottom"], b["deck_top"]
    ch = b["lidar_chamfer"]
    lidar_corners = (1, 3)              # on-sol ve arka-sag

    parts = {}
    outline = rounded_rect(hx, hy, b["corner_radius"], lidar_corners, ch)
    # govde: alt kenarda 2 cm pah (tekerlere dogru incelir)
    parts["chassis.stl"] = [prism(outline, z0, z1, bottom_inset=0.02)]

    # ust tabla: tam dikdortgen (LiDAR yuvalarinin ustunu kapatir), ust kenar pahi
    deck = rounded_rect(hx + 0.01, hy + 0.01, b["corner_radius"])
    parts["deck.stl"] = [prism(deck, zd, zt, top_inset=0.015)]

    trim = []
    # on/arka kauçuk tampon (govde yuksekliginin alt kismi), LiDAR yuvasina kadar
    bz0, bz1 = z0 + 0.005, z0 + 0.075   # tarama duzleminin altinda
    for sx in (+1, -1):
        y_lo, y_hi = -hy + 0.10, hy - 0.10
        if sx > 0:
            y_hi = hy - ch - 0.02
        else:
            y_lo = -hy + ch + 0.02
        trim.append(box((sx * (hx + 0.02), (y_lo + y_hi) / 2, (bz0 + bz1) / 2), (0.04, y_hi - y_lo, bz1 - bz0)))
    # yan V-izgaralar: her uzun yuzde iki grup x 4 V
    gz = (z0 + z1) / 2 + 0.01
    for side in (+1, -1):
        for gx in (-0.62, 0.38):
            for k in range(4):
                x = gx + k * 0.075
                for s in chevron(x, gz, 0.11, 0.05, 0.022, side):
                    trim.append(s.transformed(None, (0, side * (hy + 0.004), 0)))
    # on panel (logo alani) ve arkada ayni panel
    pw, ph = 0.62, 0.15
    pz = (z0 + z1) / 2 + 0.035
    for sx in (+1, -1):
        trim.append(box((sx * (hx + 0.006), 0.0, pz), (0.012, pw, ph)))
    # e-stop tabanlari (LiDAR olmayan iki kosede tablanin yan yuzunde)
    estop_pos = [(hx - 0.16, -hy - 0.02), (-hx + 0.16, hy + 0.02)]
    for ex, ey in estop_pos:
        trim.append(box((ex, ey, (z0 + z1) / 2 + 0.05), (0.09, 0.04, 0.09)))
    # tabla ile govde arasinda koyu derz (tabla ayri bir plaka gibi okunsun)
    trim.append(prism(inset(outline, -0.003), z1 - 0.018, z1))
    parts["trim.stl"] = trim

    # M logosu: dort egik cubuk, on panelde
    logo = []
    lh, lw, lt = 0.09, 0.11, 0.016
    for sx in (+1, -1):
        base = (sx * (hx + 0.013), 0.0, pz)
        R0 = rot_z(0 if sx > 0 else math.pi)
        strokes = [(-lw / 2, 0.0), (lw / 2, 0.0)]
        for yy, a in strokes:
            logo.append(box((0, yy, 0), (0.004, lt, lh)).transformed(R0, base))
        da = math.atan2(lw / 2, lh * 0.8)
        L = math.hypot(lw / 2, lh * 0.8)
        for sgn in (+1, -1):
            s = box((0, 0, 0), (0.004, lt, L), rot_x(-sgn * da))
            logo.append(s.transformed(R0, np.asarray(base) + R0 @ np.array([0, sgn * lw / 4, lh / 2 - lh * 0.4])))
    parts["logo.stl"] = logo

    # LED serit: govde altinda, pahin icinde (zemine yesil isik)
    led_outline = inset(outline, 0.035)
    parts["led.stl"] = [prism(led_outline, z0 - 0.03, z0 + 0.004).transformed(None, (0, 0, 0))]
    # led'i halka gibi gostermek icin ince bir prizma yeterli: govde altindan tasan kisim gorunur

    # HMI: sag yan yuzde, arkaya yakin, hafif yukari egik
    hz = (z0 + z1) / 2 + 0.02
    hmi_x = -hx + 0.62
    # govdeye gomulu (1.5 cm tasar): yan yuzeye teget bakan LiDAR isinlarini kesmesin
    parts["hmi.stl"] = [box((hmi_x, -hy - 0.0, hz + 0.03), (0.30, 0.03, 0.18))]
    parts["screen.stl"] = [box((hmi_x, -hy - 0.016, hz + 0.035), (0.25, 0.004, 0.14))]

    # e-stop mantar butonlar
    parts["estop.stl"] = [cylinder(0.032, 0.03, 24).transformed(rot_x(math.pi / 2),
                                                                 (ex, ey + math.copysign(0.035, ey),
                                                                  (z0 + z1) / 2 + 0.05))
                          for ex, ey in estop_pos]

    # LiDAR (lidar_link orijinli): alt govde kutusu + ust kapak, ortada optik pencere
    lid = c["lidar"]
    parts["lidar.stl"] = [box((-0.035, 0, -0.045), (0.11, 0.11, 0.04)),
                          box((-0.035, 0, 0.045), (0.11, 0.11, 0.03)),
                          box((-0.075, 0, 0.0), (0.03, 0.09, 0.08))]
    parts["lidar_window.stl"] = [cylinder(0.046, 0.06, 32)]
    _ = lid

    # mecanum teker (teker merkezli, eksen y)
    R, W = w["radius"], w["width"]
    rmax = 0.032
    hub = [cylinder(R - rmax - 0.004, 0.012, 36).transformed(rot_x(math.pi / 2), (0, sy * (W / 2 - 0.006), 0))
           for sy in (+1, -1)]
    hub.append(cylinder(0.05, W + 0.03, 24).transformed(rot_x(math.pi / 2)))
    parts["wheel_hub.stl"] = hub
    for name, hand in (("rollers_l.stl", +1), ("rollers_r.stl", -1)):
        parts[name] = rollers(R, W, w["rollers"], math.radians(w["roller_angle_deg"]) * hand, rmax)
    return parts


def rollers(R, W, n, ang, rmax):
    rc = R - rmax                                       # silindir ekseninin teker merkezine uzakligi
    Lr = min(W / abs(math.sin(ang)) * 0.95, 2 * math.pi * R / n / abs(math.cos(ang)) * 1.15)
    prof = []
    for k in range(9):
        s = -Lr / 2 + Lr * k / 8
        # zarf teker cemberine otursun: ust nokta R'de kalsin
        drop = R - math.sqrt(max(R * R - (s * math.cos(ang)) ** 2, 0.0))
        prof.append((s, max(rmax - drop, 0.012)))
    barrel = revolve(prof, 16)
    out = []
    for k in range(n):
        phi = 2 * math.pi * k / n
        # teker duzlemi x-z, eksen y. Silindir ekseni: teget yonde ang kadar y'ye egik
        t = np.array([-math.sin(phi), 0.0, math.cos(phi)])
        yv = np.array([0.0, 1.0, 0.0])
        a = math.cos(ang) * t + math.sin(ang) * yv
        # z eksenini a'ya ceviren rotasyon
        zax = np.array([0.0, 0.0, 1.0])
        v = np.cross(zax, a)
        s, cth = np.linalg.norm(v), float(zax @ a)
        if s < 1e-9:
            Rm = np.eye(3) if cth > 0 else rot_x(math.pi)
        else:
            vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
            Rm = np.eye(3) + vx + vx @ vx * ((1 - cth) / s ** 2)
        p = rc * np.array([math.cos(phi), 0.0, math.sin(phi)])
        out.append(barrel.transformed(Rm, p))
    return out


def main():
    with open(CFG) as f:
        cfg = yaml.safe_load(f)
    os.makedirs(OUT, exist_ok=True)
    total = 0
    for name, solids in build(cfg).items():
        n = write_stl(name, solids)
        total += n
        print(f"{name:18s} {n:6d} ucgen")
    print(f"toplam {total} ucgen -> {os.path.relpath(OUT)}")


if __name__ == "__main__":
    main()
