"""v4: hair-zone-constrained closing to seal strand gaps + heal highlights."""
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

# 1. conservative flood-fill
labels, n = ndimage.label(dist < 4)
edge_labels = set(labels[0, :]) | set(labels[-1, :]) | set(labels[:, 0]) | set(labels[:, -1])
edge_labels.discard(0)
fg = ~np.isin(labels, list(edge_labels))
fl, fn = ndimage.label(fg)
if fn > 0:
    counts = ndimage.sum(fg, fl, range(1, fn + 1))
    fg = (fl == np.argmax(counts) + 1)
print(f'flood-fill TOL=4: fg={fg.mean()*100:.1f}%')

# 2. hair zone = dark pixels (hair is near-black), dilated
hair = lum < 90
hair_zone = ndimage.binary_dilation(hair, iterations=18)
print(f'hair zone covers {hair_zone.mean()*100:.1f}%')

# 3. closing confined to hair zone (seal strand gaps/highlight channels)
se = ndimage.iterate_structure(ndimage.generate_binary_structure(2, 1), 3)
closed = ndimage.binary_closing(fg, structure=se, iterations=2)
added_hair = (closed & ~fg & hair_zone).sum()
fg = fg | (closed & hair_zone)
print(f'closed in hair zone: +{added_hair} px, fg={fg.mean()*100:.1f}%')

# 4. fill enclosed holes (non-hair areas: sweater weave, etc.)
fg = ndimage.binary_fill_holes(fg)
print(f'after fill_holes: fg={fg.mean()*100:.1f}%')

# 5. heal near-white remnants inside fg (highlight leftovers)
#    large-kernel inpainting: fill from valid neighbors, iterate until clean
cand = fg & (dist < 18)
valid = fg & ~cand
rgb = arr.copy()
for it in range(60):
    if not cand.any():
        break
    grow = ndimage.binary_dilation(valid, iterations=2) & cand
    if not grow.any():
        break
    box_sum = ndimage.uniform_filter(rgb, size=7, mode='nearest') * 49
    valid_cnt = ndimage.uniform_filter(valid.astype(np.float32), size=7, mode='constant') * 49
    mean = box_sum / np.maximum(valid_cnt[..., None], 1)
    rgb[grow] = mean[grow]
    valid |= grow
    cand &= ~grow
print(f'heal iterations: {it+1}, remaining white-in-fg: {cand.sum()}')

# 6. alpha
d = ndimage.distance_transform_edt(~fg)
alpha = (255 - np.clip(d / 1.5 * 255, 0, 255)).astype(np.uint8)

rows = np.any(fg, axis=1); cols = np.any(fg, axis=0)
ymin, ymax = np.where(rows)[0][[0, -1]]
xmin, xmax = np.where(cols)[0][[0, -1]]
rgba = np.dstack([rgb.astype(np.uint8), alpha])[ymin:ymax + 1, xmin:xmax + 1]

a = rgba[:, :, 3]
op = (a > 200).mean() * 100
white_solid = ((rgba[:,:,0]>245)&(rgba[:,:,1]>245)&(rgba[:,:,2]>245)&(a>200)).sum()
print(f'Final {rgba.shape[1]}x{rgba.shape[0]}: opaque={op:.1f}%, white-solid px={white_solid}')

out = Image.fromarray(rgba, 'RGBA')
out.putalpha(out.getchannel('A').filter(ImageFilter.GaussianBlur(0.5)))
out.save(DST, 'PNG', optimize=True)
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB')
