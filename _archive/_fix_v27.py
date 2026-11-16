"""v27: 小左腿间填充 + 半透明带颜色净化(防白晕)
1. 底部腿间透明洞(y>1500, 两侧flanked) -> 邻色填充, alpha=255
2. 全部 semi(0<a<255) 像素 -> 从 opaque 内层向外颜色传播 (杀棋盘格白)
3. 1px 外缘颜色侵蚀
4. 保存
"""
from PIL import Image
import numpy as np
from scipy import ndimage
import os

DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'

img = Image.open(DST).convert('RGBA')
arr = np.array(img).astype(np.float32)
h, w = arr.shape[:2]
alpha = arr[:, :, 3].copy()
rgb = arr[:, :, :3].copy()

# ── 1. 底部腿间透明洞: y>1500, 水平 span<=120, 左右都被 opaque flank (<=40px) ──
tr = alpha < 128
op = ~tr
reg = np.zeros((h, w), bool)
reg[1500:, :] = True
gap = tr & reg
lf = np.zeros_like(gap); rf = np.zeros_like(gap)
for off in range(1, 41):
    lf[:, off:] |= op[:, :-off]
    rf[:, :-off] |= op[:, off:]
gap2 = gap & lf & rf
# 宽度限制
gl, gn = ndimage.label(gap2)
keep = np.zeros_like(gap2)
for i in range(1, gn + 1):
    comp = gl == i
    xs = np.where(comp.any(axis=0))[0]
    if xs.max() - xs.min() <= 120:
        keep |= comp
print(f'腿间洞: {int(keep.sum())}px')
if keep.any():
    ys, xs = np.where(keep)
    print(f'  bbox x {xs.min()}-{xs.max()} y {ys.min()}-{ys.max()}')

# 颜色传播填充
have = op.copy()
cand = keep.copy()
for it in range(80):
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
alpha[keep] = 255

# ── 2. 半透明带颜色净化: semi 像素从 opaque 内层向外传播 ──
tr2 = alpha < 128
op2 = ~tr2
semi = (alpha >= 128) & (alpha < 255)
print(f'semi 带: {int(semi.sum())}px')
have2 = (alpha >= 255) | tr2  # opaque 内部 + 透明区(已染过) 都可做来源? 
# 只用 alpha=255 的内部做源, 向 semi 传播
have2 = alpha >= 255
cand2 = semi.copy()
for it in range(60):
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
print(f'semi 染色: {it} iters, 剩余 {int(cand2.sum())}px')

# 残余 semi (无法到达的) 用 unblend
if cand2.any():
    a_ = (alpha / 255.0)[..., None]
    C = rgb
    C_fg = (C - (1 - a_) * 245.0) / np.maximum(a_, 0.05)
    rgb = np.where(cand2[..., None], C_fg, rgb)

# ── 3. 1px 外缘颜色侵蚀 ──
b = alpha > 200
d = ndimage.distance_transform_edt(~b)
rim = b & (d <= 1.5) & (d > 0)
inner = b & (d > 1.5)
have3 = inner.copy()
cand3 = rim.copy()
for it in range(3):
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
print(f'外缘侵蚀: {int(rim.sum())}px')

out = np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha.astype(np.uint8)])
Image.fromarray(out, 'RGBA').save(DST, 'PNG', optimize=True)

# 验证统计
arr2 = np.array(Image.open(DST).convert('RGBA')).astype(np.float32)
al2 = arr2[:, :, 3]
rg2 = arr2[:, :, :3]
lum2 = rg2.mean(axis=2)
semi2 = (al2 > 0) & (al2 < 255)
print(f'验证: semi={semi2.sum()}px, semi lum>230: {(semi2 & (lum2 > 230)).sum()}')
rim2 = (al2 > 200) & (ndimage.distance_transform_edt(al2 < 128) <= 3)
print(f'验证: rim={rim2.sum()}px, rim lum>230: {(rim2 & (lum2 > 230)).sum()}')
tr3 = al2 < 128
print(f'验证: transparent lum>230: {(tr3 & (lum2 > 230)).sum()} (应为0, 染色过)')
print(f'{os.path.getsize(DST)/1024:.0f}KB')
