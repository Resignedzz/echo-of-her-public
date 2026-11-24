"""将 WHITEPAPER.md 转换为排版规整的 Word 文档。"""

import re
import sys

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

BODY_CN = "宋体"
HEAD_CN = "黑体"
MONO = "Consolas"
INK = RGBColor(0x1F, 0x1F, 0x1F)
MUTED = RGBColor(0x6B, 0x6B, 0x6B)
ACCENT = RGBColor(0x8C, 0x5A, 0x3C)

INLINE = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`|\[[^\]]+\]\([^)]+\))")


def set_run(run, cn=BODY_CN, size=10.5, bold=False, italic=False,
            color=INK, mono=False):
    name = MONO if mono else cn
    run.font.name = name
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic
    run.font.color.rgb = color
    rpr = run._element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.append(fonts)
    fonts.set(qn("w:eastAsia"), cn if not mono else "宋体")
    fonts.set(qn("w:ascii"), name)
    fonts.set(qn("w:hAnsi"), name)


def add_inline(par, text, size=10.5, color=INK, base_bold=False):
    for token in INLINE.split(text):
        if not token:
            continue
        if token.startswith("**") and token.endswith("**"):
            set_run(par.add_run(token[2:-2]), size=size, bold=True, color=color)
        elif token.startswith("`") and token.endswith("`"):
            set_run(par.add_run(token[1:-1]), size=size - 0.5, color=ACCENT, mono=True)
        elif token.startswith("["):
            m = re.match(r"\[([^\]]+)\]\(([^)]+)\)", token)
            run = par.add_run(m.group(1))
            set_run(run, size=size, bold=base_bold, color=ACCENT)
            url = m.group(2)
            if url.startswith("http"):
                tail = par.add_run(f"（{url}）")
                set_run(tail, size=size - 1, color=MUTED)
        elif token.startswith("*") and token.endswith("*"):
            set_run(par.add_run(token[1:-1]), size=size, italic=True, color=color)
        else:
            set_run(par.add_run(token), size=size, bold=base_bold, color=color)


def shade(element, fill):
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    element.append(shd)


def para_shade(par, fill):
    shade(par._p.get_or_add_pPr(), fill)


def border(par, edge="bottom", size=6, color="D8CFC2"):
    ppr = par._p.get_or_add_pPr()
    pbdr = ppr.find(qn("w:pBdr"))
    if pbdr is None:
        pbdr = OxmlElement("w:pBdr")
        ppr.append(pbdr)
    el = OxmlElement(f"w:{edge}")
    el.set(qn("w:val"), "single")
    el.set(qn("w:sz"), str(size))
    el.set(qn("w:space"), "4")
    el.set(qn("w:color"), color)
    pbdr.append(el)


def add_page_number(section):
    par = section.footer.paragraphs[0]
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = par.add_run()
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), "PAGE")
    run._element.addnext(fld)
    set_run(run, size=9, color=MUTED)


def heading(doc, text, level):
    par = doc.add_paragraph(style=f"Heading {level}")
    par.paragraph_format.space_before = Pt(18 if level == 2 else 12)
    par.paragraph_format.space_after = Pt(8 if level == 2 else 6)
    par.paragraph_format.keep_with_next = True
    run = par.add_run(text)
    size = {1: 20, 2: 15.5, 3: 12.5}.get(level, 12)
    set_run(run, cn=HEAD_CN, size=size, bold=True, color=INK)
    if level == 2:
        border(par, "bottom", 6, "D8CFC2")
    return par


def add_table(doc, rows):
    header, body = rows[0], rows[1:]
    table = doc.add_table(rows=len(rows), cols=len(header))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    for r, cells in enumerate([header] + body):
        for c, text in enumerate(cells[: len(header)]):
            cell = table.cell(r, c)
            cell.paragraphs[0].text = ""
            par = cell.paragraphs[0]
            par.paragraph_format.space_before = Pt(4)
            par.paragraph_format.space_after = Pt(4)
            if r == 0:
                add_inline(par, text, size=10, base_bold=True)
                shade(cell._tc.get_or_add_tcPr(), "F1EAE0")
            else:
                add_inline(par, text, size=10)
    # 表头跨页重复
    trpr = table.rows[0]._tr.get_or_add_trPr()
    tblheader = OxmlElement("w:tblHeader")
    trpr.append(tblheader)
    # 表头与首行同页，行内不跨页
    for cell in table.rows[0].cells:
        for par in cell.paragraphs:
            par.paragraph_format.keep_with_next = True
    for row in table.rows:
        trpr = row._tr.get_or_add_trPr()
        if trpr.find(qn("w:cantSplit")) is None:
            trpr.append(OxmlElement("w:cantSplit"))
    return table


def add_code(doc, lines):
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(6)
    par.paragraph_format.space_after = Pt(10)
    par.paragraph_format.left_indent = Cm(0.3)
    par.paragraph_format.line_spacing = 1.15
    para_shade(par, "F6F2EC")
    border(par, "left", 18, "C9BBA8")
    max_len = max((len(line) for line in lines), default=0)
    size = min(9.0, 448 / (max_len * 0.72)) if max_len else 9.0
    size = max(6.5, round(size * 2) / 2)
    for i, line in enumerate(lines):
        if i:
            par.add_run().add_break()
        set_run(par.add_run(line), size=size, color=RGBColor(0x33, 0x33, 0x33), mono=True)


def convert(src, dst):
    with open(src, encoding="utf-8") as fh:
        lines = fh.read().split("\n")

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.top_margin = sec.bottom_margin = Cm(2.5)
    sec.left_margin = sec.right_margin = Cm(2.6)
    add_page_number(sec)

    normal = doc.styles["Normal"]
    normal.font.name = BODY_CN
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = INK
    normal.paragraph_format.line_spacing = 1.65
    normal.paragraph_format.space_after = Pt(8)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), BODY_CN)

    i, first_h1, body_started = 0, True, False
    while i < len(lines):
        line = lines[i].rstrip()

        if not line.strip():
            i += 1
            continue

        # 代码块
        if line.startswith("```"):
            block = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i].rstrip())
                i += 1
            i += 1
            add_code(doc, block)
            continue

        # 水平线（封面区的分隔线跳过，避免与标题描边重叠）
        if re.match(r"^---+\s*$", line):
            if body_started:
                par = doc.add_paragraph()
                par.paragraph_format.space_before = Pt(2)
                par.paragraph_format.space_after = Pt(2)
                border(par, "bottom", 8, "E2D8C9")
            i += 1
            continue

        # 表格
        if line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                raw = lines[i].strip()
                if not re.match(r"^\|[\s:\-|]+\|$", raw):
                    cells = [c.strip() for c in raw.strip("|").split("|")]
                    rows.append(cells)
                i += 1
            if rows:
                if doc.paragraphs:
                    doc.paragraphs[-1].paragraph_format.keep_with_next = True
                add_table(doc, rows)
                spacer = doc.add_paragraph()
                spacer.paragraph_format.space_after = Pt(2)
            continue

        # 标题
        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            level, text = len(m.group(1)), m.group(2).strip()
            if level == 1 and first_h1:
                first_h1 = False
                par = doc.add_paragraph()
                par.alignment = WD_ALIGN_PARAGRAPH.CENTER
                par.paragraph_format.space_before = Pt(36)
                par.paragraph_format.space_after = Pt(6)
                set_run(par.add_run(text), cn=HEAD_CN, size=24, bold=True, color=INK)
                border(par, "bottom", 12, "C9BBA8")
            else:
                heading(doc, text, min(level, 3))
            i += 1
            continue

        # 引用
        if line.startswith(">"):
            par = doc.add_paragraph()
            par.alignment = WD_ALIGN_PARAGRAPH.CENTER
            par.paragraph_format.space_before = Pt(4)
            par.paragraph_format.space_after = Pt(10)
            add_inline(par, line.lstrip("> ").strip(), size=11, color=MUTED)
            for run in par.runs:
                run.italic = True
            i += 1
            continue

        # 列表
        if re.match(r"^\s*[-*]\s+", line):
            text = re.sub(r"^\s*[-*]\s+", "", line)
            indent = len(line) - len(line.lstrip())
            par = doc.add_paragraph(style="List Bullet")
            if indent >= 2:
                par.paragraph_format.left_indent = Cm(1.4)
            par.paragraph_format.space_after = Pt(4)
            add_inline(par, text)
            i += 1
            continue

        if re.match(r"^\s*\d+\.\s+", line):
            text = re.sub(r"^\s*\d+\.\s+", "", line)
            par = doc.add_paragraph(style="List Number")
            par.paragraph_format.space_after = Pt(4)
            add_inline(par, text)
            i += 1
            continue

        # 普通段落
        par = doc.add_paragraph()
        par.paragraph_format.first_line_indent = Cm(0.74)
        add_inline(par, line)
        body_started = True
        i += 1

    doc.save(dst)
    return doc


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    document = convert(src, dst)
    print(f"paragraphs={len(document.paragraphs)} tables={len(document.tables)} -> {dst}")
