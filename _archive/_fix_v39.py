"""v39: 修复 — 清除像素时 alpha 和 RGB 一起清零
bug: v38 只清 alpha, RGB 残留绿色被后续染色传播
fix: alpha=0 处 RGB 同步清零, 传播均值自然排除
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

def gm(rgb, alpha):
    g = rgb[:,:,1]
    return (alpha > 0) & (g > 120) & (g - rgb[:,:,0] > 10) & (g - rgb[:,:,2] > 10)

# 迭代清除 (alpha+RGB 同步)
for round_i in range(6):
    m = gm(rgb, alpha)
    n = int(m.sum())
    if n == 0:
        print(f'第{round_i}轮: 无绿色')
        break
    print(f'第{round_i}轮: 清除 {n}px 绿色')
    alpha[m] = 0
    rgb[m] = 0
    # 重新染色: 最近邻 (0 不会干扰距离)
    op = alpha > 0
    d, idx = ndimage.distance_transform_edt(op, return_indices=True)
    nearest_rgb = rgb[idx[0], idx[1]]
    tr = alpha == 0
    rgb[tr] = nearest_rgb[tr]

# 边缘净化
op = alpha > 0
sat = rgb.max(axis=2) - rgb.min(axis=2)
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

# 保存前透明区 RGB 最终染色
op = alpha > 0
d, idx = ndimage.distance_transform_edt(op, return_indices=True)
nearest_rgb = rgb[idx[0], idx[1]]
rgb[alpha == 0] = nearest_rgb[alpha == 0]

out = np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha.astype(np.uint8)])
Image.fromarray(out, 'RGBA').save(DST, 'PNG', optimize=True)

# 验证
arr2 = np.array(Image.open(DST).convert('RGBA')).astype(np.float32)
al2 = arr2[:, :, 3]
rg2 = arr2[:, :, :3]
g2 = (al2 > 0) & (rg2[:,:,1] > 120) & (rg2[:,:,1] - rg2[:,:,0] > 10) & (rg2[:,:,1] - rg2[:,:,2] > 10)
print(f'验证: 绿色剩余 {int(g2.sum())}px')
lum2 = rg2.mean(axis=2)
sat2 = rg2.max(axis=2) - rg2.min(axis=2)
op3 = al2 > 0
d3 = ndimage.distance_transform_edt(op3)
for dd, name in [(0.5, 'd<=1'), (1.5, 'd1-2'), (2.5, 'd2-3')]:
    m = op3 & (d3 <= dd) & (d3 > dd-1)
    if m.sum():
        hot = m & (sat2 < 10) & (lum2 > 200)
        print(f'{name}: {int(m.sum())}px, 灰白亮: {int(hot.sum())}')
print(f'opaque={(al2>0).mean()*100:.1f}%')
print(f'{os.path.getsize(DST)/1024:.0f}KB')
