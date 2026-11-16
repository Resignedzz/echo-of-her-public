"""v6: dye white pixels inside hair zone using only opaque valid neighbors."""
from PIL import Image, ImageFilter
import numpy as np
from scipy import ndimage

DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'

img = Image.open(DST).convert('RGBA')
arr = np.array(img).astype(float)
alpha = arr[:, :, 3]
rgb = arr[:, :, :3]
lum = rgb.mean(axis=2)

# hair zone: dark hair pixels dilated widely (hair flows around body)
hair_zone = ndimage.binary_dilation(lum < 90, iterations=18)

# white-ish inside hair zone, opaque → user sees as 留白
white_hair = hair_zone & (rgb > 225).all(axis=2) & (alpha > 128)
print(f'white pixels in hair zone: {white_hair.sum()}')

# valid = opaque & not-white & (within hair zone or anywhere) — use opaque neighbors only
valid = (alpha > 128) & ~white_hair
cand = white_hair.copy()

# iterative inpainting from valid boundary
for it in range(40):
    if not cand.any():
        break
    grow = ndimage.binary_dilation(valid, iterations=1) & cand
    if not grow.any():
        break
    # mean of valid opaque neighbors in 5x5 window
    box_sum = ndimage.uniform_filter(rgb, size=5, mode='nearest') * 25
    valid_cnt = ndimage.uniform_filter(valid.astype(np.float32), size=5, mode='constant') * 25
    mean = box_sum / np.maximum(valid_cnt[..., None], 1)
    rgb[grow] = mean[grow]
    valid |= grow
    cand &= ~grow
print(f'dye iterations: {it+1}, remaining: {cand.sum()}')

out = np.dstack([rgb.astype(np.uint8), alpha.astype(np.uint8)])
out_img = Image.fromarray(out, 'RGBA')
out_img.putalpha(out_img.getchannel('A').filter(ImageFilter.GaussianBlur(0.5)))
out_img.save(DST, 'PNG', optimize=True)

# verify
check = np.array(out_img)
lum2 = check[:, :, :3].mean(axis=2)
hz2 = ndimage.binary_dilation(lum2 < 90, iterations=18)
w2 = hz2 & (check[:, :, :3] > 225).all(axis=2) & (check[:, :, 3] > 128)
print(f'white left in hair zone after dye: {w2.sum()}')
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB, {check.shape[1]}x{check.shape[0]}')
