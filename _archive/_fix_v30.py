"""v30: 沿原图描边线挖空两腿间真实缝隙
1. 原图逐行找腿内缘描边 (lum<150, r>b+20): 左簇 x600-635, 右簇 x655-685
2. 两线之间 = 缝 -> 裁剪坐标 alpha=0
3. 透明区染色
"""
from PIL import Image
import numpy as np
from scipy import ndimage
import os

DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'
SRC = r'C:\Users\ASUS\Desktop\小左\f44b74fe3c91ec8f17d0ed810df24ad.jpg'

# 原图描边定位
src = np.array(Image.open(SRC).convert('RGB')).astype(np.float32)
r, g, b = src[:, :, 0], src[:, :, 1], src[:, :, 2]
lum = src.mean(axis=2)
edge = (lum < 150) & ((r - b) > 20)

# 逐行找左右腿内缘 (y 1380-1652)
left_line = {}
right_line = {}
for y in range(1380, 1653):
    row = edge[y, 560:720]
    xs = np.where(row)[0] + 560
    if len(xs) == 0:
        continue
    # 聚类
    clusters = []
    st = xs[0]; prev = xs[0]
    for x in xs[1:]:
        if x - prev > 8:
            clusters.append((st, prev)); st = x
        prev = x
    clusters.append((st, prev))
    # 左内缘: x600-640 范围内最右的簇
    left_c = [c for c in clusters if 590 <= c[0] <= 645]
    # 右内缘: x650-690 范围内最左的簇
    right_c = [c for c in clusters if 645 <= c[1] <= 695]
    if left_c:
        left_line[y] = max(c[1] for c in left_c)
    if right_c:
        right_line[y] = min(c[0] for c in right_c)

print(f'描边线: 左腿 {len(left_line)} 行, 右腿 {len(right_line)} 行')
if left_line:
    ys = sorted(left_line)
    print(f'左线 y {ys[0]}-{ys[-1]}: x {left_line[ys[0]]} -> {left_line[ys[-1]]}')
if right_line:
    ys = sorted(right_line)
    print(f'右线 y {ys[0]}-{ys[-1]}: x {right_line[ys[0]]} -> {right_line[ys[-1]]}')

# 当前裁剪图
img = Image.open(DST).convert('RGBA')
arr = np.array(img).astype(np.float32)
alpha = arr[:, :, 3].copy()
rgb = arr[:, :, :3].copy()

# 裁剪偏移 (x0=88, y0=85)
SX, SY = 88, 85

# 缝 mask: 左右线都存在的行, 两线之间 (留1px余量)
gap = np.zeros_like(alpha, dtype=bool)
for y in left_line:
    if y not in right_line:
        continue
    l = left_line[y] + 1
    rr = right_line[y] - 1
    if rr - l < 1:
        continue
    cy = y - SY
    if 0 <= cy < alpha.shape[0]:
        cx0 = max(0, l - SX)
        cx1 = min(alpha.shape[1], rr - SX + 1)
        if cx1 > cx0:
            gap[cy, cx0:cx1] = True
print(f'缝 mask: {int(gap.sum())}px')
if gap.any():
    ys, xs = np.where(gap)
    print(f'  bbox x {xs.min()}-{xs.max()} y {ys.min()}-{ys.max()}')

# 挖空
alpha[gap] = 0

# 全透明区染色
tr = alpha == 0
op = ~tr
have = op.copy()
cand = tr.copy()
for it in range(250):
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

# 保存
out = np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha.astype(np.uint8)])
Image.fromarray(out, 'RGBA').save(DST, 'PNG', optimize=True)
arr2 = np.array(Image.open(DST).convert('RGBA')).astype(np.float32)
al2 = arr2[:, :, 3]
print(f'验证: opaque={(al2>0).mean()*100:.1f}%, transparent={(al2==0).mean()*100:.1f}%')
print(f'{os.path.getsize(DST)/1024:.0f}KB')
