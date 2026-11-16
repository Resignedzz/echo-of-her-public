"""v17: direct transparent-slit filling on alpha image (lower body)."""
from PIL import Image, ImageFilter
import numpy as np
from scipy import ndimage

DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'

img = Image.open(DST).convert('RGBA')
arr = np.array(img).astype(np.float32)
alpha = arr[:, :, 3]
rgb = arr[:, :, :3]
h, w = alpha.shape

# transparent/semi-transparent pixels in lower body (below 45% height = legs area)
lower = alpha < 128
lower[:int(h * 0.45), :] = False
print(f'transparent px in lower body: {lower.sum()}')

# connected components of transparent area — only those fully enclosed by opaque (holes)
ll, ln = ndimage.label(lower)
# component touches image border → outside background
border_labels = set(ll[0, :]) | set(ll[-1, :]) | set(ll[:, 0]) | set(ll[:, -1])
border_labels.discard(0)
holes = ~np.isin(ll, list(border_labels)) & lower
print(f'enclosed holes in lower body: {holes.sum()} px')

# fill every enclosed hole with neighbor color (inpaint)
rgb2 = rgb.copy()
valid = alpha > 200
cand = holes.copy()
it = 0
for it in range(200):
    if not cand.any():
        break
    grow = ndimage.binary_dilation(valid, iterations=1) & cand
    if not grow.any():
        break
    box_sum = ndimage.uniform_filter(rgb2, size=5, mode='nearest') * 25
    valid_cnt = ndimage.uniform_filter(valid.astype(np.float32), size=5, mode='constant') * 25
    mean = box_sum / np.maximum(valid_cnt[..., None], 1)
    rgb2[grow] = mean[grow]
    valid |= grow
    cand &= ~grow
print(f'hole inpainting: {it+1} iters, left={cand.sum()}')

alpha2 = alpha.copy()
alpha2[holes] = 255

out = np.dstack([rgb2.astype(np.uint8), alpha2.astype(np.uint8)])
out_img = Image.fromarray(out, 'RGBA')
out_img.putalpha(out_img.getchannel('A').filter(ImageFilter.GaussianBlur(0.5)))
out_img.save(DST, 'PNG', optimize=True)
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB')
