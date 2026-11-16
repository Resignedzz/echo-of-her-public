"""v32: 修正 — 只对与图像边界连通的外部透明区做距离变换
内部微孔(发丝间)不算外部背景, 不参与边缘侵蚀
1. 外部透明区 = 与边界连通的 alpha=0 组件
2. 对此外部区做距离变换, 找 d<=2 的边缘带
3. 内部颜色源 = 其余不透明像素
4. 侵蚀边缘带颜色 + 外部透明区染色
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
# 外部透明区: 与边界连通
ll, ln = ndimage.label(tr)
border = set(ll[0, :]) | set(ll[-1, :]) | set(ll[:, 0]) | set(ll[:, -1])
border.discard(0)
ext_tr = np.zeros_like(tr)
for i in border:
    ext_tr |= (ll == i)
print(f'外部透明区: {int(ext_tr.sum())}px (总透明 {int(tr.sum())}px)')

# 内部微孔 (不连边界的透明组件)
holes = tr & ~ext_tr
print(f'内部微孔: {int(holes.sum())}px')

# 距离变换 (只对外部透明)
d = ndimage.distance_transform_edt(ext_tr)
op = ~tr
rim = op & (d <= 2) & (d > 0)
inner = op & (d > 2)
print(f'边缘带: {int(rim.sum())}px, 内部源: {int(inner.sum())}px')

# 边缘侵蚀
have = inner.copy()
cand = rim.copy()
for it in range(10):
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

# 外部透明区染色
have2 = ~ext_tr
cand2 = ext_tr.copy()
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
print(f'外部透明区染色: {it} iters')

out = np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha.astype(np.uint8)])
Image.fromarray(out, 'RGBA').save(DST, 'PNG', optimize=True)

# 验证
arr2 = np.array(Image.open(DST).convert('RGBA')).astype(np.float32)
al2 = arr2[:, :, 3]
rg2 = arr2[:, :, :3]
lum2 = rg2.mean(axis=2)
tr3 = al2 == 0
ll2, ln2 = ndimage.label(tr3)
border2 = set(ll2[0, :]) | set(ll2[-1, :]) | set(ll2[:, 0]) | set(ll2[:, -1])
border2.discard(0)
ext2 = np.zeros_like(tr3)
for i in border2:
    ext2 |= (ll2 == i)
d2 = ndimage.distance_transform_edt(ext2)
rim2 = (al2 > 0) & (d2 <= 2) & (d2 > 0)
print(f'验证 rim(d<=2): {int(rim2.sum())}px, lum>230: {(lum2[rim2]>230).sum()} ({(lum2[rim2]>230).mean()*100:.1f}%)' if rim2.sum() else '验证 rim: 0')
# 透明区亮度
print(f'外部透明区 lum>230: {(lum2[ext2]>230).sum()}')
print(f'{os.path.getsize(DST)/1024:.0f}KB')
