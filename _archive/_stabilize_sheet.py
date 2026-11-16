"""单元级时间稳定后处理: 对精灵图121个单元做时间中值(alpha+RGB), 再做噪声门限。
直接消除显示层的边缘黑白闪烁。用法: python _stabilize_sheet.py <sleepy|puzzled|jump|sway|interact> [--apply]
默认写到 *_stab.png 测试文件并输出前后指标; --apply 时覆盖原文件。"""
import sys
import numpy as np
from PIL import Image

COLS, ROWS, CELL_W, CELL_H = 16, 8, 180, 240
DST = r'F:\echo-of-her\assets\pet-actions'
GATE = 50
WINS = {'sleepy': 5, 'puzzled': 5, 'jump': 3, 'sway': 3, 'interact': 3}
NFRAMES = {'sleepy': 121, 'puzzled': 121, 'jump': 121, 'sway': 121, 'interact': 121}


def load_cells(path, n):
    sheet = np.array(Image.open(path))
    cells = []
    for k in range(n):
        r, c = divmod(k, COLS)
        cells.append(sheet[r*CELL_H:(r+1)*CELL_H, c*CELL_W:(c+1)*CELL_W])
    return sheet, np.stack(cells)


def toggle_metrics(cells, n):
    masks = cells[:, :, :, 3] > 128
    toggles = (masks[1:] != masks[:-1]).sum(axis=0)
    return int((toggles > 5).sum()), int((toggles > 10).sum()), int(toggles.max())


def stabilize_sheet(path, n, win):
    sheet, cells = load_cells(path, n)
    b5, b10, bmax = toggle_metrics(cells, n)
    arr = cells.astype(np.float32)
    half = win // 2
    stab = arr.copy()
    for t in range(n):
        a = max(0, t - half)
        b = min(n, t + half + 1)
        stab[t] = np.median(arr[a:b], axis=0)
    alpha = stab[:, :, :, 3]
    alpha[alpha < GATE] = 0
    stab = stab.astype(np.uint8)
    a5, a10, amax = toggle_metrics(stab, n)
    print(f'  toggle>5x: {b5} -> {a5}, >10x: {b10} -> {a10}, max: {bmax} -> {amax}')
    new = sheet.copy()
    for k in range(n):
        r, c = divmod(k, COLS)
        new[r*CELL_H:(r+1)*CELL_H, c*CELL_W:(c+1)*CELL_W] = stab[k]
    return new


if __name__ == '__main__':
    apply_mode = '--apply' in sys.argv
    keys = [k for k in sys.argv[1:] if not k.startswith('--')]
    if not keys:
        keys = list(WINS)
    for key in keys:
        src = f'{DST}\\pet-action-{key}.png'
        n, win = NFRAMES[key], WINS[key]
        print(f'===== {key} (win={win}) =====')
        new = stabilize_sheet(src, n, win)
        out = src if apply_mode else src.replace('.png', '_stab.png')
        Image.fromarray(new, 'RGBA').save(out, 'PNG', optimize=True)
        print(f'  saved: {out} ({len(new)} bytes array, {"APPLIED" if apply_mode else "TEST"})')
