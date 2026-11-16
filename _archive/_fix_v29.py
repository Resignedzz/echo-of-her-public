"""v29: 腿缝彻底透明化 + 透明区颜色净化
1. 两腿间真实缝隙: alpha 二值化后的腿部中间区域, 若原图该区域是棋盘格灰白 -> alpha=0
2. 剩余透明区 RGB 染色为边缘色 (防插值白晕)
3. 边缘 alpha 保持二值(0/255), 不引入半透明
"""
from PIL import Image
import numpy as np
from scipy import ndimage
import os

DST = r'F:\echo-of-her\assets\pet-avatar-nobg.png'
SRC = r'C:\Users\ASUS\Desktop\小左\f44b74fe3c91ec8f17d0ed810df24ad.jpg'

img = Image.open(DST).convert('RGBA')
arr = np.array(img).astype(np.float32)
h, w = arr.shape[:2]
alpha = arr[:, :, 3].copy()
rgb = arr[:, :, :3].copy()

# 原图 (对齐裁剪偏移: crop x0=88, y0=85)
src_img = Image.open(SRC).convert('RGB')
src_arr = np.array(src_img).astype(np.float32)
sx0, sy0 = 88, 85

# ── 1. 找到腿部区域 ──
# 裁剪坐标: 腿部主体 y 1150-1568, 两腿外缘 x ~350-450 (左), 580-680 (右)
# 腿间缝: x 450-580 之间
tr = alpha == 0
op = alpha > 0

# 在 y>1450 行扫描: 找左腿右缘与右腿左缘
# 用每行的 opaque 段
leg_gap = np.zeros((h, w), bool)
for y in range(1450, h):
    row_op = op[y]
    # 找 350-750 间的 opaque 段
    segs = []
    in_seg = False
    start = 0
    for x in range(300, 801):
        if row_op[x] and not in_seg:
            in_seg = True; start = x
        elif not row_op[x] and in_seg:
            in_seg = False; segs.append((start, x-1))
    if in_seg: segs.append((start, 800))
    # 腿间缝 = 两个 opaque 段之间的透明段
    for i in range(len(segs)-1):
        g0, g1 = segs[i][1]+1, segs[i+1][0]-1
        if g1 - g0 + 1 < 1: continue
        # 检查原图该区域是否为棋盘格灰白
        src_region = src_arr[sy0+y, sx0+g0:sx0+g1+1]
        if len(src_region) == 0: continue
        # 棋盘格: 高亮 + 低饱和
        mx = src_region.max(axis=1)
        mn = src_region.min(axis=1)
        sat = mx - mn
        bright = mx > 200
        if (sat < 40).mean() > 0.7 and bright.mean() > 0.5:
            leg_gap[y, g0:g1+1] = True

# 连通组件过滤: 只保留大的竖直缝 (高度>20)
gl, gn = ndimage.label(leg_gap)
keep = np.zeros_like(leg_gap)
for i in range(1, gn+1):
    comp = gl == i
    ys = np.where(comp.any(axis=1))[0]
    if ys.max() - ys.min() > 20:
        keep |= comp
print(f'腿间缝 (真缝隙): {int(keep.sum())}px')
if keep.any():
    ys, xs = np.where(keep)
    print(f'  bbox x {xs.min()}-{xs.max()} y {ys.min()}-{ys.max()}')

# ── 2. 腿缝 -> alpha=0 (真透明) ──
alpha[keep] = 0

# ── 3. 全透明区染色 (从 opaque 边缘向外) ──
tr2 = alpha == 0
op2 = ~tr2
have = op2.copy()
cand = tr2.copy()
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

# ── 4. 1px 外缘侵蚀 ──
d = ndimage.distance_transform_edt(tr2)
rim = op2 & (d <= 1.5) & (d > 0)
inner = op2 & (d > 1.5)
have2 = inner.copy()
cand2 = rim.copy()
for it in range(3):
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

out = np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha.astype(np.uint8)])
Image.fromarray(out, 'RGBA').save(DST, 'PNG', optimize=True)

arr2 = np.array(Image.open(DST).convert('RGBA')).astype(np.float32)
al2 = arr2[:, :, 3]
print(f'验证: alpha unique: {set(np.unique(al2))}')
print(f'验证: opaque={(al2>0).mean()*100:.1f}%, transparent={(al2==0).mean()*100:.1f}%')
print(f'{os.path.getsize(DST)/1024:.0f}KB')
