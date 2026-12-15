"""Doluluk izgarasi (ROS map_server formati) okuma / yazma ve temizleme - ROS bagimsiz.

Grid: numpy dizisi, satir 0 = haritanin ALT kenari (ROS OccupancyGrid duzeni; PGM dosyasinda
satirlar ters). Degerler: 0 bos, 100 dolu, -1 bilinmiyor.
"""

import math
import os
from dataclasses import dataclass

import numpy as np
import yaml

FREE, OCC, UNKNOWN = 0, 100, -1


@dataclass
class Grid:
    data: np.ndarray          # (H, W) int8, satir 0 = alt
    resolution: float
    origin: tuple             # (x, y, yaw) haritanin sol-alt kosesi

    @property
    def shape(self):
        return self.data.shape

    def cell_centers(self, mask):
        """mask'teki hucrelerin harita cercevesindeki merkezleri (N, 2)."""
        j, i = np.nonzero(mask)
        ox, oy, oyaw = self.origin
        lx = (i + 0.5) * self.resolution
        ly = (j + 0.5) * self.resolution
        c, s = math.cos(oyaw), math.sin(oyaw)
        return np.column_stack([ox + c * lx - s * ly, oy + s * lx + c * ly])

    def world_to_cell(self, xy):
        ox, oy, oyaw = self.origin
        c, s = math.cos(oyaw), math.sin(oyaw)
        dx, dy = xy[:, 0] - ox, xy[:, 1] - oy
        lx, ly = c * dx + s * dy, -s * dx + c * dy
        return (np.floor(lx / self.resolution).astype(int), np.floor(ly / self.resolution).astype(int))


def load(yaml_path):
    with open(yaml_path) as f:
        meta = yaml.safe_load(f)
    img_path = meta["image"]
    if not os.path.isabs(img_path):
        img_path = os.path.join(os.path.dirname(yaml_path), img_path)
    img = read_pgm(img_path)
    negate = int(meta.get("negate", 0))
    p = (255.0 - img) / 255.0 if not negate else img / 255.0      # dolu olasiligi
    occ_t, free_t = float(meta.get("occupied_thresh", 0.65)), float(meta.get("free_thresh", 0.25))
    data = np.full(img.shape, UNKNOWN, dtype=np.int8)
    data[p > occ_t] = OCC
    data[p < free_t] = FREE
    origin = tuple(float(v) for v in meta["origin"])
    return Grid(np.flipud(data).copy(), float(meta["resolution"]), origin)


def save(grid, yaml_path, note=""):
    base = os.path.splitext(yaml_path)[0]
    img = np.full(grid.data.shape, 205, dtype=np.uint8)
    img[grid.data == FREE] = 254
    img[grid.data == OCC] = 0
    write_pgm(base + ".pgm", np.flipud(img))
    with open(yaml_path, "w") as f:
        f.write(f"image: {os.path.basename(base)}.pgm\nmode: trinary\nresolution: {grid.resolution}\n"
                f"origin: [{grid.origin[0]}, {grid.origin[1]}, {grid.origin[2]}]\n"
                "negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n")   # 205 (bilinmiyor) bos sayilmasin
        if note:
            f.write("\n" + "".join(f"# {line}\n" for line in note.splitlines()))


def read_pgm(path):
    with open(path, "rb") as f:
        raw = f.read()
    # P5 basligi: sihirli sayi, genislik, yukseklik, maxval (aralarda yorum olabilir)
    tokens, pos = [], 0
    while len(tokens) < 4:
        while raw[pos:pos + 1].isspace():
            pos += 1
        if raw[pos:pos + 1] == b"#":
            pos = raw.index(b"\n", pos) + 1
            continue
        end = pos
        while not raw[end:end + 1].isspace():
            end += 1
        tokens.append(raw[pos:end])
        pos = end
    if tokens[0] != b"P5":
        raise ValueError(f"{path}: P5 PGM degil")
    w, h, maxval = int(tokens[1]), int(tokens[2]), int(tokens[3])
    pos += 1
    a = np.frombuffer(raw[pos:pos + w * h], dtype=np.uint8).reshape(h, w)
    return a.astype(np.float64) * (255.0 / maxval)


def write_pgm(path, img):
    h, w = img.shape
    with open(path, "wb") as f:
        f.write(f"P5\n{w} {h}\n255\n".encode())
        f.write(np.ascontiguousarray(img, dtype=np.uint8).tobytes())


# --------------------------------------------------------------------------- temizleme
def clean(grid, min_obstacle_cells=3, max_hole_cells=40):
    """SLAM haritasini navigasyon icin temizler. Yeni Grid ve istatistik doner.

    * Tek basina kalmis kucuk dolu benekler (gurultu, gecen insan/forklift izi)
      -> bos. Sadece cevresi tamamen bos olanlar silinir; duvara ya da bilinmeyen
      alana degen hicbir sey silinmez.
    * Bos alanin icinde kalmis kucuk bilinmeyen delikler (LiDAR'in hic dusmedigi
      zemin hucreleri) -> bos. Kenari tamamen bos olmayan (duvar arkasi) ceplere dokunulmaz.
    """
    from scipy import ndimage

    d = grid.data.copy()
    stats = {"speckles_removed": 0, "holes_filled": 0}
    ring8 = np.ones((3, 3), bool)

    for value, max_size, key in ((OCC, min_obstacle_cells - 1, "speckles_removed"),
                                 (UNKNOWN, max_hole_cells, "holes_filled")):
        mask = d == value
        lab, n = ndimage.label(mask, structure=ring8 if value == OCC else None)
        if not n:
            continue
        sizes = np.bincount(lab.ravel())
        border = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]).tolist()))
        for k, sl in enumerate(ndimage.find_objects(lab), start=1):
            if sizes[k] > max_size or k in border:
                continue
            j0, j1 = max(sl[0].start - 1, 0), min(sl[0].stop + 1, d.shape[0])
            i0, i1 = max(sl[1].start - 1, 0), min(sl[1].stop + 1, d.shape[1])
            m = lab[j0:j1, i0:i1] == k
            edge = ndimage.binary_dilation(m, structure=ring8) & ~m
            if np.all(d[j0:j1, i0:i1][edge] == FREE):
                d[j0:j1, i0:i1][m] = FREE
                stats[key] += int(m.sum())
    return Grid(d, grid.resolution, grid.origin), stats


def points_in_polygon(pts, poly):
    """pts (N, 2) noktalarinin poly (K, 2) cokgeninin icinde olup olmadigi (isin atma)."""
    poly = np.asarray(poly, float)
    x, y = pts[:, 0], pts[:, 1]
    inside = np.zeros(len(pts), bool)
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        cross = (yi > y) != (yj > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            xc = (xj - xi) * (y - yi) / (yj - yi) + xi
        inside ^= cross & (x < xc)
        j = i
    return inside


def keepout(grid, polygons):
    """Yasak bolgeleri (harita cercevesinde cokgenler) dolu olarak isaretler.

    LiDAR raf gozlerinin altini gorur; harita raf sirasini ayak/yuk noktalari olarak verir
    ve planlayici aradan gecmeye calisir. Raf bloklari burada kapatilir. Sadece bos ve
    bilinmeyen hucreler degisir. Yeni Grid ve isaretlenen hucre sayisi doner.
    """
    d = grid.data.copy()
    pts = grid.cell_centers(np.ones(d.shape, bool))
    mask = np.zeros(d.size, bool)
    for poly in polygons:
        mask |= points_in_polygon(pts, poly)
    mask = mask.reshape(d.shape) & (d != OCC)
    d[mask] = OCC
    return Grid(d, grid.resolution, grid.origin), int(mask.sum())
