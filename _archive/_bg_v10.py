"""v10: seal hair-strand gaps (small bg holes surrounded by dark hair) + edge decontamination."""
from PIL import Image
import numpy as np
from scipy import ndimage

SRC = r'C:\Users\ASUS\.openclaw-autoclaw\workspace\.openclaw-attachments\20260813-121357-ed93f06a-e46-clipboard-1786594426738.png'
DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'

img = Image.open(SRC).convert('RGB')
w, h = img.size
arr = np.array(img, dtype=np.float32)
white = np.array([255., 255., 255.])
dist = np.sqrt(((arr - white) ** 2).sum(axis=2))
lum = arr.mean(axis=2)
hair_mean = arr[lum < 80].mean(axis=0)

# 1. flood-fill
labels, n = ndimage.label(dist < 4)
edge_labels = set(labels[0, :]) | set(labels[-1, :]) | set(labels[:, 0]) | set(labels[:, -1])
edge_labels.discard(0)
fg = ~np.isin(labels, list(edge_labels))
fl, fn = ndimage.label(fg)
counts = ndimage.sum(fg, fl, range(1, fn + 1))
fg = (fl == np.argmax(counts) + 1)
print(f'flood: fg={fg.mean()*100:.1f}%')

# 2. bg holes inside fg bbox, small + surrounded by dark hair → seal
rows = np.any(fg, axis=1); cols = np.any(fg, axis=0)
ymin, ymax = np.where(rows)[0][[0, -1]]
xmin, xmax = np.where(cols)[0][[0, -1]]
inner_bg = ~fg[ymin:ymax+1, xmin:xmax+1]
bl, bn = ndimage.label(inner_bg)
# edge-touching region of bbox = real outside bg; others are holes
bbox_edge = np.zeros_like(inner_bg)
bbox_edge[0, :] = bbox_edge[-1, :] = bbox_edge[:, 0] = bbox_edge[:, -1] = True
edge_hole_labels = set(bl[bbox_edge]) - {0}
holes = ~np.isin(bl, list(edge_hole_labels)) & inner_bg

dark = lum[ymin:ymax+1, xmin:xmax+1] < 90
sealed = np.zeros_like(holes)
hl, hn = ndimage.label(holes)
for i in range(1, hn + 1):
    comp = hl == i
    if comp.sum() > 3000:
        continue
    ring = ndimage.binary_dilation(comp, iterations=3) & ~comp
    if ring.sum() == 0:
        continue
    if (dark & ring).sum() / ring.sum() >= 0.5:
        sealed |= comp
print(f'sealed hair-strand holes: {sealed.sum()} px')

# 3. paint sealed pixels with hair color
work = arr.copy()
work[ymin:ymax+1, xmin:xmax+1][sealed] = hair_mean
fg_full = fg.copy()
fg_full[ymin:ymax+1, xmin:xmax+1] |= sealed

# 4. soft alpha with feather
d = ndimage.distance_transform_edt(~fg_full)
alpha = np.clip(d / 1.5 * 255, 0, 255).astype(np.float32)

# 5. edge decontamination: unblend white from semi-transparent pixels
C = work
a = alpha / 255.0
C_fg = (C - (1 - a[..., None]) * 255.0) / np.maximum(a[..., None], 0.05)
C_fg = np.clip(C_fg, 0, 255)
work = np.where((alpha > 0)[..., None] & (alpha < 254)[..., None], C_fg, work)

# 6. crop + save
rgba = np.dstack([work.astype(np.uint8), alpha.astype(np.uint8)])[ymin:ymax+1, xmin:xmax+1]
al = rgba[:, :, 3]
op = (al > 200).mean() * 100
tr = (al == 0).mean() * 100
print(f'Final {rgba.shape[1]}x{rgba.shape[0]}: opaque={op:.1f}%, transparent={tr:.1f}%')

out = Image.fromarray(rgba, 'RGBA')
out.save(DST, 'PNG', optimize=True)
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB')
