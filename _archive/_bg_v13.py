"""v13: AI ∪ flood union mask + hair-zone white dyeing + edge unblend."""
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

# A. AI mask
small = img.resize((320, 320), Image.LANCZOS)
sess = ort.InferenceSession(MODEL, providers=['CPUExecutionProvider'])
a = np.array(small, dtype=np.float32) / 255.0
a = a[:, :, ::-1]
a = (a - np.array([0.485, 0.456, 0.406], dtype=np.float32)) / np.array([0.229, 0.224, 0.225], dtype=np.float32)
a = np.transpose(a, (2, 0, 1))[None, ...]
pred = sess.run(None, {'input.1': a})[0][0, 0]
prob = np.array(Image.fromarray((pred * 255).astype(np.uint8)).resize((w, h), Image.LANCZOS)).astype(np.float32) / 255
ai_fg = prob > 0.4
print(f'AI fg: {ai_fg.mean()*100:.1f}%')

# B. flood mask
labels, n = ndimage.label(dist < 4)
edge_labels = set(labels[0, :]) | set(labels[-1, :]) | set(labels[:, 0]) | set(labels[:, -1])
edge_labels.discard(0)
flood_fg = ~np.isin(labels, list(edge_labels))
fl, fn = ndimage.label(flood_fg)
counts = ndimage.sum(flood_fg, fl, range(1, fn + 1))
flood_fg = (fl == np.argmax(counts) + 1)
print(f'flood fg: {flood_fg.mean()*100:.1f}%')

# C. union + fill holes
fg = ai_fg | flood_fg
fg = ndimage.binary_fill_holes(fg)
print(f'union fg: {fg.mean()*100:.1f}%')

# D. hair-zone white dyeing: white pixels inside fg & hair zone → hair color
dark = lum < 85
hair_zone = ndimage.binary_dilation(dark, iterations=14)
white_in = (dist < 20) & fg & hair_zone
hair_mean = arr[dark].mean(axis=0)
print(f'white-in-hair to dye: {white_in.sum()}')

work = arr.copy()
work[white_in] = hair_mean

# E. alpha: combine hard fg with AI soft prob (better edges)
alpha = np.where(fg, np.maximum(prob * 255, 200), 0).astype(np.float32)
d = ndimage.distance_transform_edt(~fg)
alpha = np.maximum(alpha, np.clip(d / 1.5 * 255, 0, 255))

# F. edge unblend
a_ = alpha / 255.0
C_fg = (work - (1 - a_[..., None]) * 255.0) / np.maximum(a_[..., None], 0.05)
C_fg = np.clip(C_fg, 0, 255)
edge_px = (alpha > 0) & (alpha < 254)
work = np.where(edge_px[..., None], C_fg, work)

rows = np.any(fg, axis=1); cols = np.any(fg, axis=0)
ymin, ymax = np.where(rows)[0][[0, -1]]
xmin, xmax = np.where(cols)[0][[0, -1]]
rgba = np.dstack([work.astype(np.uint8), alpha.astype(np.uint8)])[ymin:ymax+1, xmin:xmax+1]
al = rgba[:, :, 3]
op = (al > 200).mean() * 100
lum2 = rgba[:, :, :3].mean(axis=2)
hz2 = ndimage.binary_dilation(lum2 < 85, iterations=14)
w2 = hz2 & (rgba[:, :, :3] > 225).all(axis=2) & (al > 128)
print(f'Final {rgba.shape[1]}x{rgba.shape[0]}: opaque={op:.1f}%, white-in-hair remaining={w2.sum()}')

out = Image.fromarray(rgba, 'RGBA')
out.putalpha(out.getchannel('A').filter(ImageFilter.GaussianBlur(0.5)))
out.save(DST, 'PNG', optimize=True)
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB')
