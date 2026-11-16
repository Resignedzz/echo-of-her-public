"""v26: 小左立绘桌宠化 — AI(u2netp)分割 + 颜色净化 + 边缘修复 + 水印检查
流程:
1. u2netp prob 掩码 (prob>0.5 单连通块)
2. 水印检测: 右下角区域, AI 掩码内的高亮白色半透明块
3. alpha = clip(prob*255) 平滑保留
4. 透明区 RGB 染色为边缘色 (防 GPU 插值拉白晕)
5. 2px 外缘颜色侵蚀 (杀白色 AA 边缘)
6. 封闭微孔填充
7. 裁剪保存
"""
from PIL import Image
import numpy as np
from scipy import ndimage
import onnxruntime as ort
import os

SRC = r'C:\Users\ASUS\Desktop\小左\f44b74fe3c91ec8f17d0ed810df24ad.jpg'
DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'
MODEL = os.path.join(os.path.expanduser('~'), '.u2net', 'u2netp.onnx')

img = Image.open(SRC).convert('RGB')
w, h = img.size
arr = np.array(img, dtype=np.float32)
lum = arr.mean(axis=2)

# ── 1. AI prob ──
small = img.resize((320, 320), Image.LANCZOS)
sess = ort.InferenceSession(MODEL, providers=['CPUExecutionProvider'])
a = np.array(small, dtype=np.float32) / 255.0
a = a[:, :, ::-1]
a = (a - np.array([0.485, 0.456, 0.406], dtype=np.float32)) / np.array([0.229, 0.224, 0.225], dtype=np.float32)
a = np.transpose(a, (2, 0, 1))[None, ...]
pred = sess.run(None, {'input.1': a})[0][0, 0]
prob = np.array(Image.fromarray((pred * 255).astype(np.uint8)).resize((w, h), Image.LANCZOS)).astype(np.float32) / 255

fg = prob > 0.5
fl, fn = ndimage.label(fg)
counts = ndimage.sum(fg, fl, range(1, fn + 1))
fg = (fl == np.argmax(counts) + 1)  # 只保留最大连通块
print(f'AI fg: {fg.mean()*100:.1f}%')

# ── 2. 水印检测: 右下角区域内, 半透明白色混入前景的块 ──
# 水印特征: 亮白 lum>240, 与棋盘格浅灰(≈245)接近但更白, 且位于角色脚下背景
white = np.array([255., 255., 255.])
dist = np.sqrt(((arr - white) ** 2).sum(axis=2))
# 右下角
wm_region = np.zeros((h, w), bool)
wm_region[int(h*0.7):, int(w*0.7):] = True
wm_cand = wm_region & fg & (dist < 6) & (prob < 0.9)  # AI 不确定的白像素
print(f'水印候选: {wm_cand.sum()}px')

# ── 3. alpha ──
alpha = np.clip(prob * 255, 0, 255).astype(np.float32)
alpha[~fg] = 0
# 轻微硬化: 边缘 alpha 抬升, 但保留平滑
alpha = np.where((alpha > 0) & (alpha < 255), np.clip(alpha + 30, 0, 255), alpha)

# ── 4. 透明区染色: 把透明像素 RGB 替换为最近前景色, 防插值拉白 ──
rgb = arr.copy()
tr = alpha < 128
op = ~tr
have = op.copy()
cand = tr.copy()
for it in range(200):
    if not cand.any():
        break
    grow = ndimage.binary_dilation(have, iterations=1) & cand
    if not grow.any():
        break
    box_sum = ndimage.uniform_filter(rgb, size=3, mode='constant') * 9
    cnt = ndimage.uniform_filter(have.astype(np.float32), size=3, mode='constant') * 9
    mean = box_sum / np.maximum(cnt[..., None], 1)
    rgb[grow] = mean[grow]
    have |= grow
    cand &= ~grow
print(f'透明区染色: {it} iters')

# ── 5. 2px 外缘颜色侵蚀 (杀 AA 白边) ──
alpha_bin = alpha > 200
tr2 = ~alpha_bin
d = ndimage.distance_transform_edt(tr2)
rim = alpha_bin & (d <= 2) & (d > 0)
inner = alpha_bin & (d > 2)
have2 = inner.copy()
cand2 = rim.copy()
for it in range(4):
    if not cand2.any():
        break
    grow = ndimage.binary_dilation(have2, iterations=1) & cand2
    if not grow.any():
        break
    box_sum = ndimage.uniform_filter(rgb, size=3, mode='constant') * 9
    cnt = ndimage.uniform_filter(have2.astype(np.float32), size=3, mode='constant') * 9
    mean = box_sum / np.maximum(cnt[..., None], 1)
    rgb[grow] = mean[grow]
    have2 |= grow
    cand2 &= ~grow
print(f'外缘侵蚀: {int(rim.sum())}px')

# ── 6. 封闭微孔填充 (发丝间隙) ──
tr3 = alpha < 128
ll, ln = ndimage.label(tr3)
border = set(ll[0, :]) | set(ll[-1, :]) | set(ll[:, 0]) | set(ll[:, -1])
border.discard(0)
sizes = ndimage.sum(tr3, ll, range(1, ln + 1))
holes = np.zeros_like(tr3)
n_holes = 0
for i in range(1, ln + 1):
    if i in border:
        continue
    if sizes[i - 1] <= 400:
        holes |= (ll == i)
        n_holes += 1
print(f'微孔: {n_holes}个, {int(holes.sum())}px')

have3 = ~tr3
cand3 = holes.copy()
for it in range(60):
    if not cand3.any():
        break
    grow = ndimage.binary_dilation(have3, iterations=1) & cand3
    if not grow.any():
        break
    box_sum = ndimage.uniform_filter(rgb, size=3, mode='constant') * 9
    cnt = ndimage.uniform_filter(have3.astype(np.float32), size=3, mode='constant') * 9
    mean = box_sum / np.maximum(cnt[..., None], 1)
    rgb[grow] = mean[grow]
    have3 |= grow
    cand3 &= ~grow
alpha[holes] = 255

# ── 7. 裁剪 ──
rows = np.any(alpha > 128, axis=1); cols = np.any(alpha > 128, axis=0)
ymin, ymax = np.where(rows)[0][[0, -1]]
xmin, xmax = np.where(cols)[0][[0, -1]]
rgba = np.dstack([rgb.astype(np.uint8), alpha.astype(np.uint8)])[ymin:ymax+1, xmin:xmax+1]
al = rgba[:, :, 3]
print(f'crop bbox: x{xmin}-{xmax} y{ymin}-{ymax} -> {rgba.shape[1]}x{rgba.shape[0]}')
print(f'opaque={(al>200).mean()*100:.1f}%, mid={((al>0)&(al<=200)).mean()*100:.1f}%, transparent={(al==0).mean()*100:.1f}%')

out = Image.fromarray(rgba, 'RGBA')
out.save(DST, 'PNG', optimize=True)
print(f'Saved {rgba.shape[1]}x{rgba.shape[0]}, {os.path.getsize(DST)/1024:.0f}KB')
