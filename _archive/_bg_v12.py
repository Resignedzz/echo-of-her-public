"""v12: dye white pixels within 1.5px of dark hair (strand gaps), then flood-fill + edge unblend."""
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

# hair core = dark; white strand gaps = white pixels close to dark
dark = lum < 85
d_to_dark = ndimage.distance_transform_edt(~dark)
white_mask = dist < 12

# dye white pixels within 1.5px of dark hair
gap = white_mask & (d_to_dark <= 1.5)
hair_mean = arr[dark].mean(axis=0)
print(f'strand-gap pixels to dye: {gap.sum()} ({gap.mean()*100:.2f}%), hair color={hair_mean.round(0)}')

work = arr.copy()
work[gap] = hair_mean

# flood-fill on dyed image
dist2 = np.sqrt(((work - white) ** 2).sum(axis=2))
labels, n = ndimage.label(dist2 < 4)
edge_labels = set(labels[0, :]) | set(labels[-1, :]) | set(labels[:, 0]) | set(labels[:, -1])
edge_labels.discard(0)
fg = ~np.isin(labels, list(edge_labels))
fl, fn = ndimage.label(fg)
counts = ndimage.sum(fg, fl, range(1, fn + 1))
fg = (fl == np.argmax(counts) + 1)
fg = ndimage.binary_fill_holes(fg)
print(f'fg: {fg.mean()*100:.1f}%')

# alpha feather
d = ndimage.distance_transform_edt(~fg)
alpha = np.clip(d / 1.5 * 255, 0, 255).astype(np.float32)

# edge unblend
a = alpha / 255.0
C_fg = (work - (1 - a[..., None]) * 255.0) / np.maximum(a[..., None], 0.05)
C_fg = np.clip(C_fg, 0, 255)
edge_px = (alpha > 0) & (alpha < 254)
work = np.where(edge_px[..., None], C_fg, work)

rows = np.any(fg, axis=1); cols = np.any(fg, axis=0)
ymin, ymax = np.where(rows)[0][[0, -1]]
xmin, xmax = np.where(cols)[0][[0, -1]]
rgba = np.dstack([work.astype(np.uint8), alpha.astype(np.uint8)])[ymin:ymax+1, xmin:xmax+1]
al = rgba[:, :, 3]
op = (al > 200).mean() * 100
print(f'Final {rgba.shape[1]}x{rgba.shape[0]}: opaque={op:.1f}%')

out = Image.fromarray(rgba, 'RGBA')
out.save(DST, 'PNG', optimize=True)
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB')
