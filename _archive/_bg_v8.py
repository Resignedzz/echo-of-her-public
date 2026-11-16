"""v8: u2netp AI mask + hair-zone inpainting for strand gaps."""
from PIL import Image, ImageFilter
import numpy as np
from scipy import ndimage
import onnxruntime as ort
import os

SRC = r'C:\Users\ASUS\.openclaw-autoclaw\workspace\.openclaw-attachments\20260813-121357-ed93f06a-e46-clipboard-1786594426738.png'
DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'
MODEL = os.path.join(os.path.expanduser('~'), '.u2net', 'u2netp.onnx')

# 1. u2netp AI mask
img = Image.open(SRC).convert('RGB')
w, h = img.size
small = img.resize((320, 320), Image.LANCZOS)
sess = ort.InferenceSession(MODEL, providers=['CPUExecutionProvider'])
a = np.array(small, dtype=np.float32) / 255.0
a = a[:, :, ::-1]
a = (a - np.array([0.485, 0.456, 0.406], dtype=np.float32)) / np.array([0.229, 0.224, 0.225], dtype=np.float32)
a = np.transpose(a, (2, 0, 1))[None, ...]
pred = sess.run(None, {'input.1': a})[0][0, 0]
mask_img = Image.fromarray((pred * 255).astype(np.uint8)).resize((w, h), Image.LANCZOS)
mask = np.array(mask_img) > 80
mask = ndimage.binary_dilation(mask, iterations=1)
print(f'AI mask: fg={mask.mean()*100:.1f}%')

# 2. hair zone (dark pixels dilated); where AI said bg but we're deep in hair zone → reclaim
arr = np.array(img, dtype=np.float32)
lum = arr.mean(axis=2)
hair_core = lum < 80
hair_zone = ndimage.binary_dilation(hair_core, iterations=14)
reclaim = hair_zone & ~mask
# only reclaim if surrounded: distance to mask edge >= 3px inside hair zone
d_to_fg = ndimage.distance_transform_edt(~mask)
reclaim = reclaim & (d_to_fg > 3)
mask = mask | reclaim
print(f'+reclaim hair zone: {reclaim.sum()} px, fg={mask.mean()*100:.1f}%')

# 3. fill enclosed holes
mask = ndimage.binary_fill_holes(mask)
print(f'fill holes: fg={mask.mean()*100:.1f}%')

# 4. soft alpha from AI prob + hard mask
prob = np.array(mask_img).astype(np.float32) / 255
alpha = np.clip((prob - 0.3) / 0.7 * 255, 0, 255).astype(np.uint8)
alpha[~mask] = 0
alpha[mask] = np.maximum(alpha[mask], 220)

# 5. hair-zone white-gap healing: near-white opaque pixels inside hair zone → hair color
rgb = arr.copy()
white_hair = hair_zone & (rgb > 225).all(axis=2) & (alpha > 128)
valid = (alpha > 128) & ~white_hair
cand = white_hair
for it in range(30):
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
print(f'heal white hair gaps: iter={it+1}, remaining={cand.sum()}')

# 6. crop
rows = np.any(mask, axis=1); cols = np.any(mask, axis=0)
ymin, ymax = np.where(rows)[0][[0, -1]]
xmin, xmax = np.where(cols)[0][[0, -1]]
rgba = np.dstack([rgb.astype(np.uint8), alpha])[ymin:ymax + 1, xmin:xmax + 1]

al = rgba[:, :, 3]
op = (al > 200).mean() * 100
lum2 = rgba[:, :, :3].mean(axis=2)
hz2 = ndimage.binary_dilation(lum2 < 80, iterations=14)
w2 = hz2 & (rgba[:, :, :3] > 225).all(axis=2) & (al > 128)
print(f'Final {rgba.shape[1]}x{rgba.shape[0]}: opaque={op:.1f}%, white-in-hair={w2.sum()}')

out = Image.fromarray(rgba, 'RGBA')
out.putalpha(out.getchannel('A').filter(ImageFilter.GaussianBlur(0.5)))
out.save(DST, 'PNG', optimize=True)
import os
print(f'Saved: {os.path.getsize(DST)/1024:.0f}KB')
