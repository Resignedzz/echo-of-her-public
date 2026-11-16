"""v34: 修复颜色传播 bug — 均值必须按 have 掩码加权
bug: box_sum = uniform_filter(rgb) 把未填充的白色 rim 像素也算进均值
fix: box_sum = uniform_filter(rgb * have) 只统计已填充像素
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
d_op = ndimage.distance_transform_edt(op)

rim = op & (d_op <= 2)
inner = op & (d_op > 2)
print(f'边缘带(d<=2): {int(rim.sum())}px, 内部源: {int(inner.sum())}px')

# 正确传播: 均值只算 have 内的像素
have = inner.copy()
cand = rim.copy()
for it in range(20):
    if not cand.any():
        break
    grow = ndimage.binary_dilation(have, iterations=1) & cand
    if not grow.any():
        break
    have_f = have.astype(np.float32)
    box_sum = ndimage.uniform_filter(rgb * have_f[..., None], size=3, mode='constant') * 9
    cnt = ndimage.uniform_filter(have_f, size=3, mode='constant') * 9
    mean = box_sum / np.maximum(cnt[..., None], 1)
    rgb[grow] = mean[grow]
    have |= grow
    cand &= ~grow
print(f'边缘侵蚀: {it} iters, 剩余 {int(cand.sum())}px')

# 外部透明区染色 (同样掩码加权)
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

# 验证
arr2 = np.array(Image.open(DST).convert('RGBA')).astype(np.float32)
al2 = arr2[:, :, 3]
rg2 = arr2[:, :, :3]
lum2 = rg2.mean(axis=2)
op2 = al2 > 0
d2 = ndimage.distance_transform_edt(op2)
rim1 = op2 & (d2 <= 1)
rim2 = op2 & (d2 <= 2) & (d2 > 1)
print(f'验证 rim1: {int(rim1.sum())}px, lum>230: {(lum2[rim1]>230).sum()} ({(lum2[rim1]>230).mean()*100:.1f}%)')
print(f'验证 rim2: {int(rim2.sum())}px, lum>230: {(lum2[rim2]>230).sum()} ({(lum2[rim2]>230).mean()*100:.1f}%)')
print(f'{os.path.getsize(DST)/1024:.0f}KB')
