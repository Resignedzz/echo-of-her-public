"""v14: decisive cleanup —
mask = flood ∪ AI-confident-near-flood; fill holes;
hair-zone white → inpaint hair color; face-zone white → keep (eyes);
other white in fg → small keep (highlights), large drop (bg pockets);
feather + unblend."""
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

# ── A. AI mask
small = img.resize((320, 320), Image.LANCZOS)
sess = ort.InferenceSession(MODEL, providers=['CPUExecutionProvider'])
a = np.array(small, dtype=np.float32) / 255.0
a = a[:, :, ::-1]
a = (a - np.array([0.485, 0.456, 0.406], dtype=np.float32)) / np.array([0.229, 0.224, 0.225], dtype=np.float32)
a = np.transpose(a, (2, 0, 1))[None, ...]
pred = sess.run(None, {'input.1': a})[0][0, 0]
prob = np.array(Image.fromarray((pred * 255).astype(np.uint8)).resize((w, h), Image.LANCZOS)).astype(np.float32) / 255

# ── B. flood mask (white bg)
labels, n = ndimage.label(dist < 4)
edge_labels = set(labels[0, :]) | set(labels[-1, :]) | set(labels[:, 0]) | set(labels[:, -1])
edge_labels.discard(0)
flood_fg = ~np.isin(labels, list(edge_labels))
fl, fn = ndimage.label(flood_fg)
counts = ndimage.sum(flood_fg, fl, range(1, fn + 1))
flood_fg = (fl == np.argmax(counts) + 1)

# ── C. mask = flood ∪ (AI confident AND near flood)  → avoids AI's white inclusions
near = ndimage.distance_transform_edt(~flood_fg) <= 3
ai_extra = (prob > 0.7) & near
fg = flood_fg | ai_extra
fg = ndimage.binary_fill_holes(fg)
print(f'mask: flood={flood_fg.mean()*100:.1f}% +ai={ai_extra.sum()} → fg={fg.mean()*100:.1f}%')

# ── D. zones
dark = lum < 85
hair_zone = ndimage.binary_dilation(dark, iterations=16)
skin = (dist > 8) & (dist < 45)
sl, sn = ndimage.label(skin)
face = (sl == np.argmax(ndimage.sum(skin, sl, range(1, sn + 1))) + 1)
face_zone = ndimage.binary_dilation(face, iterations=5)

white_fg = fg & (dist < 25)
w_hair = white_fg & hair_zone & ~face_zone
w_face = white_fg & face_zone
w_other = white_fg & ~hair_zone & ~face_zone
print(f'white-in-fg: hair={w_hair.sum()}, face={w_face.sum()}, other={w_other.sum()}')

# ── E. hair-zone whites → inpaint with neighbor colors (iterative)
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
print(f'hair inpainting: {it+1} iters, left={cand.sum()}')

# ── F. other whites: drop large comps from fg (bg pockets), keep small (highlights)
ol, on = ndimage.label(w_other)
drop = np.zeros_like(w_other)
for i in range(1, on + 1):
    comp = ol == i
    if comp.sum() > 1500:
        drop |= comp
fg = fg & ~drop
print(f'dropped large white pockets (other zone): {drop.sum()} px')

# ── G. alpha: hard inside, feather 1.5px outside, AI prob softness at edges
alpha = np.full((h, w), 0, dtype=np.float32)
alpha[fg] = np.maximum(prob[fg] * 255, 210)
d = ndimage.distance_transform_edt(~fg)
feather = np.clip(255 - d / 1.5 * 255, 0, 255)   # bg ramp 0→255 over 1.5px from edge
alpha = np.maximum(alpha, feather)

# ── H. edge unblend
a_ = alpha / 255.0
C_fg = (rgb - (1 - a_[..., None]) * 255.0) / np.maximum(a_[..., None], 0.05)
C_fg = np.clip(C_fg, 0, 255)
edge_px = (alpha > 0) & (alpha < 250)
rgb = np.where(edge_px[..., None], C_fg, rgb)

# ── I. crop + save
rows = np.any(fg, axis=1); cols = np.any(fg, axis=0)
ymin, ymax = np.where(rows)[0][[0, -1]]
xmin, xmax = np.where(cols)[0][[0, -1]]
rgba = np.dstack([rgb.astype(np.uint8), alpha.astype(np.uint8)])[ymin:ymax+1, xmin:xmax+1]
al = rgba[:, :, 3]
op = (al > 200).mean() * 100
tr = (al == 0).mean() * 100
# white opaque check (final)
w_all = (rgba[:, :, :3] > 230).all(axis=2) & (al > 200)
print(f'Final {rgba.shape[1]}x{rgba.shape[0]}: opaque={op:.1f}%, transparent={tr:.1f}%, white-opaque={w_all.sum()}')

out = Image.fromarray(rgba, 'RGBA')
out.putalpha(out.getchannel('A').filter(ImageFilter.GaussianBlur(0.5)))
out.save(DST, 'PNG', optimize=True)
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB')
