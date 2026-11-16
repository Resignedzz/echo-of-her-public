"""v28: alpha 彻底二值化 + 腿缝重填 + 全透明区染色
1. alpha: a>=128 -> 255, a<128 -> 0 (消灭半透明带 = 消灭白晕/粉紫过渡)
2. 腿间缝: y>1450, flank<=60, span<=140 的透明段全部填充 (a=255)
3. 全透明区 RGB 从边缘向外染色 (角色色, 防 GPU 插值拉白)
4. 1px 外缘侵蚀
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

# ── 1. alpha 二值化 ──
alpha = np.where(alpha >= 128, 255, 0).astype(np.float32)
print(f'二值化后 opaque={(alpha>0).mean()*100:.1f}%')

# ── 2. 腿间缝: y>1450, flank<=60, span<=140 ──
tr = alpha == 0
op = alpha > 0
reg = np.zeros((h, w), bool)
reg[1450:, :] = True
gap = tr & reg
lf = np.zeros_like(gap); rf = np.zeros_like(gap)
for off in range(1, 61):
    lf[:, off:] |= op[:, :-off]
    rf[:, :-off] |= op[:, off:]
gap2 = gap & lf & rf
gl, gn = ndimage.label(gap2)
keep = np.zeros_like(gap2)
for i in range(1, gn + 1):
    comp = gl == i
    xs = np.where(comp.any(axis=0))[0]
    if xs.max() - xs.min() <= 140:
        keep |= comp
print(f'腿间缝填充: {int(keep.sum())}px')
if keep.any():
    ys, xs = np.where(keep)
    print(f'  bbox x {xs.min()}-{xs.max()} y {ys.min()}-{ys.max()}')

# 3. 缝填充色: 邻色传播
have = op.copy()
cand = keep.copy()
for it in range(100):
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

# ── 4. 全透明区染色 ──
tr2 = alpha == 0
op2 = ~tr2
have2 = op2.copy()
cand2 = tr2.copy()
for it in range(250):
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
print(f'透明区染色: {it} iters')

# ── 5. 1px 外缘侵蚀 ──
d = ndimage.distance_transform_edt(tr2)
rim = op2 & (d <= 1.5) & (d > 0)
inner = op2 & (d > 1.5)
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

# 验证
arr2 = np.array(Image.open(DST).convert('RGBA')).astype(np.float32)
al2 = arr2[:, :, 3]
print(f'验证: alpha只有0/255: {set(np.unique(al2))}')
print(f'验证: opaque={(al2>0).mean()*100:.1f}%, transparent={(al2==0).mean()*100:.1f}%')
print(f'{os.path.getsize(DST)/1024:.0f}KB')
