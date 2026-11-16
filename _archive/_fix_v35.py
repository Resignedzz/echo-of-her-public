"""v35: 深底白晕修复 — 侵蚀带扩到 d<=3.5, 只替换灰白亮像素
1. 目标: op & d<=3.5 & sat<10 & lum>200 (棋盘格白污染)
2. 传播源: 其余不透明像素 (内部 + 深色描边 + 有色高光)
3. 掩码加权均值传播
4. 外部透明区染色
"""
from PIL import Image
import numpy as np
from scipy import ndimage
import os

DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'

img = Image.open(DST).convert('RGBA')
arr = np.array(img).astype(np.float32)
alpha = arr[:, :, 3].copy()
rgb = arr[:, :, :3].copy()
lum = rgb.mean(axis=2)
sat = rgb.max(axis=2) - rgb.min(axis=2)

op = alpha > 0
d_op = ndimage.distance_transform_edt(op)

# 目标: 边缘带内的灰白亮像素
target = op & (d_op <= 3.5) & (sat < 10) & (lum > 200)
print(f'目标(灰白亮边缘): {int(target.sum())}px')

have = op & ~target
cand = target.copy()
for it in range(30):
    if not cand.any():
        break
    grow = ndimage.binary_dilation(have, iterations=1) & cand
    if not grow.any():
        break
    hf = have.astype(np.float32)
    box_sum = ndimage.uniform_filter(rgb * hf[..., None], size=3, mode='constant') * 9
    cnt = ndimage.uniform_filter(hf, size=3, mode='constant') * 9
    mean = box_sum / np.maximum(cnt[..., None], 1)
    rgb[grow] = mean[grow]
    have |= grow
    cand &= ~grow
print(f'侵蚀: {it} iters, 剩余 {int(cand.sum())}px')

# 外部透明区染色
tr = alpha == 0
ll, ln = ndimage.label(tr)
border = set(ll[0, :]) | set(ll[-1, :]) | set(ll[:, 0]) | set(ll[:, -1])
border.discard(0)
ext_tr = np.zeros_like(tr)
for i in border:
    ext_tr |= (ll == i)

have2 = ~ext_tr
cand2 = ext_tr.copy()
for it in range(250):
    if not cand2.any():
        break
    grow = ndimage.binary_dilation(have2, iterations=1) & cand2
    if not grow.any():
        break
    hf = have2.astype(np.float32)
    box_sum = ndimage.uniform_filter(rgb * hf[..., None], size=3, mode='constant') * 9
    cnt = ndimage.uniform_filter(hf, size=3, mode='constant') * 9
    mean = box_sum / np.maximum(cnt[..., None], 1)
    rgb[grow] = mean[grow]
    have2 |= grow
    cand2 &= ~grow
print(f'外部透明区染色: {it} iters')

out = np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha.astype(np.uint8)])
Image.fromarray(out, 'RGBA').save(DST, 'PNG', optimize=True)

# 验证: 深底合成边缘亮度
arr2 = np.array(Image.open(DST).convert('RGBA')).astype(np.float32)
al2 = arr2[:, :, 3]
rg2 = arr2[:, :, :3]
lum2 = rg2.mean(axis=2)
sat2 = rg2.max(axis=2) - rg2.min(axis=2)
op2 = al2 > 0
d2 = ndimage.distance_transform_edt(op2)
for dd, name in [(0.5, 'd<=1'), (1.5, 'd1-2'), (2.5, 'd2-3'), (3.5, 'd3-4')]:
    m = op2 & (d2 <= dd) & (d2 > dd-1)
    if m.sum():
        hot = m & (sat2 < 10) & (lum2 > 200)
        print(f'{name}: {int(m.sum())}px, lum mean {lum2[m].mean():.0f}, 灰白亮: {int(hot.sum())}')
print(f'{os.path.getsize(DST)/1024:.0f}KB')
