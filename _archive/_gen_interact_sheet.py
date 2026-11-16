"""从互动视频生成精灵图：隔帧采样 121 帧（24fps 播放=5秒），u2net 抠像，16x8 网格 180x240 格。"""
import cv2
import os
import numpy as np
from PIL import Image
from scipy import ndimage
import onnxruntime as ort

SRC = r'C:\Users\ASUS\Desktop\小左\动态动作\125e329cb5cd3b46e7cec6d7438cdebe.mp4'
DST = r'F:\echo-of-her\assets\pet-actions\pet-action-interact.png'
MODEL = os.path.join(os.path.expanduser('~'), '.u2net', 'u2netp.onnx')

COLS, ROWS = 16, 8
CELL_W, CELL_H = 180, 240
SAMPLE_EVERY = 2  # 241 帧 -> 121 帧
MAX_HOLE_AREA = 1500  # 只补小于此面积的洞（发丝间隙），更大的洞（两腿间背景）保持透明
# 两腿间缝隙清除：u2net 把窄缝误判为前景；身体有轻微摆动，需逐行定位两腿内边缘后清除其间暗色像素
GAP_Y0, GAP_Y1 = 945, 1185
LEG_X0, LEG_X1 = 260, 470  # 腿部x范围(含摆动余量)，避免把侧边亮色反射当腿
MAX_GAP_W = 100  # 单行缝隙宽度上限，超过视为异常跳过
# 脚下阴影/反射清除：脚本体亮色保留，其下方阴影、反射与脚底灰渐变过渡带全部清除
FOOT_Y0, SHADOW_MAX_BRIGHT = 1185, 185

MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

sess = ort.InferenceSession(MODEL, providers=['CPUExecutionProvider'])
IN = sess.get_inputs()[0].name


def seg_prob(rgb):
    h, w = rgb.shape[:2]
    small = Image.fromarray(rgb).resize((320, 320), Image.LANCZOS)
    a = np.array(small, dtype=np.float32) / 255.0
    a = a[:, :, ::-1]
    a = (a - MEAN) / STD
    a = np.transpose(a, (2, 0, 1))[None, ...]
    pred = sess.run(None, {IN: a})[0][0, 0]
    return np.array(
        Image.fromarray((np.clip(pred, 0, 1) * 255).astype(np.uint8)).resize((w, h), Image.LANCZOS)
    ).astype(np.float32) / 255


def extract(rgb):
    """返回 RGBA：人物不透明、黑背景与水印透明，边缘按黑底反解去黑晕。"""
    prob = seg_prob(rgb)
    mask = prob > 0.45
    # 只补小洞（发丝间隙、抗锯齿孔隙），保留大洞（两腿之间的背景）为透明
    lbl_bg, n_bg = ndimage.label(~mask)
    if n_bg:
        border = set(np.unique(np.concatenate(
            [lbl_bg[0, :], lbl_bg[-1, :], lbl_bg[:, 0], lbl_bg[:, -1]]))) - {0}
        sizes = ndimage.sum(np.ones(lbl_bg.shape), lbl_bg, range(1, n_bg + 1))
        for k in range(1, n_bg + 1):
            if k not in border and sizes[k - 1] <= MAX_HOLE_AREA:
                mask[lbl_bg == k] = True
    fg = mask
    lbl, n = ndimage.label(fg)
    if n > 1:
        counts = ndimage.sum(fg, lbl, range(1, n + 1))
        fg = lbl == (np.argmax(counts) + 1)
    # 清除两腿之间被误含进前景的缝隙（含暗色阴影与亮色地面反射）：
    # 腿是贯穿整个区域的高亮纵向结构, 按列统计亮像素数定位左右两腿, 逐行清除两腿内边缘之间全部像素
    mx = rgb.max(axis=2)
    gap = np.zeros_like(fg)
    bright = (mx > 90) & fg
    colcnt = bright[GAP_Y0:GAP_Y1 + 1, :].sum(axis=0)
    cols = np.where(colcnt > 60)[0]
    if len(cols):
        runs = np.split(cols, np.where(np.diff(cols) > 5)[0] + 1)
        runs = sorted(runs, key=lambda r: int(colcnt[r].sum()), reverse=True)[:2]
        if len(runs) == 2:
            (LC, RC) = sorted(runs, key=lambda r: r[0])
            for y in range(GAP_Y0, GAP_Y1 + 1):
                lb = np.where(bright[y, LC[0]:LC[-1] + 1])[0]
                rb = np.where(bright[y, RC[0]:RC[-1] + 1])[0]
                if len(lb) == 0 or len(rb) == 0:
                    continue
                li = LC[0] + lb[-1]
                ri = RC[0] + rb[0]
                if 1 <= ri - li <= MAX_GAP_W:
                    gap[y, li + 1:ri] = True
            fg &= ~gap
    # 清除脚下阴影与地面反射（脚本体亮色保留，灰暗反射清除；脚趾缝暗像素自然透空）
    shadow = fg & (mx < SHADOW_MAX_BRIGHT)
    shadow[:FOOT_Y0, :] = False
    fg &= ~shadow
    if not fg.any():
        return np.zeros((rgb.shape[0], rgb.shape[1], 4), dtype=np.uint8)

    alpha = np.clip(prob * 255 * 1.25, 0, 255)
    alpha[~fg] = 0
    # 边缘不透明度拉满：前景内部全部完全不透明（含发梢低置信末端），无半透明残留
    alpha[fg] = 255

    af = alpha.astype(np.float32) / 255.0
    band = (alpha > 25) & (alpha < 250)
    rgbf = rgb.astype(np.float32)
    if band.any():
        rgbf[band] = np.clip(rgbf[band] / np.maximum(af[band], 0.15)[..., None], 0, 255)
    rgbf[alpha < 10] = 0
    return np.dstack([rgbf.astype(np.uint8), alpha.astype(np.uint8)])


cap = cv2.VideoCapture(SRC)
frames = []
i = 0
while True:
    ok, frame = cap.read()
    if not ok:
        break
    if i % SAMPLE_EVERY == 0:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        frames.append(extract(rgb))
        if len(frames) % 20 == 0:
            print(f'  {len(frames)} frames...')
    i += 1
cap.release()
print(f'sampled frames: {len(frames)} / total {i}')

# 角色联合包围盒（按 alpha，排除水印/背景）
H, W = frames[0].shape[:2]
y_lo, y_hi, x_lo, x_hi = H, 0, W, 0
for rgba in frames:
    a = rgba[:, :, 3]
    m = a > 25
    if m.any():
        yy, xx = np.where(m)
        y_lo, y_hi = min(y_lo, yy.min()), max(y_hi, yy.max())
        x_lo, x_hi = min(x_lo, xx.min()), max(x_hi, xx.max())
print(f'char bbox: x {x_lo}-{x_hi} ({x_hi - x_lo}px), y {y_lo}-{y_hi} ({y_hi - y_lo}px)')

# 裁剪窗口：完整包含角色联合包围盒（含脚下阴影），四周加 8px 边距，绝不切到角色
pad = 8
x0, x1 = max(0, x_lo - pad), min(W, x_hi + 1 + pad)
y0, y1 = max(0, y_lo - pad), min(H, y_hi + 1 + pad)
cw, chh = x1 - x0, y1 - y0
print(f'crop window: x {x0}-{x1}, y {y0}-{y1} ({cw}x{chh}), char {x_hi - x_lo + 1}x{y_hi - y_lo + 1}')

# 裁切检查：窗口最顶行/最底行不应有角色像素（证明没切到头发和脚）
edge_top = max(int(f[y0, :, 3].max()) for f in frames)
edge_btm = max(int(f[y1 - 1, :, 3].max()) for f in frames)
print(f'window-edge alpha: top={edge_top}, bottom={edge_btm} (应≈0)')

# 等比缩放进格子（保持比例，空余处透明），水平居中、底部对齐
scale = min(CELL_W / cw, CELL_H / chh)
dw, dh = max(1, round(cw * scale)), max(1, round(chh * scale))
ox, oy = (CELL_W - dw) // 2, CELL_H - dh
print(f'cell fit: {dw}x{dh} at ({ox},{oy})')

sheet = np.zeros((ROWS * CELL_H, COLS * CELL_W, 4), dtype=np.uint8)
for idx, rgba in enumerate(frames):
    crop = rgba[y0:y1, x0:x1]
    fitted = cv2.resize(crop, (dw, dh), interpolation=cv2.INTER_AREA)
    cell = np.zeros((CELL_H, CELL_W, 4), dtype=np.uint8)
    cell[oy:oy + dh, ox:ox + dw] = fitted
    r, c = divmod(idx, COLS)
    sheet[r * CELL_H:(r + 1) * CELL_H, c * CELL_W:(c + 1) * CELL_W] = cell

# 水印检查：窗口底部 10% 应基本透明（脚与阴影已完整包含在窗口内，底部只剩空白）
wm = frames[0][y1 - int(chh * 0.1):y1, :, 3]
print(f'bottom-band alpha: max={wm.max()}, mean={wm.mean():.2f} (应接近0)')

Image.fromarray(sheet, 'RGBA').save(DST, 'PNG', optimize=True)
print(f'saved: {DST} ({os.path.getsize(DST) / 1024:.0f}KB)')

a = sheet[:, :, 3]
n_used = len(frames)
empty = [k for k in range(n_used)
         if (a[(k // COLS) * CELL_H:(k // COLS + 1) * CELL_H,
               (k % COLS) * CELL_W:(k % COLS + 1) * CELL_W] > 50).mean() < 0.02]
print('empty cells in used range:', empty if empty else 'none')

# 调试预览
Image.fromarray(sheet).resize((960, 640), Image.LANCZOS).convert('RGB').save(
    r'F:\echo-of-her\_interact_sheet_view.jpg', quality=82)
mid = frames[len(frames) // 2][y0:y1, x0:x1]
Image.fromarray(cv2.resize(mid, (360, 480), interpolation=cv2.INTER_LANCZOS4)).save(
    r'F:\echo-of-her\_interact_cell_mid.png')
print('debug previews saved')
