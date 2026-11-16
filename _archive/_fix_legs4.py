"""v19: fill leg-gap slit — transparent px in lower body flanked by ANY opaque on both sides."""
from PIL import Image, ImageFilter
import numpy as np
from scipy import ndimage

DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'

img = Image.open(DST).convert('RGBA')
arr = np.array(img).astype(np.float32)
alpha = arr[:, :, 3]
rgb = arr[:, :, :3]
h, w = alpha.shape

opaque = alpha > 200
tr = alpha < 100
tr[:int(h * 0.30), :] = False

# flanking: any opaque within 15px on both left AND right
left_any = np.zeros_like(opaque)
right_any = np.zeros_like(opaque)
for off in range(1, 16):
    left_any[:, off:] |= opaque[:, :-off]
    right_any[:, :-off] |= opaque[:, off:]
fill = tr & left_any & right_any
print(f'candidate px (flanked both sides): {fill.sum()}')

# keep only components that are vertically elongated (slit-like) or wide-but-internal
fl_, fn_ = ndimage.label(fill)
keep = np.zeros_like(fill)
for i in range(1, fn_ + 1):
    comp = fl_ == i
    cy, cx = np.where(comp)
    hh = cy.max() - cy.min() + 1
    ww = cx.max() - cx.min() + 1
    # slit between legs: tall; or small internal pocket
    if hh >= 10:
        keep |= comp
print(f'kept slit components: {keep.sum()} px')

# inpaint kept area
rgb2 = rgb.copy()
valid = opaque & ~keep
cand = keep.copy()
it = 0
for it in range(300):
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
print(f'inpaint: {it+1} iters, left={cand.sum()}')

alpha2 = alpha.copy()
alpha2[keep] = 255

out = np.dstack([rgb2.astype(np.uint8), alpha2.astype(np.uint8)])
out_img = Image.fromarray(out, 'RGBA')
out_img.putalpha(out_img.getchannel('A').filter(ImageFilter.GaussianBlur(0.5)))
out_img.save(DST, 'PNG', optimize=True)
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB')
