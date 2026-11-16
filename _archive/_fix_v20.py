"""v20: cv2 TELEA inpainting for leg seam + stronger edge unblend for white halo."""
from PIL import Image, ImageFilter
import numpy as np
from scipy import ndimage
import cv2

DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'

img = Image.open(DST).convert('RGBA')
arr = np.array(img).astype(np.float32)
alpha = arr[:, :, 3]
rgb = arr[:, :, :3]
h, w = alpha.shape

opaque = alpha > 200
tr = alpha < 100

# ── 1. leg seam mask: transparent px in lower body flanked by opaque on both sides ──
lower_mask = np.zeros((h, w), bool)
lower_mask[int(h * 0.30):, :] = True

left_any = np.zeros_like(opaque)
right_any = np.zeros_like(opaque)
for off in range(1, 21):
    left_any[:, off:] |= opaque[:, :-off]
    right_any[:, :-off] |= opaque[:, off:]

seam = tr & left_any & right_any & lower_mask

# also: flanked on one side + has opaque above AND below (vertical slit)
up_any = np.zeros_like(opaque)
down_any = np.zeros_like(opaque)
for off in range(1, 21):
    up_any[off:, :] |= opaque[:-off, :]
    down_any[:-off, :] |= opaque[off:, :]
seam |= tr & lower_mask & ((left_any & up_any & down_any) | (right_any & up_any & down_any))
print(f'leg seam mask: {seam.sum()} px')

# ── 2. cv2 inpaint ──
rgb_bgr = rgb.astype(np.uint8)[:, :, ::-1].copy()
mask8 = (seam.astype(np.uint8)) * 255
inpainted = cv2.inpaint(rgb_bgr, mask8, 3, cv2.INPAINT_TELEA)
rgb2 = inpainted[:, :, ::-1].astype(np.float32)

alpha2 = alpha.copy()
alpha2[seam] = 255
print('leg seam inpainted')

# ── 3. white halo: unblend semi-transparent edge pixels from white (stronger) ──
a_ = alpha2 / 255.0
C_fg = (rgb2 - (1 - a_[..., None]) * 255.0) / np.maximum(a_[..., None], 0.08)
C_fg = np.clip(C_fg, 0, 255)
edge_px = (alpha2 > 0) & (alpha2 < 250)
rgb3 = np.where(edge_px[..., None], C_fg, rgb2)

# ── 4. inner edge cleanup: 1px erosion of alpha at boundary to kill halo ring ──
solid = alpha2 > 128
solid_er = ndimage.binary_erosion(solid, iterations=1)
# only reduce alpha where it was semi-transparent ring just outside eroded solid
ring = solid & ~solid_er
alpha3 = alpha2.copy()
alpha3[ring] = np.minimum(alpha3[ring], 160)  # dim the ring
# re-unblend after alpha change
a3 = alpha3 / 255.0
C_fg3 = (rgb3 - (1 - a3[..., None]) * 255.0) / np.maximum(a3[..., None], 0.08)
C_fg3 = np.clip(C_fg3, 0, 255)
rgb3 = np.where((alpha3 > 0)[..., None] & (alpha3 < 250)[..., None], C_fg3, rgb3)

out = np.dstack([rgb3.astype(np.uint8), alpha3.astype(np.uint8)])
out_img = Image.fromarray(out, 'RGBA')
out_img.putalpha(out_img.getchannel('A').filter(ImageFilter.GaussianBlur(0.4)))
out_img.save(DST, 'PNG', optimize=True)

al = np.array(out_img)[:, :, 3]
op = (al > 200).mean() * 100
tr_p = (al == 0).mean() * 100
print(f'Saved: {out_img.size[0]}x{out_img.size[1]}, opaque={op:.1f}%, transparent={tr_p:.1f}%')
import os
print(f'{os.path.getsize(DST)/1024:.0f}KB')
