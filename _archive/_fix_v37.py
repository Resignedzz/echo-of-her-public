"""v37: 清除绿色污染边缘 + 全面边缘净化
1. 绿色像素 (g-r>15, g-b>15, g>140) 在边缘带 -> alpha=0 (原图是背景)
2. 新边缘带灰白亮像素 -> 内部色替换
3. 外部透明区最近邻染色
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

# 1. 绿色像素清除
gmask = (alpha > 0) & (rgb[:,:,1] > 140) & (rgb[:,:,1] - rgb[:,:,0] > 15) & (rgb[:,:,1] - rgb[:,:,2] > 15)
print(f'绿色像素清除: {int(gmask.sum())}px')
alpha[gmask] = 0

# 2. 边缘净化: d<=2.5 的灰白亮像素用内部色替换
op = alpha > 0
d_op = ndimage.distance_transform_edt(op)
target = op & (d_op <= 2.5) & (sat < 10) & (lum > 200)
print(f'边缘灰白亮: {int(target.sum())}px')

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
print(f'边缘侵蚀: {it} iters')

# 3. 外部透明区最近邻染色
tr = alpha == 0
op2 = ~tr
d2, idx = ndimage.distance_transform_edt(op2, return_indices=True)
nearest_rgb = rgb[idx[0], idx[1]]
ll, ln = ndimage.label(tr)
border = set(ll[0, :]) | set(ll[-1, :]) | set(ll[:, 0]) | set(ll[:, -1])
border.discard(0)
ext_tr = np.zeros_like(tr)
for i in border:
    ext_tr |= (ll == i)
rgb[ext_tr] = nearest_rgb[ext_tr]
holes = tr & ~ext_tr
if holes.any():
    rgb[holes] = nearest_rgb[holes]
print(f'外部透明区染色: {int(ext_tr.sum())}px, 微孔: {int(holes.sum())}px')

out = np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha.astype(np.uint8)])
Image.fromarray(out, 'RGBA').save(DST, 'PNG', optimize=True)

# 验证
arr2 = np.array(Image.open(DST).convert('RGBA')).astype(np.float32)
al2 = arr2[:, :, 3]
rg2 = arr2[:, :, :3]
lum2 = rg2.mean(axis=2)
sat2 = rg2.max(axis=2) - rg2.min(axis=2)
g2 = (al2 > 0) & (rg2[:,:,1] > 140) & (rg2[:,:,1] - rg2[:,:,0] > 15) & (rg2[:,:,1] - rg2[:,:,2] > 15)
print(f'验证: 绿色剩余 {int(g2.sum())}px')
op3 = al2 > 0
d3 = ndimage.distance_transform_edt(op3)
for dd, name in [(0.5, 'd<=1'), (1.5, 'd1-2'), (2.5, 'd2-3')]:
    m = op3 & (d3 <= dd) & (d3 > dd-1)
    if m.sum():
        hot = m & (sat2 < 10) & (lum2 > 200)
        print(f'{name}: {int(m.sum())}px, 灰白亮: {int(hot.sum())}')
print(f'opaque={(al2>0).mean()*100:.1f}%')
print(f'{os.path.getsize(DST)/1024:.0f}KB')
