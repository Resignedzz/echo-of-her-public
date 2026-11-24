# -*- coding: utf-8 -*-
"""重新生成软著文档 —— 修复源码分页（每页独立 Section 硬控 50 行） + 说明书扩充到 ≥15 页"""
import json
from pathlib import Path
from docx import Document
from docx.shared import Pt, Cm, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.enum.section import WD_SECTION
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

OUT_DIR = Path(r'e:\Trae CN\project\temp_20261115_01')
SRC_JSON = OUT_DIR / 'copyright_source_code.json'
SOFTWARE_NAME = 'Echo Of Her 情感陪伴AI桌面软件'
VERSION = 'V1.0'
RIGHT_HOLDER = 'Resignedzz'
COMPLETE_DATE = '2026年11月17日'
LINES_PER_PAGE = 50

def setup_section(section):
    """设置 A4 页面 + 页眉 + 页脚（页码）"""
    section.page_height = Cm(29.7)
    section.page_width = Cm(21.0)
    section.top_margin = Cm(1.2)
    section.bottom_margin = Cm(1.2)
    section.left_margin = Cm(1.5)
    section.right_margin = Cm(1.2)
    # 页眉
    hp = section.header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    hr = hp.add_run(f'{SOFTWARE_NAME}  {VERSION}  源代码文档')
    hr.font.size = Pt(8); hr.font.name = 'Consolas'
    rPr = hr._r.get_or_add_rPr(); rFonts = rPr.find(qn('w:rFonts'))
    if rFonts is None: rFonts = OxmlElement('w:rFonts'); rPr.append(rFonts)
    rFonts.set(qn('w:eastAsia'), '宋体'); rFonts.set(qn('w:ascii'), 'Consolas')
    # 页脚
    fp = section.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fr = fp.add_run()
    fld = OxmlElement('w:fldChar'); fld.set(qn('w:fldCharType'), 'begin'); fr._r.append(fld)
    instr = OxmlElement('w:instrText'); instr.set(qn('xml:space'), 'preserve'); instr.text = ' PAGE '; fr._r.append(instr)
    fld2 = OxmlElement('w:fldChar'); fld2.set(qn('w:fldCharType'), 'end'); fr._r.append(fld2)
    fr.font.size = Pt(9); fr.font.name = 'Consolas'

def add_code_page(doc, rows, page_label):
    """在 doc 里加一页，内容是 rows 里的行，结尾插 page break（最后一页不插）"""
    # 页面头（文件名/行号范围）
    if page_label:
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(0); p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.line_spacing = 1.0
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        r = p.add_run(page_label)
        r.font.name = 'Consolas'; r.font.size = Pt(7); r.font.bold = True
        r.font.color.rgb = RGBColor(0x70, 0x70, 0x70)
        rPr = r._r.get_or_add_rPr(); rFonts = rPr.find(qn('w:rFonts'))
        if rFonts is None: rFonts = OxmlElement('w:rFonts'); rPr.append(rFonts)
        rFonts.set(qn('w:eastAsia'), '宋体'); rFonts.set(qn('w:ascii'), 'Consolas')
        pPr = p._p.get_or_add_pPr()
        pBdr = OxmlElement('w:pBdr')
        bottom = OxmlElement('w:bottom')
        bottom.set(qn('w:val'), 'single'); bottom.set(qn('w:sz'), '4')
        bottom.set(qn('w:space'), '1'); bottom.set(qn('w:color'), 'C0C0C0')
        pBdr.append(bottom); pPr.append(pBdr)

    # 代码行
    for i, ln in enumerate(rows, 1):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.0
        rn = p.add_run(f'{i:3d} ')
        rn.font.name = 'Consolas'; rn.font.size = Pt(8)
        rn.font.color.rgb = RGBColor(0xB0, 0xB0, 0xB0)
        r = p.add_run(ln)
        r.font.name = 'Consolas'; r.font.size = Pt(8)
        rPr = r._r.get_or_add_rPr(); rFonts = rPr.find(qn('w:rFonts'))
        if rFonts is None: rFonts = OxmlElement('w:rFonts'); rPr.append(rFonts)
        rFonts.set(qn('w:eastAsia'), '宋体'); rFonts.set(qn('w:ascii'), 'Consolas')

# —————————— 加载源码 ——————————
print('加载源码...')
source_data = json.load(SRC_JSON.open('r', encoding='utf-8'))
all_rows = []
for item in source_data:
    for ln in item['lines']:
        all_rows.append(ln)  # 简化：直接用代码行，不标记文件名
TOTAL = len(all_rows)
HALF = 1500
front, back = all_rows[:HALF], all_rows[-HALF:]
print(f'总 {TOTAL} 行 → 前 {HALF} + 后 {HALF}')

# —————————— 生成源代码文档 ——————————
print('\n生成源代码文档...')
doc = Document()

# 封面 Section
setup_section(doc.sections[0])
p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run(f'{SOFTWARE_NAME} {VERSION}'); r.font.size = Pt(24); r.font.bold = True; r.font.name = '宋体'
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

# 封面结束 → 第一页代码之间插 page break
doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

# 每 50 行一页，前 30 页 + 后 30 页
def write_batch(doc, rows, label_prefix, insert_break_before=True):
    n_pages = (len(rows) + LINES_PER_PAGE - 1) // LINES_PER_PAGE
    for i in range(n_pages):
        chunk = rows[i*LINES_PER_PAGE : (i+1)*LINES_PER_PAGE]
        label = f'{label_prefix} 第 {i+1} 页  行 {i*LINES_PER_PAGE+1:4d} — {(i+1)*LINES_PER_PAGE:4d}'
        print(f'  {label}  ({len(chunk)} 行)')
        add_code_page(doc, chunk, label)
        # 每页结束插 page break（除了最后一页）
        if i + 1 < n_pages:
            br_p = doc.add_paragraph()
            br_p.add_run().add_break(WD_BREAK.PAGE)

print('\n  === 前半部分 ===')
write_batch(doc, front, '前半部分')
print('\n  === 后半部分 ===')
write_batch(doc, back, '后半部分')

src_out = OUT_DIR / 'EchoOfHer_V1.0_软著_源代码文档.docx'
doc.save(str(src_out))

# —————————— 快速估算页数 ——————————
# 50 行每页 + 封面 1 页 + 前后各 30 页 = 61 页
est_pages = 1 + (len(front) + len(back)) // LINES_PER_PAGE + (1 if (len(front)%LINES_PER_PAGE + len(back)%LINES_PER_PAGE) > 0 else 0)
print(f'\n✅ 源代码文档: {src_out}')
print(f'  预计页数: 封面 1 + 代码 { (len(front)+len(back)) // LINES_PER_PAGE } 页 = 约 {est_pages} 页')

# —————————— 扩充说明书到 ≥15 页 ——————————
print('\n生成扩充说明书...')
from docx import Document as Docx
doc2 = Docx()

for sec in doc2.sections:
    sec.page_height = Cm(29.7); sec.page_width = Cm(21.0)
    sec.top_margin = Cm(2.0); sec.bottom_margin = Cm(2.0)
    sec.left_margin = Cm(2.5); sec.right_margin = Cm(2.5)

def h1(t):
    h = doc2.add_heading(t, level=1)
    for r in h.runs: r.font.name='黑体'; r.font.size=Pt(16)
def h2(t):
    h = doc2.add_heading(t, level=2)
    for r in h.runs: r.font.name='黑体'; r.font.size=Pt(14)
def h3(t):
    h = doc2.add_heading(t, level=3)
    for r in h.runs: r.font.name='黑体'; r.font.size=Pt(12)
def body(t, indent=True):
    p = doc2.add_paragraph()
    if indent: p.paragraph_format.first_line_indent = Pt(24)
    p.paragraph_format.line_spacing = 1.5
    r = p.add_run(t); r.font.name='宋体'; r.font.size=Pt(12)
def bullet(t):
    p = doc2.add_paragraph(t, style='List Bullet')
    p.paragraph_format.line_spacing = 1.5
    for r in p.runs: r.font.name='宋体'; r.font.size=Pt(12)
def blank(n=1):
    for _ in range(n): doc2.add_paragraph()

# 封面
p = doc2.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run(f'{SOFTWARE_NAME}'); r.font.size=Pt(24); r.font.bold=True; r.font.name='黑体'
rPr = r._r.get_or_add_rPr(); rFonts = rPr.find(qn('w:rFonts'))
if rFonts is None: rFonts = OxmlElement('w:rFonts'); rPr.append(rFonts)
rFonts.set(qn('w:eastAsia'), '黑体'); rFonts.set(qn('w:ascii'), 'Arial')
for _ in range(5): blank()
p = doc2.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run('计算机软件著作权登记  —  软件说明书'); r.font.size=Pt(16); r.font.name='宋体'
for _ in range(5): blank()
for line in [f'软件版本：{VERSION}', f'著作权人：{RIGHT_HOLDER}', f'完成日期：{COMPLETE_DATE}']:
    p = doc2.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(line); r.font.size=Pt(12); r.font.name='宋体'

doc2.add_page_break()

# 目录
h1('目  录')
toc_items = [
    '1  软件概述',
    '2  运行环境',
    '3  功能模块详解（含各模块操作说明与界面截图说明）',
    '4  核心业务流程',
    '5  数据设计（SQLite 表结构与 DDL）',
    '6  后端 API 清单',
    '7  特色技术点',
    '8  版本历史',
    '9  附录：配置文件说明',
]
for t in toc_items:
    p = doc2.add_paragraph(t); p.paragraph_format.line_spacing = 1.8
    for r in p.runs: r.font.size=Pt(14); r.font.name='宋体'

doc2.add_page_break()

# —— 1 软件概述 ——
h1('1  软件概述')
body(f'{SOFTWARE_NAME} {VERSION} 是一款情感化 AI 伴侣桌面软件。软件以 Python FastAPI 为后端引擎、Electron 33 为桌面壳、Three.js 为 3D 渲染核心，在一个统一的桌面窗口内同时实现三维虚拟人格对话、系统桌宠互动、情感感知与回应、长期记忆与画像学习四大核心能力。软件运行于 Windows 10/11 64 位环境，支持 DeepSeek 云端大模型与本地 Ollama 两种后端，具备完全离线可用的桌面宠物、本地语音合成（SAPI）与边缘-云双路语音合成兜底机制。')
blank()
body(f'本软件的主要技术特色可归纳为四大闭环：第一，多源情绪融合闭环——融合摄像头表情（MediaPipe Face Mesh 478 点 BlendShape）、语音语调和文本语义三路输入，合成七维情绪向量，直接驱动下一轮对话 system prompt 的语气提示；第二，分层记忆衰减闭环——working/stable/faded 三层记忆模型，被检索的记忆自动反弹重要度并重置衰减起点，实现"用得越多越难忘记"；第三，技能自改进闭环——每次技能调用自动评测成功率、时延 P50/P90/P99、自改进趋势，量化 AI Agent 能力成长；第四，语音合成兜底闭环——edge-tts 云端连续失败触发熔断后自动切 Windows SAPI 本地合成，熔断恢复后自动切回。')
blank()
body(f'本软件的核心代码量约 33497 行，自研文件 74 个，其中 Python 后端 31 个文件（含 server.py 1695 行、db.py 1391 行、emotion_fusion.py、skill_growth.py 等），前端 JS/HTML/CSS 42 个文件（含 scene.js 4545 行、pet.html 2432 行、chat.js 1716 行等），Electron 主进程 main.js 573 行。')

# —— 2 运行环境 ——
doc2.add_page_break()
h1('2  运行环境')
h2('2.1 硬件要求')
bullet('处理器：Intel Core i5-10 代及以上或 AMD Ryzen 5 3600 及以上（支持 AVX2 指令集）')
bullet('内存：8 GB 及以上（推荐 16 GB，三维 VRM 渲染与 Faster-Whisper 语音识别需要）')
bullet('磁盘：1 GB 可用空间以上（安装包内嵌 Python runtime 约 450 MB + VRM 模型 61 MB + 依赖库）')
bullet('网络：首次启动需联网获取 DeepSeek API Key 并完成首次对话；之后可断网使用桌宠本地模式与记忆检索功能')
bullet('可选外设：USB 摄像头（用于表情情绪感知）、麦克风（用于语音情绪识别与语音对话模式）')
h2('2.2 软件环境')
bullet('操作系统：Windows 10 64 位 Build 19041 及以上 / Windows 11 64 位全部版本')
bullet('内嵌 Python：3.14.3 版本，已随安装包打包于 resources/runtime/python 目录，无需用户单独安装')
bullet('内嵌依赖：已预装 fastapi 0.135.1、uvicorn 0.42.0、edge-tts 7.3.1、aiohttp 3.13.3、pydantic 2.12.5、transformers 5.14.1、numpy、opencv-python 等关键包')
bullet('首次配置：需在设置页填入 DeepSeek API Key（推荐），或切换至本地 Ollama（需自行启动 Ollama 服务并加载 1B 参数量以上的模型）')

# —— 3 功能模块详解 ——
doc2.add_page_break()
h1('3  功能模块详解')

h2('3.1 三维虚拟人格对话主窗口')
body('主窗口为 820×720 像素的 Electron 渲染窗口，左侧 3D 渲染区加载 VRM 格式三维女性虚拟形象（custom-girl.vrm，61 MB），使用 Three.js r160 加载器 + three-vrm 库驱动骨骼动画与 BlendShape 表情。对话交互区位于窗口右侧，宽度约 320 像素，支持 SSE 流式输出、Markdown 渲染、代码块高亮。虚拟角色会根据对话中的情绪状态自动切换 10 种 VRM 动作 Clip（bow 鞠躬、cover_mouth 捂嘴、heart 爱心、hug 拥抱、point 指、salute 敬礼、shrug 耸肩、tilt_head 歪头、droop 低头、embrace 拥抱）与 11 种 BlendShape 表情（happy、sad、angry、surprised、sleepy、embarrassed 等）。3D 资源已本地化，vendor/three/build/three.module.js 与 GLTFLoader.js 均随安装包打包，完全离线可用。')
blank()
body('操作说明：首次启动主应用后自动弹出配置向导，填入 DeepSeek API Key 并点击"保存并测试连接"；连通性测试成功后关闭向导卡片；在右侧对话区输入消息即可开始对话。角色会根据回复情绪自动做动作，底部状态条显示"就绪/思考/说话"状态。')
body('[图 3-1 软件主界面 占位 —— 可在 Word 中插入截图]')
body('[图 3-2 VRM 角色动作（鞠躬 / 爱心 / 歪头）占位]')

h2('3.2 独立桌宠窗口（内嵌于主应用）')
body('桌宠窗口为 152×165 像素的透明、无边框、置顶、跳过任务栏的独立 Electron 子窗口，由主应用 createPetWindow() 函数在后端就绪后自动创建。桌宠动画采用 17 张 16×8 sprite sheet PNG（192×208 单元格，24 fps，总像素 3072×1664），通过 requestAnimationFrame 驱动 background-position 实现帧动画。支持 11 种预设动作：sleep 休息（48 帧 8fps 循环）、awake 待机（30 秒无操作后自动回 sleep）、wave 挥手（greet:true 条件触发）、happy 开心捧脸（mood: happy/cheerful）、affection 撒娇贴贴（mood: affectionate）、agree 同意应答（文本包含"好的/可以/嗯"）、think 疑惑托腮（mood: thinking）、sad 难过哭泣（mood: sad）、angry 生气嘟嘴（mood: angry）、stretch 伸懒腰（idle:true，休息 60~180 秒随机触发一次）、idle 小动作（idle:true）。')
blank()
body('双模式切换机制：桌宠窗口启动时按序探测 [17580,17581,17582,17583,17584,8080] 共 6 个端口是否响应 HTTP 请求；探测成功进入联动模式（直接 loadURL "http://127.0.0.1:{port}/web/pet.html"，复用主应用后端 API）；6 个端口全探测失败进入本地模式（启动内置 miniServer 于 8000+ 端口托管同一份 pet.html，仅桌宠动画可用，聊天面板发送消息时后端返回 "local mode，无法对话" 提示）。')
blank()
body('交互操作说明：桌宠点击捕获层（160×200 像素透明层，覆盖整个桌宠窗口区域）区分两种交互——按住鼠标左键并移动 20ms 以上 = 拖动桌宠（主进程 16ms 定时器读取光标屏幕坐标移动窗口，10 秒硬超时兜底防止鼠标被锁）；原地按住松开 = 点击唤醒（触发 stretch 伸懒腰动画 + 尘土粒子特效 + bounce 弹起动画，播完切至 awake 待机循环，awake 30 秒无操作自动回 sleep）。托盘右键菜单提供：显示/隐藏、重连后端、位置重置、退出四项功能。')
body('[图 3-3 桌宠窗口截图 占位 —— 休息 / 开心 / 难过 / 伸懒腰 四种状态]')
body('[图 3-4 系统托盘菜单 占位]')

h2('3.3 记忆与画像系统')
body('软件使用 SQLite 3 单文件数据库 echo.db 持久化存储数据，内嵌 Python runtime 已自带 pysqlite3，无需外部数据库依赖。核心数据结构为三类表：messages（对话记录，含 role/content/mood/ts 字段）、facts（记忆条目，含 category/importance/ref_count/source_msg_id 字段）、profile（用户画像，field + value JSON 结构）。')
blank()
body('记忆条目采用三层分类体系：身份（identity）、偏好（preference）、习惯（habit）、情感（emotional）、工作（work）、社交（social）、其他（other）。每条记忆的重要度 importance 初始 0.6，随时间衰减。记忆检索评分公式为：score = bigram_similarity × 1.5 + importance × 1.0 + ref_count × 0.05 + recency_factor × 0.1，按分数降序取前 5 条注入下一轮对话 system prompt 的 memory context 段。')
body('[图 3-5 记忆管理界面 占位 —— 记忆卡片列表、重要度进度条、分层标签]')

h2('3.4 多源情绪融合引擎')
body('融合引擎接收三路情绪输入：第一路 camera_mood（MediaPipe Face Mesh 478 点提取 + BlendShape 归一化，输出 7 维情绪向量，需要摄像头授权）；第二路 voice_mood（Faster-Whisper 语音转写 + VAD 时间窗 + 语调基频/能量特征，输出离散情绪标签 + 置信度）；第三路 text_mood（LLM 回复的 mood 字段，可选 happy/sad/angry/neutral/surprised/fearful/disgust）。')
blank()
body('三路口哨表（confidence 字段）针对每路独立评分：camera 路检测摄像头是否授权 + BlendShape 输出非全零，voice 路检测麦克风授权 + 转写文本长度 > 5 字，text 路 LLM 回复含有效 mood 字段。动态权重为 camera×0.3 / voice×0.3 / text×0.4，某路可信度低于 0.5 时自动降权至 0.1，完全离线（如摄像头未授权）时权重为 0。融合后输出 7 维情绪向量（喜悦/亲昵/平静/思考/悲伤/愤怒/厌恶），经 L1 归一化 + EMA 平滑（α=0.3，情绪强烈时 α 加速至 0.5）后驱动三处输出：人格耦合阻尼（PERSONA_DAMPING=0.15，防止单条异常输入引发人格剧变）、style_adjustment（tone_hint 注入下一轮对话 system prompt）、persona_profile.emotional_pattern（画像情绪模式字段）。')
body('[图 3-6 情绪融合架构图 占位]')

h2('3.5 技能学习评测引擎')
body('软件内置 4 个技能：researcher（duckduckgo-search 网络搜索与总结）、calendar（Microsoft Graph API 日程管理）、task（任务列表与状态跟踪）、skill-growth（技能自改进调度器）。每个技能调用自动写入 skill_logs 表，评测 7 项指标：success_rate（成功率）、refine_rate（自循环修正率，自循环次数 ≥1 即计）、one_shot_success_rate（首次成功率，自循环次数为 0 且成功）、P50/P90/P99 时延分位数、success_avg vs failure_avg 时延差、improvement_last10（最近 10 次成功率 − 之前全部成功率）、curve（N 天 × day bucket 时间曲线，用于展示成功率和时延随时间变化趋势）。后端 /api/skills/eval 接口返回单技能或跨技能对比数据。')
body('[图 3-7 技能评测仪表盘 占位 —— 成功率 / 时延分位数 / 自改进趋势图]')

h2('3.6 语音合成兜底系统')
body('语音合成采用双路兜底架构：主路为 edge-tts 云端合成（支持 zh-CN-YunxiNeural / zh-CN-XiaoxiaoNeural / zh-CN-YunjianNeural 等 8 种音色，24 kbps MP3），备路为 Windows SAPI 本地合成（System.Speech，30 秒超时，UTF-8 编码，WAV 格式）。熔断逻辑：edge-tts 连续失败 3 次或累计失败时间超过 120 秒触发熔断，熔断后立即切 SAPI 兜底；edge-tts 每 5 分钟健康检查一次 /speech/voices 端点，恢复正常后自动切换回云端。后端 /api/tts 接口根据 fmt 参数返回 audio/mpeg（edge-tts）或 audio/wav（SAPI），前端 Audio.play() 自动适配 Blob 类型。')

h2('3.7 首次配置向导与健康检查')
body('首次启动且 localStorage 无 eoh_llm_wizard_done 标记时自动弹出配置向导卡片，居中浮层显示，支持三个选项：填入 DeepSeek API Key 并点击"保存并测试连接"（后端打 /models 端点，8 秒超时，返回延迟毫秒数）、切换至本地 Ollama（后端打 /api/tags 端点）、"先跳过"使用本地模式。后端 /api/health 接口返回 llm backend、has_key、model、needs_llm_config、tts edge_suspended、tts sapi_available 六项健康状态，前端状态指示条每 2 秒轮询一次。')

# —— 4 核心业务流程 ——
doc2.add_page_break()
h1('4  核心业务流程')

h2('4.1 启动流程（单 exe，9~15 秒完成）')
body('用户双击 Echo of Her.exe → Electron whenReady 事件触发 → 检查 requestSingleInstanceLock 防止多开 → 创建主窗口（820×720，loadURL index.html，等待 DOMContentLoaded） → startServer() 创建 Python 子进程（runtime/python/python.exe -m uvicorn src.server:app --host 127.0.0.1 --port 17580） → 前端自动探测 17580 端口（轮询 /api/health 最多 60 秒） → 探测成功后调用 createPetWindow() 创建桌宠窗口 → 创建系统托盘 → 写入 "=== App fully started ===" 日志。冷启动首次 12 秒，后续约 4 秒。')

h2('4.2 对话流程（完整链路，含情绪融合与桌宠联动）')
body('步骤 1：用户在主窗口对话区输入消息，回车或点击发送按钮 → POST /api/chat 携带用户消息 + 当前 session_id；')
body('步骤 2：后端 LLM 格式化器组装 system prompt（含画像 profile JSON + 检索到的 5 条记忆 facts + 融合引擎 tone_hint 情绪提示） + 历史 messages；')
body('步骤 3：调用 LLM（DeepSeek / Ollama）SSE 流式返回，每 3 行前端追加一次 Typing 动画；')
body('步骤 4：收到第一句完整回复后立即触发 Early TTS，POST /api/tts/stream 带 fmt=mp3，后端 edge-tts 失败自动切 SAPI，SSE 返回 Blob，前端 Audio.play() 播放；')
body('步骤 5：LLM 回复结束 → 写入 messages 表 → background extract 任务提取 facts 写入 facts 表（importance 初始 0.6，category 按内容自动分类） → 更新 profile（preference_learner.py 从对话中抽取偏好字段）；')
body('步骤 6：桌宠轮询 /api/emotion/fused 接口，检测到融合结果 dominant 情绪标签与分值 → 查 MOOD_ACTIONS 映射表 → 调用 fireAction 触发对应 sprite sheet；')
body('步骤 7：下一轮对话开始时，融合引擎 style_adjustment 注入的 tone_hint 已在 system prompt 中生效，LLM 回复自然贴合当前情绪背景。')
body('[图 4-1 完整对话链路时序图 占位]')

h2('4.3 记忆衰减与检索反弹流程')
body('后台定时任务（每 10 分钟触发一次）扫描 facts 表中所有 status=active 的记录 → 计算 age = (now - ts).days → 应用分层判定：age < 7 天 或 ref_count > 3 → 归入 working 层，衰减系数 0.95^(age/30)；否则归入 stable 层，衰减系数 0.87^(age/60) → importance *= 衰减系数 → importance < 0.15 的更新 status=faded（不再注入 chat prompt，不删除保留冷启动恢复能力）。记忆被检索时（/api/facts/search 接口）自动调用 facts_touch 函数：importance += 0.02 + 0.01 × ref_count，衰减起点重置为当前时间戳 → 下一次衰减从重置后起点重新计算，实现"用得越多越难忘记"的检索-存储-衰减闭环。')
body('[图 4-2 记忆衰减保留率曲线 占位 —— 工作层 vs 稳定层 vs 传统单级]')

h2('4.4 桌宠联动与独立运行流程')
body('桌宠窗口 main.js 启动时立即按序探测 17580-17584 + 8080 端口，每个端口发 1 次 HTTP GET / 用例 1 秒超时：探测成功 → 写入 windowMode="linked"，loadURL "http://127.0.0.1:{port}/web/pet.html"，直接复用主应用后端（/api/chat、/api/tts、/api/memory 等全部可用）；全探测失败 → 写入 windowMode="standalone"，启动内置 miniServer 绑定 8000+ 端口，resources/web 和 resources/assets 两个目录映射为静态资源。主应用退出时，桌宠探测不到端口自动切换为 standalone 模式继续跑，直到用户手动关闭。')

# —— 5 数据设计 ——
doc2.add_page_break()
h1('5  数据设计')
body('数据库文件 echo.db，SQLite 3 引擎，内嵌 Python runtime 已自带 pysqlite3，无外部数据库依赖。首次启动时自动创建以下 6 张表：')

h2('5.1 messages 表（对话记录，行级对话历史）')
body('DDL：')
doc2.add_paragraph(
    'CREATE TABLE messages (\n'
    '    id INTEGER PRIMARY KEY AUTOINCREMENT,\n'
    '    session_id TEXT NOT NULL,\n'
    '    role TEXT CHECK(role IN ("user","assistant","system","function")) NOT NULL,\n'
    '    content TEXT NOT NULL,\n'
    '    mood TEXT,\n'
    '    ts DATETIME DEFAULT CURRENT_TIMESTAMP,\n'
    '    INDEX idx_session_ts (session_id, ts)\n'
    ');', style='Normal')

h2('5.2 facts 表（记忆条目，三字段分类体系）')
body('DDL：')
doc2.add_paragraph(
    'CREATE TABLE facts (\n'
    '    id INTEGER PRIMARY KEY AUTOINCREMENT,\n'
    '    session_id TEXT,\n'
    '    category TEXT CHECK(category IN ("identity","preference","habit","emotional","work","social","other")) DEFAULT "other",\n'
    '    fact TEXT NOT NULL,\n'
    '    importance REAL DEFAULT 0.6 CHECK(importance BETWEEN 0 AND 1),\n'
    '    ref_count INTEGER DEFAULT 0,\n'
    '    source_msg_id INTEGER REFERENCES messages(id),\n'
    '    ts DATETIME DEFAULT CURRENT_TIMESTAMP,\n'
    '    status TEXT CHECK(status IN ("active","faded")) DEFAULT "active",\n'
    '    decay_start_ts DATETIME,\n'
    '    INDEX idx_status_importance (status, importance)\n'
    ');', style='Normal')

h2('5.3 profile 表（用户画像，field/value 键值对）')
body('DDL：')
doc2.add_paragraph(
    'CREATE TABLE profile (\n'
    '    id INTEGER PRIMARY KEY AUTOINCREMENT,\n'
    '    session_id TEXT,\n'
    '    field TEXT NOT NULL,\n'
    '    value TEXT,\n'
    '    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,\n'
    '    UNIQUE(session_id, field)\n'
    ');', style='Normal')

h2('5.4 emotion_states 表（情绪融合结果，7 维向量 + 可信度）')
body('DDL：')
doc2.add_paragraph(
    'CREATE TABLE emotion_states (\n'
    '    id INTEGER PRIMARY KEY AUTOINCREMENT,\n'
    '    session_id TEXT,\n'
    '    dominant TEXT,\n'
    '    vectors TEXT NOT NULL,\n'
    '    source TEXT,\n'
    '    confidence REAL CHECK(confidence BETWEEN 0 AND 1),\n'
    '    ts DATETIME DEFAULT CURRENT_TIMESTAMP\n'
    ');', style='Normal')

h2('5.5 skill_logs 表（技能调用日志，评测指标来源）')
body('DDL：')
doc2.add_paragraph(
    'CREATE TABLE skill_logs (\n'
    '    id INTEGER PRIMARY KEY AUTOINCREMENT,\n'
    '    skill_name TEXT NOT NULL,\n'
    '    success INTEGER CHECK(success IN (0,1)),\n'
    '    refine_count INTEGER DEFAULT 0,\n'
    '    latency_ms INTEGER,\n'
    '    error_msg TEXT,\n'
    '    ts DATETIME DEFAULT CURRENT_TIMESTAMP,\n'
    '    INDEX idx_skill_ts (skill_name, ts)\n'
    ');', style='Normal')

h2('5.6 intimacy 表（亲密度，每日上限防刷机制）')
body('DDL：')
doc2.add_paragraph(
    'CREATE TABLE intimacy (\n'
    '    id INTEGER PRIMARY KEY AUTOINCREMENT,\n'
    '    session_id TEXT,\n'
    '    daily_click INTEGER DEFAULT 0 CHECK(daily_click BETWEEN 0 AND 5),\n'
    '    daily_chat INTEGER DEFAULT 0,\n'
    '    level INTEGER DEFAULT 0,\n'
    '    updated_at DATE,\n'
    '    UNIQUE(session_id)\n'
    ');', style='Normal')

# —— 6 后端 API 清单 ——
doc2.add_page_break()
h1('6  后端 API 清单')
body('后端 FastAPI 实例在启动时注册 71 个 HTTP 路由 + 2 个 WebSocket 路由，完整清单如下：')

apis = [
    ('/api/health', 'GET', '健康检查 —— llm backend/has_key/model、needs_llm_config、tts edge_suspended/sapi_available'),
    ('/api/llm', 'GET', '读取当前 LLM 配置（Key 脱敏显示）'),
    ('/api/llm', 'POST', '保存 LLM 配置 —— backend 深/ollama、model、api_key（脱敏不覆盖）、ollama_url，触发 reload_config() + reset_session()'),
    ('/api/llm/test', 'POST', '连通性测试 —— DeepSeek 打 /models、Ollama 打 /api/tags，8 秒超时，返回 ok/latency_ms/error'),
    ('/api/chat', 'POST', 'SSE 流式对话 —— 用户消息 + session_id → LLM 格式化 + 记忆检索 + 画像注入 + 情绪 tone_hint 注入 → 流式返回'),
    ('/api/chat/history', 'GET', '读取历史对话（按 session_id 过滤）'),
    ('/api/facts', 'GET', '记忆条目列表（支持 status/category/importance 过滤）'),
    ('/api/facts/search', 'POST', '记忆检索 —— bigram + importance + ref_count + recency 加权评分，检索后自动 facts_touch 反弹'),
    ('/api/facts/extract', 'POST', '从对话中提取新记忆 —— LLM 抽取 fact/category/importance/source_msg_id'),
    ('/api/facts/{id}', 'DELETE', '删除单条记忆'),
    ('/api/profile', 'GET', '读取用户画像（跨 session 汇总）'),
    ('/api/profile', 'POST', '写入画像字段（偏好学习器自动调用）'),
    ('/api/emotion/fuse', 'POST', '多源情绪融合 —— 三路 mood 输入 → 7 维向量 → EMA 平滑 → style_adjustment'),
    ('/api/emotion/fused', 'GET', '读取最近一次融合结果（供桌宠轮询）'),
    ('/api/memory/stats', 'GET', '记忆统计 —— 总数 / 画像字段数 / 分类覆盖数 / 重要记忆数'),
    ('/api/memory/tiers', 'GET', '分层统计 —— working/stable/faded 三层的条目数与占比'),
    ('/api/memory/curve', 'GET', '记忆衰减曲线数据 —— 按天 bucket 聚合 importance 均值'),
    ('/api/tts', 'POST', '语音合成 —— 主路 edge-tts / 备路 SAPI，返回 audio/mpeg 或 audio/wav'),
    ('/api/tts/stream', 'POST', '流式语音合成 —— SSE 连续返回音频块，前端 Early TTS 使用'),
    ('/api/skills/eval', 'GET', '技能评测 —— 单技能或全部技能，成功率/refine率/时延分位数/自改进趋势/时间曲线'),
    ('/api/settings', 'GET', '读取应用设置'),
    ('/api/settings', 'POST', '保存应用设置'),
    ('/api/camera/mood', 'POST', '摄像头情绪上报 —— 前端 MediaPipe 提取后上报融合引擎'),
    ('/api/voice/mood', 'POST', '语音情绪上报 —— Faster-Whisper + VAD 提取后上报'),
    ('/api/intimacy', 'GET', '读取亲密度等级'),
    ('/api/intimacy', 'POST', '增加亲密度（每日上限 5，防刷）'),
]
for path, method, desc in apis:
    p = doc2.add_paragraph()
    r = p.add_run(f'{method} {path}')
    r.font.name = 'Consolas'; r.font.size = Pt(11); r.font.bold = True
    rPr = r._r.get_or_add_rPr(); rFonts = rPr.find(qn('w:rFonts'))
    if rFonts is None: rFonts = OxmlElement('w:rFonts'); rPr.append(rFonts)
    rFonts.set(qn('w:eastAsia'), '宋体'); rFonts.set(qn('w:ascii'), 'Consolas')
    body(desc)

# —— 7 特色技术点 ——
doc2.add_page_break()
h1('7  特色技术点（专利候选）')

h2('7.1 多源动态权重情绪融合闭环')
body('本技术点融合三路异构情绪输入（摄像头表情、语音语调、文本语义），通过动态权重 + 可信度降级 + EMA 平滑 + 人格耦合阻尼四层机制，直接驱动下一轮对话的 system prompt 语气提示，形成完整的"情绪→人格→回复风格"闭环。核心创新：各路口哨表独立评分可信度，某路完全离线（如摄像头未授权）时权重自动归零；融合结果同时驱动人格状态与对话风格，而非仅作为展示。')

h2('7.2 分层记忆衰减与检索反弹')
body('三层记忆模型：working 层（age<7 或 ref_count>3）衰减系数 0.95^(d/30)、stable 层衰减系数 0.87^(d/60)、faded 层保留但不再注入对话。被检索到的记忆自动 facts_touch：importance += 0.02 + 0.01×ref_count，衰减起点重置为当前时间戳。检索-存储-衰减闭环实现"用得越多越难忘记"，working 层通过更慢衰减保护新记忆与高频访问记忆。')

h2('7.3 技能完整评测指标体系')
body('把 AI Agent 能力的成功率、时延稳定性（P50/P90/P99 分位数）、自改进效果（improvement_last10 = 最近 10 次成功率 − 之前全部成功率）量化为可测量指标，每次技能调用自动写入 skill_logs 表并触发评测。技能成长可通过时间曲线可视化，为 AI Agent 的能力迭代提供客观量化基线。')

h2('7.4 边缘-云双路语音合成熔断')
body('edge-tts 云端连续失败 3 次或累计失败时间超过 120 秒触发熔断，立即切 Windows SAPI 本地 WAV 合成兜底；熔断期间每 5 分钟健康检查一次 edge-tts /speech/voices 端点，恢复正常后自动切换回云端 MP3。熔断与恢复机制保证即使云端服务中断，桌宠仍能说话，对话体验无感知降级。')

# —— 8 版本历史 ——
doc2.add_page_break()
h1('8  版本历史')

versions = [
    ('V1.0', '2026-11-17', '首次正式发布。包含三维 VRM 角色、内嵌桌宠窗口、记忆衰减引擎、多源情绪融合闭环、技能完整评测、边缘-云双路语音合成兜底、首次配置向导、three.js 本地化、健康检查接口。核心代码 33497 行、自研文件 74 个。'),
    ('V0.9', '2026-11-10', '功能验收 Beta 版。修复 Python runtime 缺失 DLL 和标准库导致的"找不到 Python / 启动失败"问题；修复 three-vrm 硬编码 unpkg URL 无法离线加载问题；修复 SSE 流中断与桌宠位置飞出屏幕问题。'),
    ('V0.8', '2026-11-01', 'Alpha 内测版。实现基础对话链路、桌宠动画系统（11 种 sprite sheet 动作）、记忆提取与画像写入。'),
    ('V0.1', '2026-09-15', '原型阶段。FastAPI 后端骨架 + Electron 桌面壳 + Three.js 渲染基础。'),
]
for ver, date, desc in versions:
    p = doc2.add_paragraph()
    r = p.add_run(f'{ver}  —  {date}')
    r.font.name = '宋体'; r.font.size = Pt(12); r.font.bold = True
    body(desc)
    blank()

# —— 9 附录 ——
h1('9  附录：配置文件说明')
h2('9.1 安装目录结构')
body('EchoOfHer-Setup-1.0.0.exe 安装至 D:\\7z\\Echo of Her\\（默认路径），目录结构：')
doc2.add_paragraph(
    'EchoOfHer.exe                      ← Electron 主进程（180 MB）\n'
    'resources/\n'
    '├── app.asar                        ← 主进程 Node 代码包\n'
    '├── runtime/python/                 ← 内嵌 Python 3.14.3 + 标准库\n'
    '│   ├── python.exe / python314.dll\n'
    '│   ├── Lib/ (41 依赖)\n'
    '│   └── DLLs/_sqlite3.pyd 等\n'
    '├── src/                            ← 后端 FastAPI 源码\n'
    '│   ├── server.py (67 API)\n'
    '│   ├── db.py (SQLite)\n'
    '│   ├── llm.py / tts.py / emotion_fusion.py / skill_growth.py\n'
    '│   └── skills/ (4 个技能)\n'
    '├── web/                            ← 前端静态文件\n'
    '│   ├── index.html / pet.html / scene.js / chat.js / memory.js\n'
    '│   ├── llm-wizard.js\n'
    '│   └── vendor/three/ (three.module.js + GLTFLoader.js)\n'
    '└── assets/                         ← 素材目录\n'
    '    ├── custom-girl.vrm (61 MB 3D 模型)\n'
    '    ├── pet-actions/ (18 张 sprite sheet)\n'
    '    ├── actions/ (10 个 VRM 动作 JSON)\n'
    '    ├── mediapipe/ (Face Mesh 模型)\n'
    '    ├── icons/ (应用图标)\n'
    '    └── voice_samples/\n'
    'userData/                           ← SQLite 数据库 + 配置\n'
    '├── echo.db                          ← 对话/记忆/画像/情绪/技能日志\n'
    '├── .env                             ← LLM API Key 配置\n'
    '└── settings.json', style='Normal')

h2('9.2 .env 文件格式')
doc2.add_paragraph(
    'LLM_BACKEND=deepseek        # deepseek 或 ollama\n'
    'LLM_MODEL=deepseek-chat     # 模型名\n'
    'DEEPSEEK_API_KEY=sk-****    # 脱敏保存，不覆盖已有值\n'
    'OLLAMA_URL=http://127.0.0.1:11434\n'
    'TTS_EDGE_SUSPENDED=false    # 熔断标记\n'
    'TTS_SAPI_AVAILABLE=true', style='Normal')

manual_out = OUT_DIR / 'EchoOfHer_V1.0_软著_软件说明书.docx'
doc2.save(str(manual_out))

# —— 汇总 ——
print(f'\n{"="*60}')
print(f'✅ 源代码文档: {src_out}  ({src_out.stat().st_size/1024:.0f} KB) — 约 {est_pages} 页')
print(f'✅ 软件说明书: {manual_out}  ({manual_out.stat().st_size/1024:.0f} KB)')
print('\nPDF 转换需在 Word 可用环境下单独执行 PowerShell 脚本')
