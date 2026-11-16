"""v15: AI-probability-driven mask with 3-tier thresholding + hair-strand recovery."""
from PIL import Image, ImageFilter
import numpy as np
from scipy import ndimage
import onnxruntime as ort
import os

SRC = r'C:\Users\ASUS\.openclaw-autoclaw\workspace\.openclaw-attachments\20260813-121357-ed93f06a-e46-clipboard-1786594426738.png'
DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'
MODEL = os.path.join(os.path.expanduser('~'), '.u2net', 'u2netp.onnx')

img = Image.open(SRC).convert('RGB')
w, h = img.size
arr = np.array(img, dtype=np.float32)
white = np.array([255., 255., 255.])
dist = np.sqrt(((arr - white) ** 2).sum(axis=2))
lum = arr.mean(axis=2)

# A. AI prob
small = img.resize((320, 320), Image.LANCZOS)
sess = ort.InferenceSession(MODEL, providers=['CPUExecutionProvider'])
a = np.array(small, dtype=np.float32) / 255.0
a = a[:, :, ::-1]
a = (a - np.array([0.485, 0.456, 0.406], dtype=np.float32)) / np.array([0.229, 0.224, 0.225], dtype=np.float32)
a = np.transpose(a, (2, 0, 1))[None, ...]
pred = sess.run(None, {'input.1': a})[0][0, 0]
prob = np.array(Image.fromarray((pred * 255).astype(np.uint8)).resize((w, h), Image.LANCZOS)).astype(np.float32) / 255
print(f'prob stats: min={prob.min():.2f} max={prob.max():.2f} mean={prob.mean():.2f}')

# B. hair core/zone
dark = lum < 85
hair_zone = ndimage.binary_dilation(dark, iterations=16)

# C. 3-tier mask
sure_fg = prob > 0.6
sure_bg = prob < 0.3
mid = ~sure_fg & ~sure_bg
print(f'sure_fg={sure_fg.mean()*100:.1f}%, sure_bg={sure_bg.mean()*100:.1f}%, mid={mid.mean()*100:.1f}%')

# D. mid-band decisions:
#    - white-ish & inside hair zone → likely hair strand gap → fg
#    - white-ish & far from sure_fg → bg
#    - else → fg (grab slightly)
d_to_fg = ndimage.distance_transform_edt(~sure_fg)
mid_white = mid & (dist < 15)
mid_hair_gap = mid_white & hair_zone & (d_to_fg <= 8)
mid_bg = mid_white & ~hair_zone & (d_to_fg > 25)
mid_fg = mid & ~mid_hair_gap & ~mid_bg

fg = sure_fg | mid_hair_gap | mid_fg
print(f'mid decisions: hair_gap={mid_hair_gap.sum()}, bg={mid_bg.sum()}, fg={mid_fg.sum()}')

# E. fill holes + drop small detached bg islands inside fg
fg = ndimage.binary_fill_holes(fg)
bl, bn = ndimage.label(~fg)
fg_counts = ndimage.sum(~fg, bl, range(1, bn + 1))
big_islands = [i for i in range(1, bn + 1) if fg_counts[i - 1] > 20000]
keep_bg = np.isin(bl, big_islands)
fg = ~keep_bg
fl, fn = ndimage.label(fg)
counts = ndimage.sum(fg, fl, range(1, fn + 1))
fg = (fl == np.argmax(counts) + 1)
print(f'final fg: {fg.mean()*100:.1f}%')

# F. white strand gaps inside fg & hair zone → inpaint hair color
w_hair = fg & hair_zone & (dist < 20)
rgb = arr.copy()
valid = fg & ~w_hair
cand = w_hair.copy()
it = 0
for it in range(60):
    if not cand.any():
        break
    grow = ndimage.binary_dilation(valid, iterations=1) & cand
    if not grow.any():
        break
    box_sum = ndimage.uniform_filter(rgb, size=5, mode='nearest') * 25
    valid_cnt = ndimage.uniform_filter(valid.astype(np.float32), size=5, mode='constant') * 25
    mean = box_sum / np.maximum(valid_cnt[..., None], 1)
    rgb[grow] = mean[grow]
    valid |= grow
    cand &= ~grow
print(f'hair inpainting: {it+1} iters')

# G. alpha = prob * 255 inside fg, feather outside
alpha = np.zeros((h, w), dtype=np.float32)
alpha[fg] = np.clip(prob[fg] * 255 + 60, 180, 255)
d = ndimage.distance_transform_edt(~fg)
alpha = np.maximum(alpha, np.clip(255 - d / 1.5 * 255, 0, 255))

# H. edge unblend
a_ = alpha / 255.0
C_fg = (rgb - (1 - a_[..., None]) * 255.0) / np.maximum(a_[..., None], 0.05)
C_fg = np.clip(C_fg, 0, 255)
edge_px = (alpha > 0) & (alpha < 250)
rgb = np.where(edge_px[..., None], C_fg, rgb)

# I. crop + save
rows = np.any(fg, axis=1); cols = np.any(fg, axis=0)
ymin, ymax = np.where(rows)[0][[0, -1]]
xmin, xmax = np.where(cols)[0][[0, -1]]
rgba = np.dstack([rgb.astype(np.uint8), alpha.astype(np.uint8)])[ymin:ymax+1, xmin:xmax+1]
al = rgba[:, :, 3]
op = (al > 200).mean() * 100
tr = (al == 0).mean() * 100
w_all = (rgba[:, :, :3] > 230).all(axis=2) & (al > 200)
print(f'Final {rgba.shape[1]}x{rgba.shape[0]}: opaque={op:.1f}%, transparent={tr:.1f}%, white-opaque={w_all.sum()}')

out = Image.fromarray(rgba, 'RGBA')
out.putalpha(out.getchannel('A').filter(ImageFilter.GaussianBlur(0.5)))
out.save(DST, 'PNG', optimize=True)
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB')
