"""v11: erode white channels first (close hair-strand gaps), then flood-fill, then edge unblend."""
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

# 1. white-ish mask, erode 2px → hair gaps (1-2px channels) close, real bg stays
white_mask = dist < 10
white_er = ndimage.binary_erosion(white_mask, iterations=2)
print(f'white mask: {white_mask.mean()*100:.1f}% → eroded: {white_er.mean()*100:.1f}%')

# 2. flood-fill eroded-white from edges = background
labels, n = ndimage.label(white_er)
edge_labels = set(labels[0, :]) | set(labels[-1, :]) | set(labels[:, 0]) | set(labels[:, -1])
edge_labels.discard(0)
bg = np.isin(labels, list(edge_labels))
fg = ~bg

# 3. largest fg component + fill holes
fl, fn = ndimage.label(fg)
counts = ndimage.sum(fg, fl, range(1, fn + 1))
fg = (fl == np.argmax(counts) + 1)
fg = ndimage.binary_fill_holes(fg)
print(f'fg: {fg.mean()*100:.1f}%')

# 4. restore hair-gap pixels that were eroded away but sit inside fg bbox near dark hair
rows = np.any(fg, axis=1); cols = np.any(fg, axis=0)
ymin, ymax = np.where(rows)[0][[0, -1]]
xmin, xmax = np.where(cols)[0][[0, -1]]
sub_fg = fg[ymin:ymax+1, xmin:xmax+1]
sub_orig_bg = ~fg[ymin:ymax+1, xmin:xmax+1] & white_mask[ymin:ymax+1, xmin:xmax+1]  # white pixels inside bbox
dark = arr[ymin:ymax+1, xmin:xmax+1].mean(axis=2) < 90
# a white pixel inside bbox with dark neighborhood ratio>0.5 → hair gap → reclaim
reclaim = np.zeros_like(sub_fg)
wl, wn = ndimage.label(sub_orig_bg)
for i in range(1, wn + 1):
    comp = wl == i
    if comp.sum() > 2500:
        continue
    ring = ndimage.binary_dilation(comp, iterations=4) & ~comp
    if ring.sum() == 0:
        continue
    if (dark & ring).sum() / ring.sum() >= 0.5:
        reclaim |= comp
print(f'reclaimed hair-gap white px: {reclaim.sum()}')
fg[ymin:ymax+1, xmin:xmax+1] |= reclaim

# 5. alpha feather
d = ndimage.distance_transform_edt(~fg)
alpha = np.clip(d / 1.5 * 255, 0, 255).astype(np.float32)

# 6. edge unblend: remove white contamination from semi-transparent pixels
a = alpha / 255.0
C = arr
C_fg = (C - (1 - a[..., None]) * 255.0) / np.maximum(a[..., None], 0.05)
C_fg = np.clip(C_fg, 0, 255)
edge_px = (alpha > 0) & (alpha < 254)
C = np.where(edge_px[..., None], C_fg, C)

rgba = np.dstack([C.astype(np.uint8), alpha.astype(np.uint8)])[ymin:ymax+1, xmin:xmax+1]
al = rgba[:, :, 3]
op = (al > 200).mean() * 100
print(f'Final {rgba.shape[1]}x{rgba.shape[0]}: opaque={op:.1f}%')

out = Image.fromarray(rgba, 'RGBA')
out.save(DST, 'PNG', optimize=True)
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB')
