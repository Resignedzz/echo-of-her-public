"""v22: (A) leg-gap white blocks -> transparent, (B) edge halo: inpaint RGB from interior colors."""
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

# ── A. leg-gap white blocks -> transparent ──
# region: thighs to knees (result coords y1100-1430, x370-750)
y0a, y1a, x0a, x1a = 1100, 1430, 370, 750
reg = np.zeros((h, w), bool)
reg[y0a:y1a, x0a:x1a] = True

opaque = alpha > 200
white_px = (rgb[:, :, 0] > 232) & (rgb[:, :, 1] > 232) & (rgb[:, :, 2] > 225)
white_op = white_px & opaque & reg

# flanked by non-white opaque on both sides within 10px
nonwhite_op = opaque & ~white_px & reg
left_flank = np.zeros_like(nonwhite_op)
right_flank = np.zeros_like(nonwhite_op)
for off in range(1, 11):
    left_flank[:, off:] |= nonwhite_op[:, :-off]
    right_flank[:, :-off] |= nonwhite_op[:, off:]
sandwiched = white_op & left_flank & right_flank
print(f'leg-gap white blocks: {sandwiched.sum()} px')

alpha2 = alpha.copy()
alpha2[sandwiched] = 0
rgb2 = rgb.copy()
rgb2[sandwiched] = 0

# ── B. edge halo: inpaint RGB of semi-transparent band + white-edged opaque px ──
# semi-transparent band
semi = (alpha2 > 0) & (alpha2 < 250)
# white-ish opaque pixels adjacent to transparent in the leg region (leftover halo)
white_edge = np.zeros_like(semi)
for dy, dx in [(-1,0),(1,0),(0,-1),(0,1)]:
    shifted = np.roll(np.roll((alpha2 < 50), dy, axis=0), dx, axis=1)
    white_edge |= shifted
white_edge = white_edge & white_px & (alpha2 > 200) & reg
mask = semi | white_edge
print(f'edge band to inpaint: {mask.sum()} px')

rgb_bgr = rgb2.astype(np.uint8)[:, :, ::-1].copy()
mask8 = mask.astype(np.uint8) * 255
if mask.any():
    inpainted = cv2.inpaint(rgb_bgr, mask8, 2, cv2.INPAINT_TELEA)
    rgb2 = inpainted[:, :, ::-1].astype(np.float32)

out = np.dstack([rgb2.astype(np.uint8), alpha2.astype(np.uint8)])
out_img = Image.fromarray(out, 'RGBA')
out_img.save(DST, 'PNG', optimize=True)

op = (alpha2 > 200).mean() * 100
trp = (alpha2 == 0).mean() * 100
print(f'Saved {w}x{h}: opaque={op:.1f}%, transparent={trp:.1f}%')
import os
print(f'{os.path.getsize(DST)/1024:.0f}KB')
