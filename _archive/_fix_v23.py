"""v23: (A) defringe — replace contaminated edge colors with nearest interior color; (B) fill thigh gap."""
from PIL import Image
import numpy as np
from scipy import ndimage
import cv2

DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'

img = Image.open(DST).convert('RGBA')
arr = np.array(img).astype(np.float32)
alpha = arr[:, :, 3]
rgb = arr[:, :, :3]
h, w = alpha.shape
print(f'input: {w}x{h}')

# ── B. thigh gap fill (between legs, from shorts bottom to knee) ──
# region: y1080-1470, x420-660 — any non-opaque flanked by opaque on both sides
y0b, y1b, x0b, x1b = 1080, 1470, 420, 660
opaque = alpha > 200
reg = np.zeros((h, w), bool)
reg[y0b:y1b, x0b:x1b] = True
gap = (~opaque) & reg

# flanked horizontally by opaque within 40px
left_flank = np.zeros_like(opaque)
right_flank = np.zeros_like(opaque)
for off in range(1, 41):
    left_flank[:, off:] |= opaque[:, :-off]
    right_flank[:, :-off] |= opaque[:, off:]
gap = gap & left_flank & right_flank
# only vertical-ish structure (thigh slit), keep all for safety
print(f'thigh gap px to fill: {gap.sum()}')

# inpaint gap with TELEA (colors from surrounding legs)
rgb_bgr = rgb.astype(np.uint8)[:, :, ::-1].copy()
mask8 = gap.astype(np.uint8) * 255
if gap.any():
    inpainted = cv2.inpaint(rgb_bgr, mask8, 5, cv2.INPAINT_TELEA)
    rgb2 = inpainted[:, :, ::-1].astype(np.float32)
else:
    rgb2 = rgb.copy()
alpha2 = alpha.copy()
alpha2[gap] = 255

# ── A. defringe: propagate interior colors into contaminated edge band ──
solid = alpha2 >= 250
# interior core = solid eroded 2px
core = ndimage.binary_erosion(solid, iterations=2)
# pixels needing color replacement: everything with alpha>0 but not in core,
# plus opaque rim (alpha>=250 but not core)
band = ((alpha2 > 0) & ~core)

rgb3 = rgb2.copy()
# iterative propagation: assign each band pixel the mean color of its 8-neighbors that have color
have = core.copy()
assigned = np.zeros_like(have)
for it in range(60):
    if not (band & ~assigned).any():
        break
    grown = ndimage.binary_dilation(have, iterations=1) & band & ~assigned
    if not grown.any():
        break
    # for grown pixels, take mean of have-neighbors (via uniform filter on have*color)
    have_f = have.astype(np.float32)
    color_sum = ndimage.uniform_filter(rgb3 * have_f[..., None], size=3, mode='constant') * 9
    cnt = ndimage.uniform_filter(have_f, size=3, mode='constant') * 9
    mean = color_sum / np.maximum(cnt[..., None], 1)
    rgb3[grown] = mean[grown]
    have |= grown
    assigned |= grown
print(f'defringe iterations: {it+1}, unassigned={int((band & ~assigned).sum())}')

# narrow feather: alpha stays 255 in solid; the band keeps existing alpha but
# its colors are now interior colors (no white contamination)
out = np.dstack([rgb3.astype(np.uint8), alpha2.astype(np.uint8)])
out_img = Image.fromarray(out, 'RGBA')
out_img.save(DST, 'PNG', optimize=True)

op = (alpha2 > 200).mean() * 100
trp = (alpha2 == 0).mean() * 100
print(f'Saved {w}x{h}: opaque={op:.1f}%, transparent={trp:.1f}%')
import os
print(f'{os.path.getsize(DST)/1024:.0f}KB')
