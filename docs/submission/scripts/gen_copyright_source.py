# -*- coding: utf-8 -*-
"""软著源码文档生成器 — 只收自研代码，按版权中心要求排版"""
import os, re, sys, io
from pathlib import Path

ROOT = Path(r'F:\echo-of-her')
# 自研代码目录（绝对路径或相对 ROOT）
SELF_DIRS = [
    'src',                          # 后端 Python
    'web',                          # 前端 JS/HTML/CSS
    'electron-app',                 # Electron 壳
    'pet-standalone',               # 独立桌宠壳
    'assets',                       # VRM 动作 JSON / pet.json
    'docs',                         # 说明书素材（md，可选）
]
# 在 SELF_DIRS 内还要排除的子目录（第三方库、二进制）
NESTED_EXCLUDE = [
    'node_modules', '.git', '__pycache__', 'dist', 'build',
    '.venv', 'venv', '.trae', '.vscode', 'mediapipe', 'kalidokit',
    'vendor', 'site-packages', 'runtime',   # runtime/Python site-packages 是第三方
    'build-res',                            # 打包时拷的完整 Python
    'web/lib',                              # three-vrm 等第三方
    'web/vendor',                           # three.js 本地化副本（但可留？软著里建议排除）
    'assets/pet-actions',                   # 图片，源码文档不交
    'assets/mediapipe', 'assets/kalidokit',
    'package-lock.json', 'npm-debug.log',
    '.gitignore', '.gitattributes',
    '*.ico', '*.png', '*.jpg', '*.gif', '*.webp', '*.vrm', '*.mp4',
    '*.exe', '*.dll', '*.pyd', '*.so', '*.dylib',
    '*.db', '*.db-wal', '*.db-shm', '*.sqlite',
]
# 自研文件的扩展名
CODE_EXTS = {'.py', '.js', '.cjs', '.mjs', '.html', '.css', '.json', '.ts', '.sh', '.bat', '.yml', '.yaml', '.toml'}
# 特殊无扩展名文件
EXTRA_NAMES = {'main.js', 'preload.js', 'start.js', 'main.cjs'}

def is_excluded(rel: str) -> bool:
    low = rel.replace('\\', '/').lower()
    for exc in NESTED_EXCLUDE:
        exc_low = exc.lower()
        if exc_low.startswith('*.'):
            if low.endswith(exc_low[1:]):
                return True
        else:
            parts = low.split('/')
            if exc_low in parts:
                return True
            if exc_low in low:
                return True
    # 额外排除：打包中间产物/配置 JSON（不是源代码）
    if low.startswith('assets/actions/'): return True   # 10 个 VRM 动作 JSON，不是自研代码
    if low.startswith('electron-app/_asar'): return True # electron-builder 打包中间目录
    if low.startswith('pet-standalone/_asar'): return True
    if low.endswith('/package-lock.json'): return True
    # 测试脚本 / 调试文件 / 配置 JSON
    base = low.split('/')[-1]
    if base.startswith('_test_') or base.startswith('_cdp_') or base.startswith('_download_'):
        return True
    if base in ('package.json', 'pet.json', 'run.bat', 'rebuild.bat', 'build.bat', 'start.bat', 'start.js', 'preload.js'):
        # 这些是配置/启动脚本，不是业务代码（但保留 electron-app/main.js 和 pet-standalone/main.js）
        if base == 'package.json': return True
        if base == 'pet.json': return True
        if base in ('run.bat', 'rebuild.bat', 'build.bat'): return True
        # main.js/preload.js/start.js 在根目录的保留，但 _asar 里的已被排除
    return False

def has_keyword_hide(line: str) -> str | None:
    """过滤敏感信息，返回替换后的行或 None（整行删除）"""
    # API Key / 密钥
    masked = re.sub(r'(sk-[A-Za-z0-9]{10,}|api[_-]?key\s*[:=]\s*["\'][A-Za-z0-9_\-/]{10,}["\'])',
                    lambda m: m.group(1)[:4] + '****', line, flags=re.IGNORECASE)
    # 密码字段
    masked = re.sub(r'(password\s*[:=]\s*["\'][^"\']+["\'])', lambda m: m.group(1).split(':')[0].split('=')[0] + ': "****"', masked, flags=re.IGNORECASE)
    return masked

def collect() -> list[tuple[str, list[str]]]:
    files = []
    for d in SELF_DIRS:
        p = ROOT / d
        if not p.exists():
            continue
        for f in p.rglob('*'):
            if not f.is_file():
                continue
            rel = f.relative_to(ROOT).as_posix().replace('/', '\\')
            if is_excluded(rel):
                continue
            ext = f.suffix.lower()
            name = f.name
            if ext in CODE_EXTS or name in EXTRA_NAMES:
                files.append(f)
    # 去重 + 按相对路径排序
    seen = set()
    uniq = []
    for f in sorted(files, key=lambda x: str(x.relative_to(ROOT))):
        key = str(f.relative_to(ROOT))
        if key not in seen:
            seen.add(key)
            uniq.append(f)
    return uniq

def read_code(f: Path) -> list[str]:
    """读代码行，过滤空行/注释？不，软著要求完整保留，但脱敏"""
    try:
        raw = f.read_text(encoding='utf-8', errors='ignore')
    except Exception:
        return []
    lines = []
    for line in raw.split('\n'):
        # 空行保留（软著要求代码结构完整）
        masked = has_keyword_hide(line)
        if masked is not None:
            lines.append(masked)
    return lines

def main():
    print('=== 收集自研代码 ===')
    files = collect()
    print(f'自研文件数: {len(files)}')

    all_lines = []  # [(filename, line), ...]
    total = 0
    for f in files:
        rel = str(f.relative_to(ROOT))
        lines = read_code(f)
        total += len(lines)
        if lines:
            all_lines.append((rel, lines))

    print(f'总代码行数: {total}')

    # 按文件类型统计
    type_cnt = {}
    for rel, _ in all_lines:
        ext = os.path.splitext(rel)[1].lower() or '(无)'
        type_cnt[ext] = type_cnt.get(ext, 0) + 1
    print('按类型:', type_cnt)

    # 前 20 最大文件
    big = sorted(all_lines, key=lambda x: len(x[1]), reverse=True)[:20]
    print('\n=== Top 20 自研文件 ===')
    for rel, lines in big:
        print(f'  {rel:55s} {len(lines):6d} 行')

    # 保存清单和行数给后续生成脚本用
    out = Path(r'e:\Trae CN\project\temp_20261115_01\copyright_source_list.txt')
    out.write_text(f'{total}\n' + '\n'.join(f'{len(lines)}\t{rel}' for rel, lines in all_lines), encoding='utf-8')
    print(f'\n清单已保存到 {out}')

    # 同时保存完整代码（json 格式，方便 python-docx 脚本用）
    import json
    out2 = Path(r'e:\Trae CN\project\temp_20261115_01\copyright_source_code.json')
    json.dump([{'file': rel, 'lines': lines} for rel, lines in all_lines], out2.open('w', encoding='utf-8'), ensure_ascii=False)
    print(f'完整代码已保存到 {out2} ({out2.stat().st_size/1024:.0f} KB)')

if __name__ == '__main__':
    main()
