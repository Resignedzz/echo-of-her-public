"""v31: 强力边缘净化 — 2px 边缘颜色全部用内部颜色侵蚀替换
原理: 白边像素的白 RGB 是棋盘格污染, 用距离传播把内部真实颜色推到边缘
1. 边缘带: d<=2 的不透明像素 (从透明边界向内 2px)
2. 内部颜色源: d>2 的不透明像素
3. 多轮迭代: 边缘带从内向外替换颜色
4. 透明区染色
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

tr = alpha == 0
op = ~tr
d = ndimage.distance_transform_edt(tr)

# 边缘带: d<=2
rim = op & (d <= 2)
inner = op & (d > 2)
print(f'边缘带: {int(rim.sum())}px, 内部源: {int(inner.sum())}px')

have = inner.copy()
cand = rim.copy()
for it in range(30):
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
print(f'边缘侵蚀: {it} iters, 剩余 {int(cand.sum())}px')

# 透明区染色 (2px 已侵蚀, 透明区继续向外染色)
tr2 = alpha == 0
have2 = ~tr2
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

out = np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha.astype(np.uint8)])
Image.fromarray(out, 'RGBA').save(DST, 'PNG', optimize=True)

# 验证边缘
arr2 = np.array(Image.open(DST).convert('RGBA')).astype(np.float32)
al2 = arr2[:, :, 3]
rg2 = arr2[:, :, :3]
lum2 = rg2.mean(axis=2)
tr3 = al2 == 0
d2 = ndimage.distance_transform_edt(tr3)
rim2 = (al2 > 0) & (d2 <= 2) & (d2 > 0)
print(f'验证 rim(d<=2): {int(rim2.sum())}px, lum>230: {(lum2[rim2]>230).sum()}')
print(f'{os.path.getsize(DST)/1024:.0f}KB')
