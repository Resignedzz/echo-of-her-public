"""v7: clean redo from source — seal hair gaps (light closing), heal highlights, erode halo, soft alpha."""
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

# 1. conservative flood-fill from edges
labels, n = ndimage.label(dist < 4)
edge_labels = set(labels[0, :]) | set(labels[-1, :]) | set(labels[:, 0]) | set(labels[:, -1])
edge_labels.discard(0)
fg = ~np.isin(labels, list(edge_labels))
fl, fn = ndimage.label(fg)
counts = ndimage.sum(fg, fl, range(1, fn + 1))
fg = (fl == np.argmax(counts) + 1)
print(f'flood TOL=4: fg={fg.mean()*100:.1f}%')

# 2. hair zone, light closing to seal strand gaps (radius 2, 1 iter)
hair_zone = ndimage.binary_dilation(lum < 90, iterations=18)
se = ndimage.iterate_structure(ndimage.generate_binary_structure(2, 1), 2)
closed = ndimage.binary_closing(fg, structure=se, iterations=1)
fg = fg | (closed & hair_zone)
print(f'hair-zone closing: fg={fg.mean()*100:.1f}%')

# 3. fill enclosed holes
fg = ndimage.binary_fill_holes(fg)
print(f'fill holes: fg={fg.mean()*100:.1f}%')

# 4. heal near-white inside fg (hair highlights) — inpaint from valid neighbors
cand = fg & (dist < 18)
valid = fg & ~cand
rgb = arr.copy()
for it in range(40):
    if not cand.any():
        break
    grow = ndimage.binary_dilation(valid, iterations=1) & cand
    if not grow.any():
        break
    box_sum = ndimage.uniform_filter(rgb, size=5, mode='nearest') * 25
    valid_cnt = ndimage.uniform_filter(valid.astype(np.float32), size=5, mode='constant') * 25
    mean = box_sum / np.maximum(valid_cnt[..., None], 1)
    rgb[grow] = mean[grow]
    valid |= grow
    cand &= ~grow
print(f'heal: iter={it+1}, remaining={cand.sum()}')

# 5. erode 1px to shed halo ring picked up by closing/dilation
fg_er = ndimage.binary_erosion(fg, iterations=1)

# 6. alpha: 255 inside eroded fg; ramp down over 2px; 0 outside fg
d = ndimage.distance_transform_edt(~fg_er)   # distance to eroded-fg
alpha = np.clip((d - 0) / 2.0 * 255, 0, 255)  # 0 at edge of eroded fg... wrong direction
# correct: inside fg_er → 255; outside → ramp 0 over 2px
d_out = ndimage.distance_transform_edt(fg_er)
alpha = np.where(fg_er, 255., np.clip(255 - d_out / 2.0 * 255, 0, 255)).astype(np.uint8)

# crop to fg bbox (use fg, slightly padded)
rows = np.any(fg, axis=1); cols = np.any(fg, axis=0)
ymin, ymax = np.where(rows)[0][[0, -1]]
xmin, xmax = np.where(cols)[0][[0, -1]]
rgba = np.dstack([rgb.astype(np.uint8), alpha])[ymin:ymax + 1, xmin:xmax + 1]

a = rgba[:, :, 3]
op = (a > 200).mean() * 100
# white opaque check in hair zone of final
lum2 = rgba[:, :, :3].mean(axis=2)
hz2 = ndimage.binary_dilation(lum2 < 90, iterations=18)
w2 = hz2 & (rgba[:, :, :3] > 225).all(axis=2) & (a > 128)
print(f'Final {rgba.shape[1]}x{rgba.shape[0]}: opaque={op:.1f}%, white-in-hair={w2.sum()}')

out = Image.fromarray(rgba, 'RGBA')
out.putalpha(out.getchannel('A').filter(ImageFilter.GaussianBlur(0.6)))
out.save(DST, 'PNG', optimize=True)
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB')
