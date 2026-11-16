"""v25: (A) fill enclosed transparent micro-holes (<300px, hair gaps); (B) color-erode outer rim 2px (kill white edge); (C) fill crotch triangle slits."""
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
op = ~tr

# ── A. enclosed micro-holes: not touching border, size <= 300 ──
ll, ln = ndimage.label(tr)
border = set(ll[0, :]) | set(ll[-1, :]) | set(ll[:, 0]) | set(ll[:, -1])
border.discard(0)
sizes = ndimage.sum(tr, ll, range(1, ln + 1))
holes = np.zeros_like(tr)
n_holes = 0
for i in range(1, ln + 1):
    if i in border:
        continue
    if sizes[i - 1] <= 300:
        holes |= (ll == i)
        n_holes += 1
print(f'A: enclosed holes filled: {n_holes}, {int(holes.sum())}px')

rgb_new = rgb.copy()
alpha_new = alpha.copy()
# inpaint holes with neighbor colors
have = op.copy()
cand = holes.copy()
for it in range(40):
    if not cand.any():
        break
    grow = ndimage.binary_dilation(have, iterations=1) & cand
    if not grow.any():
        break
    have_f = have.astype(np.float32)
    color_sum = ndimage.uniform_filter(rgb_new * have_f[..., None], size=3, mode='constant') * 9
    cnt = ndimage.uniform_filter(have_f, size=3, mode='constant') * 9
    mean = color_sum / np.maximum(cnt[..., None], 1)
    rgb_new[grow] = mean[grow]
    have |= grow
    cand &= ~grow
alpha_new[holes] = 255

# ── B. outer-rim color erosion: replace colors of opaque rim (dist<=2 from exterior transparent) with interior colors ──
tr2 = alpha_new == 0
op2 = ~tr2
d = ndimage.distance_transform_edt(tr2)
rim = op2 & (d <= 2.5)
# exclude enclosed-hole area already inpainted (fine to include)
inner = op2 & (d > 2.5)
have2 = inner.copy()
cand2 = rim.copy()
for it in range(4):
    if not cand2.any():
        break
    grow = ndimage.binary_dilation(have2, iterations=1) & cand2
    if not grow.any():
        break
    have_f = have2.astype(np.float32)
    color_sum = ndimage.uniform_filter(rgb_new * have_f[..., None], size=3, mode='constant') * 9
    cnt = ndimage.uniform_filter(have_f, size=3, mode='constant') * 9
    mean = color_sum / np.maximum(cnt[..., None], 1)
    rgb_new[grow] = mean[grow]
    have2 |= grow
    cand2 &= ~grow
print(f'B: rim color-eroded: {int(rim.sum())}px')

# ── C. crotch triangle: transparent slits in y1050-1260 flanked by opaque on both sides, horizontal span <= 45 ──
y0c, y1c = 1050, 1260
reg = np.zeros((h, w), bool)
reg[y0c:y1c, :] = True
gap = (alpha_new == 0) & reg
left_flank = np.zeros_like(gap)
right_flank = np.zeros_like(gap)
for off in range(1, 61):
    left_flank[:, off:] |= op2[:, :-off]
    right_flank[:, :-off] |= op2[:, off:]
gap = gap & left_flank & right_flank
# keep components with span <= 45
gl, gn = ndimage.label(gap)
keep = np.zeros_like(gap)
for i in range(1, gn + 1):
    comp = gl == i
    xs = np.where(comp.any(axis=0))[0]
    if xs.max() - xs.min() <= 45:
        keep |= comp
print(f'C: crotch slits filled: {int(keep.sum())}px')

have3 = op2.copy()
cand3 = keep.copy()
for it in range(60):
    if not cand3.any():
        break
    grow = ndimage.binary_dilation(have3, iterations=1) & cand3
    if not grow.any():
        break
    have_f = have3.astype(np.float32)
    color_sum = ndimage.uniform_filter(rgb_new * have_f[..., None], size=3, mode='constant') * 9
    cnt = ndimage.uniform_filter(have_f, size=3, mode='constant') * 9
    mean = color_sum / np.maximum(cnt[..., None], 1)
    rgb_new[grow] = mean[grow]
    have3 |= grow
    cand3 &= ~grow
alpha_new[keep] = 255

out = np.dstack([rgb_new.astype(np.uint8), alpha_new.astype(np.uint8)])
out_img = Image.fromarray(out, 'RGBA')
out_img.save(DST, 'PNG', optimize=True)
print(f'Saved {w}x{h}, opaque={(alpha_new>200).mean()*100:.1f}%')
import os
print(f'{os.path.getsize(DST)/1024:.0f}KB')
