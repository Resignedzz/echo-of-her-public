"""从 开心.mp4 重新生成精灵图：全部帧 @ 24fps，u2net 抠黑背景+去水印，16x8 网格 180x240 格。"""
import cv2
import os
import numpy as np
from PIL import Image
from scipy import ndimage
import onnxruntime as ort

SRC = r'C:\Users\ASUS\Desktop\小左\动态动作\开心.mp4'
DST = r'F:\echo-of-her\assets\pet-actions\pet-action-happy.png'
MODEL = os.path.join(os.path.expanduser('~'), '.u2net', 'u2netp.onnx')

COLS, ROWS = 16, 8
CELL_W, CELL_H = 180, 240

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
    fg = ndimage.binary_fill_holes(prob > 0.45)
    lbl, n = ndimage.label(fg)
    if n > 1:
        counts = ndimage.sum(fg, lbl, range(1, n + 1))
        fg = ndimage.binary_fill_holes(lbl == (np.argmax(counts) + 1))
    if not fg.any():
        return np.zeros((rgb.shape[0], rgb.shape[1], 4), dtype=np.uint8)

    alpha = np.clip(prob * 255 * 1.25, 0, 255)
    alpha[~fg] = 0
    alpha[prob > 0.8] = 255

    af = alpha.astype(np.float32) / 255.0
    band = (alpha > 25) & (alpha < 250)
    rgbf = rgb.astype(np.float32)
    if band.any():
        rgbf[band] = np.clip(rgbf[band] / np.maximum(af[band], 0.15)[..., None], 0, 255)
    rgbf[alpha < 10] = 0
    return np.dstack([rgbf.astype(np.uint8), alpha.astype(np.uint8)])


cap = cv2.VideoCapture(SRC)
sheet = np.zeros((ROWS * CELL_H, COLS * CELL_W, 4), dtype=np.uint8)
first_rgba = None
idx = 0
while True:
    ok, frame = cap.read()
    if not ok:
        break
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    rgba = extract(rgb)
    if first_rgba is None:
        first_rgba = rgba
    cell = cv2.resize(rgba, (CELL_W, CELL_H), interpolation=cv2.INTER_AREA)
    r, c = divmod(idx, COLS)
    sheet[r * CELL_H:(r + 1) * CELL_H, c * CELL_W:(c + 1) * CELL_W] = cell
    idx += 1
    if idx % 20 == 0:
        print(f'  {idx} frames...')
cap.release()
print(f'total frames: {idx}')

# 水印检查：首帧左上角水印区域应全透明
wm = first_rgba[:80, :260, 3]
print(f'watermark region max alpha: {wm.max()} (应 < 30)')

Image.fromarray(sheet, 'RGBA').save(DST, 'PNG', optimize=True)
print(f'saved: {DST} ({os.path.getsize(DST) / 1024:.0f}KB)')

# 空格子检查（已用范围内）
a = sheet[:, :, 3]
empty = [i for i in range(idx)
         if (a[(i // COLS) * CELL_H:(i // COLS + 1) * CELL_H,
               (i % COLS) * CELL_W:(i % COLS + 1) * CELL_W] > 50).mean() < 0.02]
print('empty cells in used range:', empty if empty else 'none')

# 调试预览
Image.fromarray(sheet).resize((960, 640), Image.LANCZOS).convert('RGB').save(
    r'F:\echo-of-her\_happy_sheet_view.jpg', quality=82)
cv2.resize(sheet[3 * CELL_H:4 * CELL_H, 9 * CELL_W:10 * CELL_W], (360, 480),
           interpolation=cv2.INTER_CUBIC).astype(np.uint8)
Image.fromarray(sheet[3 * CELL_H:4 * CELL_H, 9 * CELL_W:10 * CELL_W]).resize(
    (360, 480), Image.LANCZOS).save(r'F:\echo-of-her\_happy_cell57.png')
print('debug previews saved')
