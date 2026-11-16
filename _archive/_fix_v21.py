"""v21: final polish — (A) fill leg gap slit, (B) rebuild edge colors from ORIGINAL rgb via unblend (kill white halo)."""
from PIL import Image
import numpy as np
from scipy import ndimage
import cv2

DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'
SRC = r'C:\Users\ASUS\.openclaw-autoclaw\workspace\.openclaw-attachments\20260813-121357-ed93f06a-e46-clipboard-1786594426738.png'

img = Image.open(DST).convert('RGBA')
arr = np.array(img).astype(np.float32)
alpha = arr[:, :, 3]
rgb = arr[:, :, :3]
h, w = alpha.shape

orig = np.array(Image.open(SRC).convert('RGB')).astype(np.float32)
# crop offset (true offset determined previously: y0=81, x0=86; verify by shape)
y0, x0 = 81, 86
orig_c = orig[y0:y0 + h, x0:x0 + w]
print(f'orig crop: {orig_c.shape}, result: {h}x{w}')

opaque = alpha > 128

# ── A. leg gap slit ──
lower = np.zeros((h, w), bool)
lower[int(h * 0.30):int(h * 0.78), :] = True
trans = ~opaque & lower

left_any = np.zeros_like(opaque)
right_any = np.zeros_like(opaque)
for off in range(1, 81):
    left_any[:, off:] |= opaque[:, :-off]
    right_any[:, :-off] |= opaque[:, off:]

seam_cand = trans & left_any & right_any
sl, sn = ndimage.label(seam_cand)
seam = np.zeros_like(seam_cand)
for i in range(1, sn + 1):
    comp = sl == i
    cy, cx = np.where(comp)
    hh = cy.max() - cy.min() + 1
    ww = cx.max() - cx.min() + 1
    if hh >= 12 and ww <= 100:
        seam |= comp
print(f'leg seam to fill: {seam.sum()} px')

# inpaint seam in rgb (TELEA)
rgb_bgr = rgb.astype(np.uint8)[:, :, ::-1].copy()
mask8 = (seam.astype(np.uint8)) * 255
inpainted = cv2.inpaint(rgb_bgr, mask8, 5, cv2.INPAINT_TELEA)
rgb2 = inpainted[:, :, ::-1].astype(np.float32)
alpha2 = alpha.copy()
alpha2[seam] = 255
opaque2 = alpha2 > 128
print('seam filled')

# ── B. rebuild all semi-transparent edge colors from ORIGINAL (white-unblend) ──
a_ = alpha2 / 255.0
rgb_new = rgb2.copy()
semi = (alpha2 > 0) & (alpha2 < 255)
# fg color = (observed - (1-a)*white) / a
C_fg = (orig_c - (1 - a_[..., None]) * 255.0) / np.maximum(a_[..., None], 0.1)
C_fg = np.clip(C_fg, 0, 255)
rgb_new[semi] = C_fg[semi]

# ── C. 1px alpha erosion + re-feather to shed halo ring ──
core = ndimage.binary_erosion(opaque2, iterations=1)
d = ndimage.distance_transform_edt(core)
alpha3 = np.clip(d / 1.5 * 255, 0, 255).astype(np.float32)
alpha3[core] = 255

# re-unblend with final alpha
a3 = alpha3 / 255.0
semi3 = (alpha3 > 0) & (alpha3 < 255)
C_fg3 = (orig_c - (1 - a3[..., None]) * 255.0) / np.maximum(a3[..., None], 0.1)
C_fg3 = np.clip(C_fg3, 0, 255)
rgb_new[semi3] = C_fg3[semi3]

out = np.dstack([rgb_new.astype(np.uint8), alpha3.astype(np.uint8)])
out_img = Image.fromarray(out, 'RGBA')
out_img.save(DST, 'PNG', optimize=True)

al = alpha3
op = (al > 200).mean() * 100
trp = (al == 0).mean() * 100
print(f'Saved {w}x{h}: opaque={op:.1f}%, transparent={trp:.1f}%')
import os
print(f'{os.path.getsize(DST)/1024:.0f}KB')
