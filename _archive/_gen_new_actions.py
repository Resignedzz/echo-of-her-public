"""v4: 时间中值投票修复头发黑白闪烁。

用法: python _gen_new_actions_v4.py <sleepy|puzzled|jump|sway|all>
流程: 采样121帧 -> 逐帧u2net掩膜 -> 时间中值投票(窗口多数表决, 对称消除单帧噪点进出)
-> 组件过滤(主组件+发丝保留) -> 阴影/腿缝清除 -> 精灵图。
"""
import sys
import cv2
import os
import numpy as np
from PIL import Image
from scipy import ndimage
import onnxruntime as ort

SRC_DIR = r'C:\Users\ASUS\Desktop\小左\动态动作'
DST_DIR = r'F:\echo-of-her\assets\pet-actions'
PREVIEW_DIR = r'C:\Users\ASUS\AppData\Roaming\TRAE SOLO CN\ModularData\ai-agent\work-mode-projects\6a8800f45433581d81e5710e'
MODEL = os.path.join(os.path.expanduser('~'), '.u2net', 'u2netp.onnx')

VIDEOS = {
    'sleepy': dict(src='2b1fc6a3414498904ffcbdec0a02fcd2.mp4', dst='pet-action-sleepy.png', foot_y0=896, win=5),
    'puzzled': dict(src='339be3dd3197e36e3ead382fdf969877.mp4', dst='pet-action-puzzled.png', foot_y0=911, win=5),
    'jump': dict(src='57f21dc2338d87964d7afe350403b315.mp4', dst='pet-action-jump.png', foot_y0=868, win=3),
    'sway': dict(src='5c400cc1f15b1a5b45f5d8f1edc49502.mp4', dst='pet-action-sway.png', foot_y0=908, win=3),
}

COLS, ROWS = 16, 8
CELL_W, CELL_H = 180, 240
SAMPLE_EVERY = 2
MAX_HOLE_AREA = 1500
MIN_COMP_AREA = 800
WISP_MIN = 40
CORRIDOR_H = 230
CORRIDOR_PAD = 16
MAX_GAP_W = 140
DIM_MAX = 150
BRIGHT_MIN = 185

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


def raw_mask(rgb):
    prob = seg_prob(rgb)
    mask = prob > 0.45
    lbl_bg, n_bg = ndimage.label(~mask)
    if n_bg:
        border = set(np.unique(np.concatenate(
            [lbl_bg[0, :], lbl_bg[-1, :], lbl_bg[:, 0], lbl_bg[:, -1]]))) - {0}
        sizes = ndimage.sum(np.ones(lbl_bg.shape), lbl_bg, range(1, n_bg + 1))
        for k in range(1, n_bg + 1):
            if k not in border and sizes[k - 1] <= MAX_HOLE_AREA:
                mask[lbl_bg == k] = True
    return mask


def stabilize(masks, win):
    """时间中值投票: 窗口内多数帧为前景才保留, 对称消除单帧噪点进出。"""
    n = len(masks)
    stack = np.stack(masks)
    half = win // 2
    out = []
    changed = 0
    for t in range(n):
        a = max(0, t - half)
        b = min(n, t + half + 1)
        votes = stack[a:b].sum(axis=0)
        need = (b - a) // 2 + 1
        m = votes >= need
        changed += int((m ^ masks[t]).sum())
        out.append(m)
    print(f'  stabilize: {changed} px changed across {n} frames ({changed / n:.0f}/frame)')
    return out


def refine(rgb, mask, foot_y0):
    """组件过滤(保留主组件+地板线以上发丝) -> 阴影清除 -> 腿缝清除, 返回RGBA。"""
    mx = rgb.max(axis=2)
    bright_body = mask & (mx >= BRIGHT_MIN)
    rows_bb = np.where(bright_body.any(axis=1))[0]
    y_feet = int(rows_bb.max()) if len(rows_bb) else foot_y0

    lbl, n = ndimage.label(mask)
    if n:
        counts = ndimage.sum(mask, lbl, range(1, n + 1))
        keep = np.zeros(n + 1, dtype=bool)
        hair_top = y_feet - CORRIDOR_H - 40
        for k in range(1, n + 1):
            if counts[k - 1] >= MIN_COMP_AREA:
                keep[k] = True
            elif counts[k - 1] >= WISP_MIN:
                ys, _ = np.where(lbl == k)
                if ys.min() < hair_top:
                    keep[k] = True
        fg = keep[lbl]
    else:
        fg = mask
    if not fg.any():
        return np.zeros((rgb.shape[0], rgb.shape[1], 4), dtype=np.uint8)

    shadow = fg & (mx < DIM_MAX)
    shadow[:foot_y0, :] = False
    fg &= ~shadow
    if not fg.any():
        return np.zeros((rgb.shape[0], rgb.shape[1], 4), dtype=np.uint8)

    bright_body = fg & (mx >= BRIGHT_MIN)
    rows_bb = np.where(bright_body.any(axis=1))[0]
    if len(rows_bb):
        y1 = rows_bb.max()
        cy0, cy1 = max(0, y1 - CORRIDOR_H), max(0, y1 - CORRIDOR_PAD)
        for y in range(cy0, cy1):
            idx = np.where((mx[y] > 90) & fg[y])[0]
            if len(idx) < 2:
                continue
            runs = np.split(idx, np.where(np.diff(idx) > 3)[0] + 1)
            for a_run, b_run in zip(runs[:-1], runs[1:]):
                li, ri = a_run[-1], b_run[0]
                if 1 <= ri - li <= MAX_GAP_W:
                    fg[y, li + 1:ri] &= ~(mx[y, li + 1:ri] < DIM_MAX)
    if not fg.any():
        return np.zeros((rgb.shape[0], rgb.shape[1], 4), dtype=np.uint8)

    alpha = np.zeros(rgb.shape[:2], dtype=np.uint8)
    alpha[fg] = 255
    return np.dstack([rgb.astype(np.uint8), alpha])


def main(key):
    cfg = VIDEOS[key]
    src = os.path.join(SRC_DIR, cfg['src'])
    dst = os.path.join(DST_DIR, cfg['dst'])

    cap = cv2.VideoCapture(src)
    raw_masks = []
    i = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if i % SAMPLE_EVERY == 0:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            raw_masks.append(raw_mask(rgb))
            if len(raw_masks) % 40 == 0:
                print(f'  {len(raw_masks)} frames...')
        i += 1
    cap.release()
    print(f'[{key}] sampled {len(raw_masks)} / {i} frames')

    H, W = raw_masks[0].shape
    y_lo, y_hi, x_lo, x_hi = H, 0, W, 0
    for m in raw_masks:
        lbl, n = ndimage.label(m)
        if not n:
            continue
        counts = ndimage.sum(m, lbl, range(1, n + 1))
        big = np.zeros(n + 1, dtype=bool)
        big[1:] = counts >= MIN_COMP_AREA
        if not big.any():
            continue
        yy, xx = np.where(big[lbl])
        y_lo, y_hi = min(y_lo, yy.min()), max(y_hi, yy.max())
        x_lo, x_hi = min(x_lo, xx.min()), max(x_hi, xx.max())
    pad = 40
    x0, x1 = max(0, x_lo - pad), min(W, x_hi + 1 + pad)
    y0, y1 = max(0, y_lo - pad), min(H, y_hi + 1 + pad)
    print(f'[{key}] proc window x{x0}-{x1} y{y0}-{y1}')

    masks = [m[y0:y1, x0:x1] for m in raw_masks]
    del raw_masks
    masks = stabilize(masks, cfg['win'])
    foot_local = max(0, cfg['foot_y0'] - y0)

    cap = cv2.VideoCapture(src)
    frames = []
    i = 0
    t = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if i % SAMPLE_EVERY == 0:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)[y0:y1, x0:x1]
            frames.append(refine(rgb, masks[t], foot_local))
            t += 1
        i += 1
    cap.release()
    print(f'[{key}] refined {len(frames)} frames')

    Hp, Wp = frames[0].shape[:2]
    y_lo, y_hi, x_lo, x_hi = Hp, 0, Wp, 0
    for rgba in frames:
        a = rgba[:, :, 3]
        m = a > 25
        if m.any():
            yy, xx = np.where(m)
            y_lo, y_hi = min(y_lo, yy.min()), max(y_hi, yy.max())
            x_lo, x_hi = min(x_lo, xx.min()), max(x_hi, xx.max())
    pad = 8
    cx0, cx1 = max(0, x_lo - pad), min(Wp, x_hi + 1 + pad)
    cy0, cy1 = max(0, y_lo - pad), min(Hp, y_hi + 1 + pad)
    cw, chh = cx1 - cx0, cy1 - cy0
    edge_top = max(int(f[cy0, :, 3].max()) for f in frames)
    edge_btm = max(int(f[cy1 - 1, :, 3].max()) for f in frames)
    print(f'[{key}] bbox x{cx0}-{cx1} y{cy0}-{cy1} ({cw}x{chh}), window-edge alpha top={edge_top} btm={edge_btm}')

    scale = min(CELL_W / cw, CELL_H / chh)
    dw, dh = max(1, round(cw * scale)), max(1, round(chh * scale))
    ox, oy = (CELL_W - dw) // 2, CELL_H - dh
    print(f'[{key}] cell fit {dw}x{dh} at ({ox},{oy})')

    sheet = np.zeros((ROWS * CELL_H, COLS * CELL_W, 4), dtype=np.uint8)
    for idx, rgba in enumerate(frames):
        crop = rgba[cy0:cy1, cx0:cx1]
        fitted = cv2.resize(crop, (dw, dh), interpolation=cv2.INTER_AREA)
        cell = np.zeros((CELL_H, CELL_W, 4), dtype=np.uint8)
        cell[oy:oy + dh, ox:ox + dw] = fitted
        r, c = divmod(idx, COLS)
        sheet[r * CELL_H:(r + 1) * CELL_H, c * CELL_W:(c + 1) * CELL_W] = cell

    # 单元级时间稳定: 中值投票alpha+RGB消除边缘黑白闪烁, 噪声门限去除微弱斑点
    cells = np.stack([sheet[(k // COLS) * CELL_H:(k // COLS + 1) * CELL_H,
                            (k % COLS) * CELL_W:(k % COLS + 1) * CELL_W]
                      for k in range(len(frames))]).astype(np.float32)
    half = 1
    for t in range(len(frames)):
        a = max(0, t - half)
        b = min(len(frames), t + half + 1)
        cells[t] = np.median(cells[a:b], axis=0)
    alpha = cells[:, :, :, 3]
    alpha[alpha < 50] = 0
    cells = cells.astype(np.uint8)
    for k in range(len(frames)):
        r, c = divmod(k, COLS)
        sheet[r * CELL_H:(r + 1) * CELL_H, c * CELL_W:(c + 1) * CELL_W] = cells[k]

    Image.fromarray(sheet, 'RGBA').save(dst, 'PNG', optimize=True)
    print(f'[{key}] saved: {dst} ({os.path.getsize(dst) / 1024:.0f}KB)')

    a = sheet[:, :, 3]
    n_used = len(frames)
    empty = [k for k in range(n_used)
             if (a[(k // COLS) * CELL_H:(k // COLS + 1) * CELL_H,
                   (k % COLS) * CELL_W:(k % COLS + 1) * CELL_W] > 50).mean() < 0.02]
    print(f'[{key}] empty cells: {empty if empty else "none"}')

    mid = frames[len(frames) // 2]
    r, c = divmod(len(frames) // 2, COLS)
    Image.fromarray(sheet[r * CELL_H:(r + 1) * CELL_H, c * CELL_W:(c + 1) * CELL_W]).resize(
        (360, 480)).save(os.path.join(PREVIEW_DIR, f'_view_{key}.png'))
    print(f'[{key}] preview: _view_{key}.png')


if __name__ == '__main__':
    keys = sys.argv[1:]
    if keys == ['all'] or not keys:
        keys = list(VIDEOS)
    for k in keys:
        main(k)
