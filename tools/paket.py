#!/usr/bin/env python3
"""raw/ içindeki büyük ızgaraları keser, küçültür ve sprites/ altına yazar: paket.py <raw> <sprites> [etiketler]
car_<tür>_<renk>_<ışık>.png: 16 yön yan yana. ped_<n>_<ışık>.png: 8 yön x 4 adım yan yana. yagmur_/kar_<0-2>.png: yağış tutamları."""
import sys, os, json, glob
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
Image.MAX_IMAGE_PIXELS = None
RAW, OUT = sys.argv[1], sys.argv[2]
TAGS = sys.argv[3].split(',') if len(sys.argv) > 3 else None
M = json.load(open(RAW + '/meta.json')); SS = M['ss']; PPU = 2 * 2 ** .5
os.makedirs(OUT, exist_ok=True)
HALF = {'sedan': 2.3, 'hatch': 2.0, 'suv': 2.3, 'taxi': 2.3, 'van': 2.6, 'minibus': 2.6, 'bus': 6.0, 'truck': 2.85, 'moto': 1.1}
NB = 88   # gece kutusu: huzme sığsın
BOX = {'van': 52, 'minibus': 52, 'truck': 52, 'bus': 64, 'moto': 40, 'ped': 40}   # gündüz kutusu (diğerleri 44); güneş ve gölge sürümü aynı boyda olmalı


def load(f):
    """Düz alfa -> çarpılmış alfa, SS kat küçült."""
    im = Image.open(f).convert('RGBA'); a = np.asarray(im, np.float32) / 255; a[..., :3] *= a[..., 3:]
    m = np.asarray(im.getchannel('A').filter(ImageFilter.MedianFilter(7)), np.float32) / 255; n = (a[..., :3].max(-1) < 0.01) & (a[..., 3] < 0.9)
    a[..., 3] = np.where(n, np.minimum(m, 0.9), a[..., 3])   # yalnız gölge olan pikselde gürültüyü sil
    h, w = a.shape[0] // SS, a.shape[1] // SS
    a = a.reshape(h, SS, w, SS, 4).mean((1, 3)); n = (a[..., :3].max(-1) < 0.02) & (a[..., 3] < 0.3)
    a[..., 3] = np.where(n, np.clip(a[..., 3] - 0.045, 0, 1) * 1.18, a[..., 3])   # gölge yakalayıcının gürültü tabanı
    return a


def fade(c, m=0):
    """Kutu kenarına taşan gölge yumuşakça söner."""
    if m: c = c[m:-m, m:-m]
    n = c.shape[0]; d = np.abs(np.arange(n) - (n - 1) / 2) / (n / 2); k = np.clip((1 - np.maximum.outer(d, d)) / 0.18, 0, 1)
    return c * k[..., None]


def beam(n, yaw, half, k):
    """Gece: öne sıcak far huzmesi, arkaya kısa kırmızı stop yansıması (zemin düzleminde)."""
    j, i = np.mgrid[0:n, 0:n] - (n - 1) / 2; X, Y = (i / 2 + j) / 2, (j - i / 2) / 2      # ekran -> şehir birimi
    c, s = np.cos(yaw), np.sin(yaw); f, l = X * c + Y * s, -X * s + Y * c
    out = np.zeros((n, n, 4), np.float32); d = f - half
    w = 0.75 + np.clip(d, 0, None) * 0.17; g = np.exp(-((np.abs(l) - (0.45 if k != 'moto' else 0)) / w) ** 2)
    a = np.where(d > -0.2, g * np.exp(-np.clip(d, 0, None) / 4.6) * np.clip((d + 0.2) / 0.8, 0, 1), 0) * 0.55 * np.clip((13 - d) / 5, 0, 1)
    r = -f - half; b = np.where(r > -0.2, np.exp(-(l / 0.9) ** 2 - np.clip(r, 0, None) / 1.3), 0) * 0.42
    for m, col in ((a, (1.0, 0.86, 0.64)), (b, (0.85, 0.10, 0.06))): out = np.dstack([m[..., None] * np.float32(col), m]) + out * (1 - m[..., None])
    return out


def bloom(c):
    """Parlak lambalara küçük hale."""
    br = np.clip(c[..., :3].max(-1, keepdims=True) - 0.62, 0, 1) * c
    w = np.exp(-(np.arange(-4, 5) / 1.3) ** 2 / 2); w /= w.sum()
    for ax in (0, 1): br = sum(np.roll(br, d - 4, ax) * w[d] for d in range(9))
    g = br * 2.2; return np.clip(g + c * (1 - np.clip(g[..., 3:], 0, 1)), 0, 1)


def write(cells, name, r=None):
    c = np.stack(cells); n = c.shape[1]; al = c[..., 3].max(0) > 0.012; ys, xs = np.where(al)
    r = r or int(max(np.abs(ys - (n - 1) / 2).max(), np.abs(xs - (n - 1) / 2).max()) + 1.5); r = min(r, n // 2); o = n // 2 - r
    c = c[:, o:o + 2 * r, o:o + 2 * r]; s = np.concatenate(list(c), 1); a = s[..., 3:]
    s = np.dstack([np.where(a > 0, s[..., :3] / np.maximum(a, 1e-4), 0), a])
    Image.fromarray((np.clip(s, 0, 1) * 255 + 0.5).astype(np.uint8), 'RGBA').save(f'{OUT}/{name}.png', optimize=True)


PUS = {'sunrise': (0.60, 0.50, 0.44), 'sunset': (0.58, 0.44, 0.38), 'afternoon': (0.64, 0.64, 0.62)}   # render.py MPH pus renkleri


def finish(c, tag):
    if 'night' not in tag:   # orta derinlik pusu
        hc = PUS.get(tag.rstrip('s') if tag != 'ov' else tag, (0.60, 0.65, 0.69)); c = c.copy(); c[..., :3] += (np.float32(hc) * c[..., 3:] - c[..., :3]) * 0.045
    return np.clip(c, 0, 1)


for f in sorted(glob.glob(RAW + '/car_*.png')) + sorted(glob.glob(RAW + '/ped_*.png')):
    what, tag = os.path.basename(f)[:-4].split('_')
    if TAGS and tag not in TAGS: continue
    a = finish(load(f), tag); B = M['cell'][what]
    cell = lambda r, c, b: fade(a[r * B:(r + 1) * B, c * B:(c + 1) * B], (B - b) // 2)
    if what == 'ped':
        for n in range(M['ped']): write([cell(n, c, BOX['ped']) for c in range(32)], f'ped_{n}_{tag}', BOX['ped'] // 2)
        continue
    r = 0
    for k, nc in M['kinds'].items():
        for ci in range(nc):
            b = BOX.get(k, 44); cs = [cell(r, c, b) for c in range(16)]; r += 1
            if tag == 'night':
                p = (NB - b) // 2; q = []
                for c, i in zip(cs, range(16)):
                    c = np.pad(c, ((p, p), (p, p), (0, 0))); g = beam(NB, i * np.pi / 8, HALF[k] * M['kcar'], k); q.append(bloom(c + g * (1 - c[..., 3:])))
                cs = q
            write(cs, f'car_{k}_{ci}_{tag}', None if tag == 'night' else b // 2)

# ---------- yağış tutamları: 0 uzak (ince, soluk, küçük) ... 2 yakın ----------
rng = np.random.default_rng(5)
for d in range(3):
    n, W, H = (46, 32, 17)[d], 340, 300
    im = Image.new('L', (W * 4, H * 4)); dr = ImageDraw.Draw(im)
    for _ in range(n):   # yağmur: eğik ince çizgi, kuyruğu söner
        L = rng.uniform(*((11, 20), (18, 32), (30, 52))[d]); x, y = rng.uniform(12, W - 4), rng.uniform(0, H - 54); al = rng.uniform(0.7, 1) * (85, 112, 135)[d]
        for q in range(12): t0, t1 = q / 12, (q + 1) / 12; dr.line([((x - t0 * L * .19) * 4, (y + t0 * L) * 4), ((x - t1 * L * .19) * 4, (y + t1 * L) * 4)], fill=int(al * (0.25 + 0.75 * t1)), width=(3, 3, 5)[d])
    a = np.asarray(im.resize((W, H), Image.BOX)); Image.fromarray(np.dstack([np.full_like(a, 214), np.full_like(a, 224), np.full_like(a, 236), a]), 'RGBA').save(f'{OUT}/yagmur_{d}.png', optimize=True)
    n = (60, 36, 15)[d]; im = Image.new('L', (W * 8, H * 8)); dr = ImageDraw.Draw(im)
    for _ in range(n):   # kar: farklı boy, yumuşak tane
        R = rng.uniform(*((.55, .85), (.9, 1.4), (1.6, 2.5))[d]); x, y = rng.uniform(6, W - 6), rng.uniform(6, H - 6); dr.ellipse([(x - R) * 8, (y - R) * 8, (x + R) * 8, (y + R) * 8], fill=int(rng.uniform(.75, 1) * (150, 195, 215)[d]))
    a = np.asarray(im.filter(ImageFilter.GaussianBlur((3, 4, 7)[d])).resize((W, H), Image.BOX)); Image.fromarray(np.dstack([np.full_like(a, 248)] * 2 + [np.full_like(a, 252), a]), 'RGBA').save(f'{OUT}/kar_{d}.png', optimize=True)
print('PAKET', len(os.listdir(OUT)), 'dosya', sum(os.path.getsize(f'{OUT}/{f}') for f in os.listdir(OUT)) // 1024, 'KB')
