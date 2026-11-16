"""v24: color-bleed fix — propagate edge colors into transparent pixels so GPU interpolation no longer mixes white into the rim."""
from PIL import Image
import numpy as np
from scipy import ndimage

DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'

img = Image.open(DST).convert('RGBA')
arr = np.array(img).astype(np.float32)
alpha = arr[:, :, 3]
rgb = arr[:, :, :3]
h, w = alpha.shape

tr = alpha == 0
have = alpha > 0
print(f'transparent px to recolor: {tr.sum()}')

rgb_new = rgb.copy()
for it in range(120):
    if not tr.any():
        break
    grow = ndimage.binary_dilation(have, iterations=1) & tr
    if not grow.any():
        break
    have_f = have.astype(np.float32)
    color_sum = ndimage.uniform_filter(rgb_new * have_f[..., None], size=3, mode='constant') * 9
    cnt = ndimage.uniform_filter(have_f, size=3, mode='constant') * 9
    mean = color_sum / np.maximum(cnt[..., None], 1)
    rgb_new[grow] = mean[grow]
    have |= grow
    tr &= ~grow
print(f'bleed-fill iterations: {it+1}, unfilled={tr.sum()}')

out = np.dstack([rgb_new.astype(np.uint8), alpha.astype(np.uint8)])
out_img = Image.fromarray(out, 'RGBA')
out_img.save(DST, 'PNG', optimize=True)

# verify: transparent pixels no longer white
a2 = np.array(out_img)[:, :, 3]
tr2 = a2 == 0
c2 = np.array(out_img)[:, :, :3][tr2]
lum = c2.mean(axis=1)
print(f'transparent px now: {tr2.sum()}, bright(>230): {(lum>230).sum()}, mean lum: {lum.mean():.0f}')
import os
print(f'Saved {w}x{h}, {os.path.getsize(DST)/1024:.0f}KB')
