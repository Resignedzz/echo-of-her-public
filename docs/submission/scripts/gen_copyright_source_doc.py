# -*- coding: utf-8 -*-
"""只生成软著源代码文档"""
import json
from pathlib import Path
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

OUT_DIR = Path(r'e:\Trae CN\project\temp_20261115_01')
SRC_JSON = OUT_DIR / 'copyright_source_code.json'
LINES_PER_PAGE = 50

SOFTWARE_NAME = 'Echo Of Her 情感陪伴AI桌面软件'
VERSION = 'V1.0'
RIGHT_HOLDER = 'Resignedzz'
COMPLETE_DATE = '2026年11月17日'

PRIORITY = {
    # 核心后端（最优先 → 排在文档最前）
    'src/server.py': 1,
    'src/db.py': 2,
    'src/llm.py': 3,
    'src/emotion_fusion.py': 4,
    'src/tts.py': 5,
    'src/skills/skill_growth.py': 6,
    'src/chat_parser.py': 7,
    'src/preference_learner.py': 8,
    'src/learning_scheduler.py': 9,
    'src/skills/base_skill.py': 10,
    'src/skills/search_tools.py': 11,
    'src/skills/skills/researcher.py': 12,
    # Electron 主进程
    'electron-app/main.js': 20,
    'pet-standalone/main.js': 21,
    # 前端核心
    'web/scene.js': 30,
    'web/chat.js': 31,
    'web/pet.html': 32,
    'web/memory.js': 33,
    'web/llm-wizard.js': 34,
    'web/style.css': 40,
    'web/particle-character.js': 41,
    'web/mimic.js': 42,
    'web/face-mesh-blendshapes.js': 43,
    'web/skill-system.js': 44,
    'web/pet-page.js': 45,
    # 以下是"不该进前 1500 行"的小文件 / 配置 / 空 init —— 优先级设最高 998，确保排到后端之后
    '__init__.py': 998,
    'preload.js': 998,
    'start.js': 998,
    'run.bat': 998,
    'action_specs.py': 998,
    'action_learner.py': 998,
}

def setup_section(section):
    section.page_height = Cm(29.7); section.page_width = Cm(21.0)
    section.top_margin = Cm(1.2); section.bottom_margin = Cm(1.2)
    section.left_margin = Cm(1.5); section.right_margin = Cm(1.2)
    hp = section.header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    hr = hp.add_run(f'{SOFTWARE_NAME}  {VERSION}  源代码文档')
    hr.font.size = Pt(8); hr.font.name = 'Consolas'
    rPr = hr._r.get_or_add_rPr(); rFonts = rPr.find(qn('w:rFonts'))
    if rFonts is None: rFonts = OxmlElement('w:rFonts'); rPr.append(rFonts)
    rFonts.set(qn('w:eastAsia'), '宋体'); rFonts.set(qn('w:ascii'), 'Consolas')
    fp = section.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fr = fp.add_run()
    fld = OxmlElement('w:fldChar'); fld.set(qn('w:fldCharType'), 'begin'); fr._r.append(fld)
    instr = OxmlElement('w:instrText'); instr.set(qn('xml:space'), 'preserve'); instr.text = ' PAGE '; fr._r.append(instr)
    fld2 = OxmlElement('w:fldChar'); fld2.set(qn('w:fldCharType'), 'end'); fr._r.append(fld2)
    fr.font.size = Pt(9); fr.font.name = 'Consolas'

def add_code_page(doc, rows, page_label):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0); p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.0; p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    r = p.add_run(page_label)
    r.font.name = 'Consolas'; r.font.size = Pt(7); r.font.bold = True
    r.font.color.rgb = RGBColor(0x70, 0x70, 0x70)
    rPr = r._r.get_or_add_rPr(); rFonts = rPr.find(qn('w:rFonts'))
    if rFonts is None: rFonts = OxmlElement('w:rFonts'); rPr.append(rFonts)
    rFonts.set(qn('w:eastAsia'), '宋体'); rFonts.set(qn('w:ascii'), 'Consolas')
    pPr = p._p.get_or_add_pPr(); pBdr = OxmlElement('w:pBdr')
    bottom = OxmlElement('w:bottom'); bottom.set(qn('w:val'), 'single'); bottom.set(qn('w:sz'), '4')
    bottom.set(qn('w:space'), '1'); bottom.set(qn('w:color'), 'C0C0C0')
    pBdr.append(bottom); pPr.append(pBdr)
    for i, ln in enumerate(rows, 1):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(0); p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.0
        rn = p.add_run(f'{i:3d} ')
        rn.font.name = 'Consolas'; rn.font.size = Pt(8); rn.font.color.rgb = RGBColor(0xB0, 0xB0, 0xB0)
        r = p.add_run(ln)
        r.font.name = 'Consolas'; r.font.size = Pt(8)
        rPr = r._r.get_or_add_rPr(); rFonts = rPr.find(qn('w:rFonts'))
        if rFonts is None: rFonts = OxmlElement('w:rFonts'); rPr.append(rFonts)
        rFonts.set(qn('w:eastAsia'), '宋体'); rFonts.set(qn('w:ascii'), 'Consolas')

def write_batch(doc, rows, label_prefix):
    n_pages = (len(rows) + LINES_PER_PAGE - 1) // LINES_PER_PAGE
    for i in range(n_pages):
        chunk = rows[i*LINES_PER_PAGE : (i+1)*LINES_PER_PAGE]
        label = f'{label_prefix} 第 {i+1} 页  行 {i*LINES_PER_PAGE+1:4d} — {(i+1)*LINES_PER_PAGE:4d}'
        print(f'  {label}')
        add_code_page(doc, chunk, label)
        if i + 1 < n_pages:
            br_p = doc.add_paragraph()
            br_p.add_run().add_break(WD_BREAK.PAGE)

# —— 加载并排序源码 ——
print('加载源码...')
source_data = json.load(SRC_JSON.open('r', encoding='utf-8'))
def sort_key(item):
    # 统一用正斜杠，PRIORITY 字典 key 也用正斜杠
    rel = item['file'].replace('\\', '/')
    pri = PRIORITY.get(rel)
    if pri is None:
        pri = PRIORITY.get(rel.split('/')[-1], 999)
    return (pri, rel)
source_data.sort(key=sort_key)

all_rows = []
for item in source_data:
    for ln in item['lines']:
        all_rows.append(ln)
TOTAL = len(all_rows)
HALF = 1500
front, back = all_rows[:HALF], all_rows[-HALF:]
print(f'总行数 {TOTAL} → 前 {HALF} + 后 {HALF}')

print('\n前 1500 行覆盖的文件:')
c = 0
covered = set()
for item in source_data:
    for ln in item['lines']:
        if c >= HALF: break
        covered.add(item['file']); c += 1
    if c >= HALF: break
for f in covered: print(f'  {f}')

# —— 生成文档 ——
print('\n生成源代码文档...')
doc = Document()
setup_section(doc.sections[0])

p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run(f'{SOFTWARE_NAME}'); r.font.size = Pt(24); r.font.bold = True; r.font.name = '宋体'
rPr = r._r.get_or_add_rPr(); rFonts = rPr.find(qn('w:rFonts'))
if rFonts is None: rFonts = OxmlElement('w:rFonts'); rPr.append(rFonts)
rFonts.set(qn('w:eastAsia'), '黑体'); rFonts.set(qn('w:ascii'), 'Arial')
for _ in range(4): doc.add_paragraph()
p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run('计算机软件著作权登记  —  源程序代码'); r.font.size = Pt(14); r.font.name = '宋体'
for _ in range(4): doc.add_paragraph()
for line in [f'著作权人：{RIGHT_HOLDER}', f'版本号：{VERSION}', f'完成日期：{COMPLETE_DATE}']:
    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(line); r.font.size = Pt(12); r.font.name = '宋体'

doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

print('\n=== 前半部分 ===')
write_batch(doc, front, '前半部分')
print('\n=== 后半部分 ===')
write_batch(doc, back, '后半部分')

src_out = OUT_DIR / 'EchoOfHer_V1.0_软著_源代码文档.docx'
doc.save(str(src_out))
print(f'\n✅ {src_out}  ({src_out.stat().st_size/1024:.0f} KB)')
