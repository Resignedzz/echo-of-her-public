"""v9: paint white strand-gaps with hair color, then standard removal."""
from PIL import Image, ImageFilter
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

# face zone (protect eye highlights): skin = ivory band
skin = (dist > 8) & (dist < 45)
sl, sn = ndimage.label(skin)
face = (sl == np.argmax(ndimage.sum(skin, sl, range(1, sn + 1))) + 1)
face_bbox = ndimage.binary_dilation(face, iterations=3)
print(f'face zone: {face_bbox.sum()} px')

# hair core + zone
hair_core = lum < 80
hair_zone = ndimage.binary_dilation(hair_core, iterations=14)
hair_mean = arr[hair_core].mean(axis=0)
print(f'hair mean color: {hair_mean.round(0)}')

# white components inside hair zone (strand gaps)
white_mask = dist < 10
cands = white_mask & hair_zone
cl, cn = ndimage.label(cands)
print(f'white components in hair zone: {cn}')

painted = 0
for i in range(1, cn + 1):
    comp = cl == i
    if comp.sum() > 4000:
        continue  # too big → real background
    # centroid not inside face bbox → not eye highlight
    ys, xs = np.where(comp)
    cy, cx = ys.mean(), xs.mean()
    if face_bbox[int(cy), int(cx)]:
        continue
    # ring must be mostly dark hair
    ring = ndimage.binary_dilation(comp, iterations=3) & ~comp
    if ring.sum() == 0:
        continue
    dark_frac = (hair_core & ring).sum() / ring.sum()
    if dark_frac < 0.45:
        continue
    arr[comp] = hair_mean
    painted += 1

print(f'painted strand-gap components: {painted}')

# re-flood-fill
dist2 = np.sqrt(((arr - white) ** 2).sum(axis=2))
labels, n = ndimage.label(dist2 < 4)
edge_labels = set(labels[0, :]) | set(labels[-1, :]) | set(labels[:, 0]) | set(labels[:, -1])
edge_labels.discard(0)
fg = ~np.isin(labels, list(edge_labels))
fl, fn = ndimage.label(fg)
counts = ndimage.sum(fg, fl, range(1, fn + 1))
fg = (fl == np.argmax(counts) + 1)
fg = ndimage.binary_fill_holes(fg)
print(f'fg after re-flood: {fg.mean()*100:.1f}%')

# soft alpha
d = ndimage.distance_transform_edt(~fg)
alpha = np.clip(d / 1.5 * 255, 0, 255).astype(np.uint8)

rows = np.any(fg, axis=1); cols = np.any(fg, axis=0)
ymin, ymax = np.where(rows)[0][[0, -1]]
xmin, xmax = np.where(cols)[0][[0, -1]]
rgba = np.dstack([arr.astype(np.uint8), alpha])[ymin:ymax + 1, xmin:xmax + 1]

al = rgba[:, :, 3]
op = (al > 200).mean() * 100
lum2 = rgba[:, :, :3].mean(axis=2)
hz2 = ndimage.binary_dilation(lum2 < 80, iterations=14)
w2 = hz2 & (rgba[:, :, :3] > 225).all(axis=2) & (al > 128)
print(f'Final {rgba.shape[1]}x{rgba.shape[0]}: opaque={op:.1f}%, white-in-hair={w2.sum()}')

out = Image.fromarray(rgba, 'RGBA')
out.putalpha(out.getchannel('A').filter(ImageFilter.GaussianBlur(0.5)))
out.save(DST, 'PNG', optimize=True)
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB')
