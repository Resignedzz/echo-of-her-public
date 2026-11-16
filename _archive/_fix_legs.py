"""v16b: fix leg-gap slit — find true crop offset via alpha-edge correlation, then fill slits."""
from PIL import Image, ImageFilter
import numpy as np
from scipy import ndimage

SRC = r'C:\Users\ASUS\.openclaw-autoclaw\workspace\.openclaw-attachments\20260813-121357-ed93f06a-e46-clipboard-1786594426738.png'
DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'

img = Image.open(DST).convert('RGBA')
arr = np.array(img).astype(np.float32)
alpha = arr[:, :, 3]
rgb = arr[:, :, :3]
h, w = alpha.shape

orig = np.array(Image.open(SRC).convert('RGB')).astype(np.float32)
white = np.array([255., 255., 255.])
dist = np.sqrt(((orig - white) ** 2).sum(axis=2))
oh, ow = dist.shape

# true crop offset: find y0,x0 maximizing alpha-edge agreement with flood fg edge
labels, n = ndimage.label(dist < 4)
edge_labels = set(labels[0, :]) | set(labels[-1, :]) | set(labels[:, 0]) | set(labels[:, -1])
edge_labels.discard(0)
flood_fg = ~np.isin(labels, list(edge_labels))
fl, fn = ndimage.label(flood_fg)
counts = ndimage.sum(flood_fg, fl, range(1, fn + 1))
flood_fg = (fl == np.argmax(counts) + 1)

alpha_edge = alpha > 10
best = None
for y0 in range(60, 110):
    for x0 in range(60, 120):
        patch = flood_fg[y0:y0 + h, x0:x0 + w]
        if patch.shape != alpha_edge.shape:
            continue
        agree = (patch & alpha_edge).sum()
        if best is None or agree > best[0]:
            best = (agree, y0, x0)
agree, y0, x0 = best
print(f'true offset: y0={y0}, x0={x0}, agreement={agree}')

# crop dist to aligned region
dist_c = dist[y0:y0 + h, x0:x0 + w]
fg = alpha > 200
bg = ~fg

# skin-toned fg: warm bright colors
skin_fg = fg & (dist_c > 8) & (dist_c < 45)

# horizontal flank check
left_skin = np.zeros_like(skin_fg)
right_skin = np.zeros_like(skin_fg)
for off in range(1, 25):
    left_skin[:, off:] |= skin_fg[:, :-off]
    right_skin[:, :-off] |= skin_fg[:, off:]

slit = bg & left_skin & right_skin
slit[:int(h * 0.30), :] = False
print(f'leg-gap slit candidates: {slit.sum()} px')

sl, sn = ndimage.label(slit)
fill = np.zeros_like(slit)
for i in range(1, sn + 1):
    comp = sl == i
    cy, cx = np.where(comp)
    hh = cy.max() - cy.min()
    ww = cx.max() - cx.min()
    # slit is taller than wide, or has skin above/below (between legs)
    ring = ndimage.binary_dilation(comp, iterations=4) & ~comp
    skin_ring = (skin_fg & ring).sum() / max(ring.sum(), 1)
    if (ww <= 60 and hh >= 12) or (skin_ring >= 0.30 and hh >= 8):
        fill |= comp
print(f'filled slit components: {fill.sum()} px')

# inpaint from valid neighbors
rgb2 = rgb.copy()
valid = fg & ~fill
cand = fill.copy()
it = 0
for it in range(80):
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
print(f'inpaint iters: {it+1}, left={cand.sum()}')

alpha2 = alpha.copy()
alpha2[fill] = 255

out = np.dstack([rgb2.astype(np.uint8), alpha2.astype(np.uint8)])
out_img = Image.fromarray(out, 'RGBA')
out_img.putalpha(out_img.getchannel('A').filter(ImageFilter.GaussianBlur(0.5)))
out_img.save(DST, 'PNG', optimize=True)
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB')
