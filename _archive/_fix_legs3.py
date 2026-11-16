"""v18: fill any transparent slit in lower body surrounded by skin-tone opaque pixels on 2+ sides."""
from PIL import Image, ImageFilter
import numpy as np
from scipy import ndimage

DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'
SRC = r'C:\Users\ASUS\.openclaw-autoclaw\workspace\.openclaw-attachments\20260813-121357-ed93f06a-e46-clipboard-1786594426738.png'

img = Image.open(DST).convert('RGBA')
arr = np.array(img).astype(np.float32)
alpha = arr[:, :, 3]
rgb = arr[:, :, :3]
h, w = alpha.shape

# skin-ish colors in opaque region
skin = (rgb[:, :, 0] > 190) & (rgb[:, :, 1] > 150) & (rgb[:, :, 1] < 240) & (rgb[:, :, 2] > 120) & (alpha > 200)
print(f'skin opaque px: {skin.sum()}')

# transparent candidates: alpha < 100 anywhere below 30% height
tr = alpha < 100
tr[:int(h * 0.30), :] = False

# a transparent pixel is 'leg slit' if skin opaque within 10px on >=2 of 4 sides
skin_n = skin[:, :]
fill = np.zeros_like(tr)
pad = 10
# up/down/left/right presence maps (shifted OR)
up = np.zeros_like(skin_n); down = np.zeros_like(skin_n)
left = np.zeros_like(skin_n); right = np.zeros_like(skin_n)
for off in range(1, pad + 1):
    up[off:, :] |= skin_n[:-off, :]
    down[:-off, :] |= skin_n[off:, :]
    left[:, off:] |= skin_n[:, :-off]
    right[:, :-off] |= skin_n[:, off:]

sides = up.astype(int) + down + left + right
fill = tr & (sides >= 3)
print(f'leg-slit pixels to fill: {fill.sum()}')

# inpaint
rgb2 = rgb.copy()
valid = (alpha > 200) & ~fill
cand = fill.copy()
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
alpha2[fill] = 255

out = np.dstack([rgb2.astype(np.uint8), alpha2.astype(np.uint8)])
out_img = Image.fromarray(out, 'RGBA')
out_img.putalpha(out_img.getchannel('A').filter(ImageFilter.GaussianBlur(0.5)))
out_img.save(DST, 'PNG', optimize=True)
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB')
