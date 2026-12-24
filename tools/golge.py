#!/usr/bin/env python3
"""Bina gölgesi maskesi: golge.py <city_X.png> <occ.png> <çıktı golge_X.png>
Zemin pikseli güneşte sıcak ve parlak, gölgede mavi ve koyudur; asfaltta ikisinin arası üç gündüz fazında da 0.92. 8 px'e bir nokta: 255 güneş, 0 gölge."""
import sys
import numpy as np
from PIL import Image, ImageFilter
im = np.asarray(Image.open(sys.argv[1]).convert('RGB'), np.float32); g = np.asarray(Image.open(sys.argv[2]))[..., 3] < 10
s = np.clip(im[..., 0] / (im[..., 2] + 1) + im.mean(-1) / 1000, 0.3, 1.8)
s[im[..., 1] > (im[..., 0] + im[..., 2]) / 2 * 1.06] = np.nan; s[~g] = np.nan   # çim ve kapalı yerler sayılmaz
H, W = s.shape; c = s.reshape(H // 8, 8, W // 8, 8).swapaxes(1, 2).reshape(H // 8, W // 8, 64)
n = np.isfinite(c).sum(-1); v = np.where(n >= 6, np.nanmedian(np.where(n[..., None] > 0, c, 0), -1), np.nan)
alcak = 'sunrise' in sys.argv[3] or 'sunset' in sys.argv[3]   # alçak güneş sokağa inmez; pus da sıcak olduğundan renkle ayrılmaz
k = np.where((v >= 0.92) & (not alcak), 255., 0.)
while np.isnan(v).any():   # boş hücre: komşu ortalaması
    ok = np.pad(np.isfinite(v), 1).astype(float); q = np.pad(np.where(np.isfinite(v), k, 0), 1); S = lambda a: sum(np.roll(a, d, (0, 1)) for d in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (-1, -1), (1, -1), (-1, 1)))[1:-1, 1:-1]
    f = np.isnan(v) & (S(ok) > 0); k[f] = (S(q) / np.maximum(S(ok), 1))[f]; v[f] = 0
out = Image.fromarray(np.where(k > 127, 255, 0).astype(np.uint8)).filter(ImageFilter.MedianFilter(3)); out.save(sys.argv[3], optimize=True)
print(sys.argv[3], 'guneste %%%d' % (np.asarray(out).mean() / 2.55))
