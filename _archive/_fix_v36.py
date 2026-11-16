"""v36: 最近邻颜色扩展 — 透明区每个像素取最近不透明像素的颜色
修复均值传播导致的浅色混入(深底灰晕根因)
1. distance_transform_edt(return_indices) 找每个像素最近的不透明像素
2. 外部透明区: rgb = rgb[nearest_opaque]
3. alpha 保持二值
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

op = alpha > 0

# 最近邻索引
d, idx = ndimage.distance_transform_edt(op, return_indices=True)
nn_y = idx[0]
nn_x = idx[1]
nearest_rgb = rgb[nn_y, nn_x]

# 外部透明区 (与边界连通)
tr = alpha == 0
ll, ln = ndimage.label(tr)
border = set(ll[0, :]) | set(ll[-1, :]) | set(ll[:, 0]) | set(ll[:, -1])
border.discard(0)
ext_tr = np.zeros_like(tr)
for i in border:
    ext_tr |= (ll == i)
print(f'外部透明区: {int(ext_tr.sum())}px')

# 外部透明区染色 = 最近邻不透明像素颜色
rgb[ext_tr] = nearest_rgb[ext_tr]
# 内部微孔也处理 (发丝间)
holes = tr & ~ext_tr
if holes.any():
    rgb[holes] = nearest_rgb[holes]
    print(f'内部微孔染色: {int(holes.sum())}px')

out = np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha.astype(np.uint8)])
Image.fromarray(out, 'RGBA').save(DST, 'PNG', optimize=True)

# 验证: 透明区颜色 vs 边缘颜色
arr2 = np.array(Image.open(DST).convert('RGBA')).astype(np.float32)
al2 = arr2[:, :, 3]
rg2 = arr2[:, :, :3]
lum2 = rg2.mean(axis=2)
op2 = al2 > 0
d2 = ndimage.distance_transform_edt(op2)
# 透明侧 d<=4 的亮度
tr2 = al2 == 0
ll2, ln2 = ndimage.label(tr2)
border2 = set(ll2[0, :]) | set(ll2[-1, :]) | set(ll2[:, 0]) | set(ll2[:, -1])
border2.discard(0)
ext2 = np.zeros_like(tr2)
for i in border2:
    ext2 |= (ll2 == i)
d_tr = ndimage.distance_transform_edt(ext2)
for dd, name in [(0.5, 'tr d<=1'), (2.5, 'tr d1-3'), (4.5, 'tr d3-5')]:
    m = ext2 & (d_tr <= dd) & (d_tr > dd-2)
    if m.sum():
        print(f'{name}: {int(m.sum())}px, lum mean {lum2[m].mean():.0f} (应接近相邻不透明像素)')
print(f'{os.path.getsize(DST)/1024:.0f}KB')
