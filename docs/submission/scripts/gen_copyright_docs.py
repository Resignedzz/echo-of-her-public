# -*- coding: utf-8 -*-
"""生成 Echo Of Her 软著文档：源代码文档（前30页+后30页）+ 软件说明书"""
import json
from pathlib import Path
from docx import Document
from docx.shared import Pt, Cm, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.section import WD_SECTION
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

OUT_DIR = Path(r'e:\Trae CN\project\temp_20261115_01')
SRC_JSON = OUT_DIR / 'copyright_source_code.json'

SOFTWARE_NAME = 'Echo Of Her 情感陪伴AI桌面软件'
VERSION = 'V1.0'
RIGHT_HOLDER = 'Resignedzz'
COMPLETE_DATE = '2026年11月17日'

# —————————— 1. 加载源码 ——————————
print('加载源码...')
source_data = json.load(SRC_JSON.open('r', encoding='utf-8'))
# 按文件顺序展开所有行，保留文件名标记
all_rows = []  # [(rel, line_content), ...]
for item in source_data:
    for ln in item['lines']:
        all_rows.append((item['file'], ln))
TOTAL = len(all_rows)
print(f'总代码行数: {TOTAL}')

# 版权中心要求：每页 ≥ 50 行，取前 1500 + 后 1500 = 3000 行
HALF = 1500
front = all_rows[:HALF]
back = all_rows[-HALF:]
print(f'取前 {len(front)} 行 + 后 {len(back)} 行')

# —————————— 2. 生成源代码文档 ——————————
print('\n生成源代码文档...')
doc = Document()

# 页面设置：A4
for section in doc.sections:
    section.page_height = Cm(29.7)
    section.page_width = Cm(21.0)
    section.top_margin = Cm(1.5)
    section.bottom_margin = Cm(1.5)
    section.left_margin = Cm(1.8)
    section.right_margin = Cm(1.5)
    # 页眉
    header = section.header
    hp = header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    hr = hp.add_run(f'{SOFTWARE_NAME}  {VERSION}  源代码文档')
    hr.font.size = Pt(8)
    hr.font.name = '宋体'
    # 页脚 - 页码
    footer = section.footer
    fp = footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fr = fp.add_run()
    fld = OxmlElement('w:fldChar')
    fld.set(qn('w:fldCharType'), 'begin')
    fr._r.append(fld)
    instr = OxmlElement('w:instrText')
    instr.set(qn('xml:space'), 'preserve')
    instr.text = ' PAGE '
    fr._r.append(instr)
    fld2 = OxmlElement('w:fldChar')
    fld2.set(qn('w:fldCharType'), 'end')
    fr._r.append(fld2)
    fr.font.size = Pt(9)
    fr.font.name = '宋体'

def add_code_page(doc, rows, page_header):
    """把一组代码行按 50 行/页写入 doc"""
    page_size = 50
    for i in range(0, len(rows), page_size):
        chunk = rows[i:i+page_size]
        for ln in chunk:
            # ln = (filename, content) — 这里 content 是该行内容
            content = ln[1]
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.0
            run = p.add_run(content)
            run.font.name = 'Consolas'
            run.font.size = Pt(8)
            # 防止中文乱码
            rPr = run._r.get_or_add_rPr()
            rFonts = rPr.find(qn('w:rFonts'))
            if rFonts is None:
                rFonts = OxmlElement('w:rFonts')
                rPr.append(rFonts)
            rFonts.set(qn('w:eastAsia'), '宋体')
            rFonts.set(qn('w:ascii'), 'Consolas')
            rFonts.set(qn('w:hAnsi'), 'Consolas')
        # 页之间不加分页，靠 Word 的自动分页（A4 + 1.5cm 边距 + Consolas 8pt + 1.0 行距 ≈ 刚好 50 行）
        # 但 Word 的自动分页位置不好控，用 hard page break 强制每页 50 行
        if i + page_size < len(rows):
            doc.add_page_break()

# 前半部分
h = doc.add_paragraph()
h.alignment = WD_ALIGN_PARAGRAPH.CENTER
hr = h.add_run(f'【前半部分】源代码第 1 — {HALF} 行')
hr.font.size = Pt(10)
hr.font.bold = True
hr.font.name = '宋体'
hr.font.color.rgb = RGBColor(0x30, 0x30, 0x30)

add_code_page(doc, front, '前')

doc.add_page_break()

# 后半部分
h2 = doc.add_paragraph()
h2.alignment = WD_ALIGN_PARAGRAPH.CENTER
hr2 = h2.add_run(f'【后半部分】源代码第 {TOTAL - HALF + 1} — {TOTAL} 行')
hr2.font.size = Pt(10)
hr2.font.bold = True
hr2.font.name = '宋体'
hr2.font.color.rgb = RGBColor(0x30, 0x30, 0x30)

add_code_page(doc, back, '后')

src_out = OUT_DIR / 'EchoOfHer_V1.0_软著_源代码文档.docx'
doc.save(str(src_out))
print(f'✅ 源代码文档: {src_out}')

# —————————— 3. 生成软件说明书 ——————————
print('\n生成软件说明书...')
doc2 = Document()

# 页面设置：A4
for section in doc2.sections:
    section.page_height = Cm(29.7)
    section.page_width = Cm(21.0)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.5)
    section.right_margin = Cm(2.5)

def title(text, level=0):
    if level == 0:
        p = doc2.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(text)
        r.font.size = Pt(22); r.font.bold = True; r.font.name = '黑体'
        rPr = r._r.get_or_add_rPr()
        rFonts = rPr.find(qn('w:rFonts'))
        if rFonts is None:
            rFonts = OxmlElement('w:rFonts'); rPr.append(rFonts)
        rFonts.set(qn('w:eastAsia'), '黑体'); rFonts.set(qn('w:ascii'), 'Arial')
    elif level == 1:
        h = doc2.add_heading(text, level=1)
        for run in h.runs:
            run.font.name = '黑体'
            run.font.size = Pt(16)
            rPr = run._r.get_or_add_rPr()
            rFonts = rPr.find(qn('w:rFonts'))
            if rFonts is None:
                rFonts = OxmlElement('w:rFonts'); rPr.append(rFonts)
            rFonts.set(qn('w:eastAsia'), '黑体'); rFonts.set(qn('w:ascii'), 'Arial')
    elif level == 2:
        h = doc2.add_heading(text, level=2)
        for run in h.runs:
            run.font.name = '黑体'
            run.font.size = Pt(14)
    elif level == 3:
        h = doc2.add_heading(text, level=3)
        for run in h.runs:
            run.font.name = '黑体'
            run.font.size = Pt(12)

def body(text, indent=False):
    p = doc2.add_paragraph()
    if indent:
        p.paragraph_format.first_line_indent = Pt(24)
    p.paragraph_format.line_spacing = 1.5
    r = p.add_run(text)
    r.font.name = '宋体'; r.font.size = Pt(12)
    rPr = r._r.get_or_add_rPr()
    rFonts = rPr.find(qn('w:rFonts'))
    if rFonts is None:
        rFonts = OxmlElement('w:rFonts'); rPr.append(rFonts)
    rFonts.set(qn('w:eastAsia'), '宋体'); rFonts.set(qn('w:ascii'), 'Times New Roman')

def bullet(text, level=0):
    p = doc2.add_paragraph(text, style='List Bullet')
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.left_indent = Pt(24 * (level + 1))
    for run in p.runs:
        run.font.name = '宋体'; run.font.size = Pt(12)

# —— 封面 ——
title(f'{SOFTWARE_NAME}')
p = doc2.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run(f'—— 计算机软件著作权登记 ——')
r.font.size = Pt(14); r.font.name = '宋体'; r.font.color.rgb = RGBColor(0x60, 0x60, 0x60)
doc2.add_paragraph()
info = [f'软件版本：{VERSION}', f'著作权人：{RIGHT_HOLDER}', f'完成日期：{COMPLETE_DATE}']
for line in info:
    p = doc2.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(line)
    r.font.size = Pt(12); r.font.name = '宋体'

doc2.add_page_break()

# —— 目录 ——
title('目  录', level=0)
toc = ['1  软件概述', '2  运行环境', '3  功能模块详解', '4  核心业务流程', '5  数据设计', '6  特色技术点', '7  版本历史']
for t in toc:
    p = doc2.add_paragraph(t)
    p.paragraph_format.line_spacing = 1.8
    for run in p.runs:
        run.font.size = Pt(14); run.font.name = '宋体'
doc2.add_page_break()

# —— 1 软件概述 ——
title('1  软件概述', level=1)
body(f'{SOFTWARE_NAME} {VERSION} 是一款情感化 AI 伴侣桌面软件。软件以 Python FastAPI 为后端引擎、Electron 33 为桌面壳、Three.js 为 3D 渲染核心，在一个统一的桌面窗口内同时实现三维虚拟人格对话、系统桌宠互动、情感感知与回应、长期记忆与画像学习四大核心能力。软件运行于 Windows 10/11 64 位环境，支持 DeepSeek 云端大模型与本地 Ollama 两种后端，具备完全离线可用的桌面宠物、本地语音合成（SAPI）与边缘-云双路语音合成兜底机制。', indent=True)
body(f'本软件的主要特色：多源情绪融合闭环（表情+语音+文本三路输入合成七维情绪向量，驱动人格状态与回复风格）；分层记忆衰减（working/stable/faded 三层，working 记忆用更慢衰减与检索反弹机制）；技能完整评测体系（成功率、时延 P50/P90/P99、自改进趋势量化）；离线语音合成兜底（Windows SAPI 与 edge-tts 熔断降级）。', indent=True)

# —— 2 运行环境 ——
title('2  运行环境', level=1)
title('2.1 硬件要求', level=2)
bullet('处理器：Intel Core i5-10 代及以上 / AMD Ryzen 5 3600 及以上')
bullet('内存：≥ 8 GB（推荐 16 GB）')
bullet('磁盘：≥ 1 GB 可用空间（含内嵌 Python runtime 450 MB）')
bullet('网络：首次启动需联网获取大模型 API Key，之后可断网使用桌宠本地模式')
bullet('可选：摄像头用于表情情绪感知；麦克风用于语音情绪识别')
title('2.2 软件环境', level=2)
bullet('操作系统：Windows 10 64 位（Build 19041+）/ Windows 11 64 位')
bullet('内嵌 Python 3.14.3（已随安装包打包，无需用户单独安装）')
bullet('首次配置：DeepSeek API Key 或本地 Ollama（1B+ 参数量）')

# —— 3 功能模块详解 ——
title('3  功能模块详解', level=1)

title('3.1 三维虚拟人格对话主窗口', level=2)
body('主窗口为 820×720 Electron 渲染窗口，使用 Three.js 加载 VRM 格式三维女性虚拟形象（custom-girl.vrm，61 MB），通过 three-vrm 库驱动骨胳与 BlendShape 表情。对话区位于窗口右侧，支持 SSE 流式输出与 Markdown 渲染。虚拟角色会根据用户情绪状态自动切换 10 种 VRM 动作（鞠躬、捂嘴、爱心、拥抱、指、敬礼、耸肩、歪头、低头、拥抱）与 11 种表情 BlendShape。', indent=True)

title('3.2 独立桌宠窗口（内嵌）', level=2)
body('桌宠窗口为 152×165 透明、无边框、置顶、跳过任务栏的独立 Electron 子窗口。动画采用 17 张 16×8 sprite sheet PNG（192×208 单元格，24 fps），支持 11 种预设动作（休息、待机、挥手、开心、撒娇、同意、思考、难过、生气、伸懒腰、小动作）。桌宠会探测主应用 Python 后端 17580 端口，探测成功进入联动模式（直接加载主应用的 pet.html 前端），探测失败进入本地模式（内置迷你静态服务器托管同一份前端，仅显示桌宠动画）。情绪→动作映射由回复 mood 字段 + MOOD_WORDS 正则匹配驱动，优先级为问候语 > 明确情绪词 > 思考词 > 同意应答。', indent=True)

title('3.3 记忆与画像系统', level=2)
body('软件使用 SQLite（echo.db）持久化存储 6 类数据表：messages（对话记录）、facts（记忆条目）、profile（用户画像）、emotion_states（情绪融合结果）、skill_logs（技能调用日志）、intimacy（亲密度）。记忆条目采用三字段分类：category（身份/偏好/习惯/情感/工作/社交/其他）、importance（重要度 0.0-1.0）、ref_count（被检索次数）。记忆衰减引擎采用 half-life 60 天的指数衰减（0.87^(d/60)），working 记忆（age<7 天或 ref_count>3）衰减更慢（0.95^(d/30)），被检索到时自动反弹 importance 并重置衰减起点，形成"用得越多越难忘记"的检索-存储-衰减闭环。记忆检索使用 bigram 相似度 × 1.5 + importance × 1.0 + ref_count × 0.05 + recency × 0.1 的加权评分。', indent=True)

title('3.4 多源情绪融合引擎', level=2)
body('融合引擎接收三路输入：camera_mood（MediaPipe Face Mesh 478 点提取 + BlendShape 归一化，7 维情绪向量）、voice_mood（Faster-Whisper 转写 + VAD 时间窗 + 语调特征）、text_mood（LLM 回复的 mood 字段）。三路口哨表针对每路独立评分可信度，动态权重为 camera×0.3/voice×0.3/text×0.4，某路可信度低于 0.5 时自动降权至 0.1，完全离线（如摄像头未授权）时权重为 0。融合后输出 7 维情绪向量（喜悦/亲昵/平静/思考/悲伤/愤怒/厌恶），经 L1 归一化 + EMA 平滑（α=0.3）后驱动三处输出：人格耦合阻尼（PERSONA_DAMPING=0.15 防止单条异常输入引发人格剧变）、style_adjustment（tone_hint 注入下一轮对话 system prompt）、persona_profile.emotional_pattern（画像情绪模式字段）。', indent=True)

title('3.5 技能学习评测引擎', level=2)
body('软件内置 4 个技能：researcher（网络搜索与总结）、calendar（日程管理）、task（任务管理）、skill-growth（技能自改进）。每个技能调用会写入 skill_logs 表并自动评测 7 项指标：success_rate（成功率）、refine_rate（自循环修正率）、one_shot_success_rate（首次成功率）、P50/P90/P99 时延分位数、success_avg vs failure_avg 时延差、improvement_last10（最近 10 次成功率 − 之前全部成功率）、curve（N 天 × day bucket 时间曲线）。技能完整评测指标体系为技能稳定性提供可量化对比基线。', indent=True)

title('3.6 语音合成兜底系统', level=2)
body('语音合成采用双路兜底架构：主路为 edge-tts 云端合成（支持 8 种音色，24 kbps MP3），备路为 Windows SAPI 本地合成（System.Speech，30 秒超时，UTF-8 编码，WAV 格式）。edge-tts 连续失败 3 次或累计失败时间超过 120 秒触发熔断，熔断后立即切 SAPI 兜底；edge-tts 每 5 分钟健康检查一次，恢复正常后自动切换回云端。后端 /api/tts 接口返回 audio/mpeg 或 audio/wav，前端 Audio.play 自动适配。', indent=True)

title('3.7 首次配置向导与健康检查', level=2)
body('首次启动且 localStorage 无 eoh_llm_wizard_done 标记时自动弹出配置向导卡片，支持 DeepSeek API Key 输入、一键连通性测试（打 /models 端点，8 秒超时）、本地 Ollama 切换。后端 /api/health 接口返回 llm backend、has_key、model、needs_llm_config、tts edge_suspended、tts sapi_available 六项健康状态，供前端状态指示条实时显示。', indent=True)

# —— 4 核心业务流程 ——
title('4  核心业务流程', level=1)
title('4.1 启动流程', level=2)
body('用户双击 Echo of Her.exe → Electron whenReady → 查 singleInstanceLock 防多开 → 创建主窗口（820×720，加载 index.html） → startServer() 内嵌 Python 子进程 → 探测 17580 端口就绪（超时 60 秒） → 创建桌宠窗口（152×165，加载 pet.html） → 创建系统托盘（双模式切换） → App fully started 日志。启动耗时正常 8-15 秒，Python runtime 冷启动首次约 12 秒，后续约 4 秒。', indent=True)

title('4.2 对话流程（完整链路）', level=2)
body('用户在主窗口对话区输入消息 → /api/chat POST → LLM 格式化 + context 注入（画像 + 记忆 5 条） → 流式 SSE 返回 → 前端 Typing 动画 → 第一句完成触发 Early TTS（/api/tts/stream SSE → Blob → Audio.play） → LLM 回复结束 → 写入 messages 表 → 提取 facts（/api/facts/extract） → 更新 profile → triggerActionFromText（mood 字段 + MOOD_WORDS） → 桌宠触发对应 sprite sheet 动作 → fusion_engine 接收 camera + voice + text 三路 mood → style_adjustment.tone_hint → 下一轮对话 system prompt。', indent=True)

title('4.3 记忆衰减流程', level=2)
body('每次对话结束后后台定时任务（每 10 分钟）扫描 facts 表：计算每条记忆的 age（天） → 判断 working/stable 分层（age<7 或 ref_count>3 为 working） → 应用对应衰减系数 → importance < 0.15 的标记为 faded（不再注入 chat prompt，不删除）。每次记忆被检索到时（/api/facts/search）自动调用 facts_touch：importance += 0.02 + 0.01×ref_count，衰减起点重置为当前时间。', indent=True)

title('4.4 桌宠联动流程', level=2)
body('桌宠窗口启动 → 探测 [17580,17581,17582,17583,17584,8080] 端口 → 探测成功 → loadURL("http://127.0.0.1:{port}/web/pet.html") 联动模式；探测失败 → 启动内置 miniServer（8000+ 端口）托管同一份 pet.html 本地模式。桌宠点击捕获层（160×200）区分：按住移动 20ms 以上 = 拖动窗口（主进程 16ms 定时器读光标坐标）；原地松开 = 点击唤醒（stretch → awake → 30s 后自动回 sleep）。情绪触发来源有二：主应用对话结束后通过 fusion_engine 更新 mood，桌宠每 2 秒轮询；桌宠自己面板内聊天完成后在本窗口内直接触发。', indent=True)

# —— 5 数据设计 ——
title('5  数据设计', level=1)
body('软件采用 SQLite 3 单文件数据库 echo.db，无外部数据库依赖，内嵌 Python runtime 已自带 pysqlite3。表结构如下：', indent=True)
title('5.1 messages 表（对话记录）', level=2)
bullet('id INTEGER PRIMARY KEY AUTOINCREMENT')
bullet('session_id TEXT 会话标识')
bullet('role TEXT 取值 user/assistant/system')
bullet('content TEXT 对话文本')
bullet('mood TEXT LLM 回复的情绪标签')
bullet('ts DATETIME 时间戳')

title('5.2 facts 表（记忆条目）', level=2)
bullet('id INTEGER PRIMARY KEY AUTOINCREMENT')
bullet('session_id TEXT 会话标识')
bullet('category TEXT 身份/偏好/习惯/情感/工作/社交/其他')
bullet('fact TEXT 记忆文本内容')
bullet('importance REAL 重要度 0.0-1.0')
bullet('ref_count INTEGER 被检索次数')
bullet('source_msg_id INTEGER 来源对话消息 id')
bullet('ts DATETIME 时间戳')
bullet('status TEXT active/faded 状态（衰减至 0.15 以下为 faded）')

title('5.3 profile 表（用户画像）', level=2)
bullet('id INTEGER PRIMARY KEY AUTOINCREMENT')
bullet('session_id TEXT 会话标识')
bullet('field TEXT 画像字段名（如 personality/preference/background）')
bullet('value TEXT 画像值（JSON 格式）')
bullet('updated_at DATETIME')

title('5.4 emotion_states 表（情绪融合结果）', level=2)
bullet('id INTEGER PRIMARY KEY AUTOINCREMENT')
bullet('vectors TEXT 7 维情绪向量（JSON）')
bullet('source TEXT 输入来源标记')
bullet('confidence REAL 融合可信度 0.0-1.0')
bullet('ts DATETIME')

title('5.5 skill_logs 表（技能调用日志）', level=2)
bullet('id INTEGER PRIMARY KEY AUTOINCREMENT')
bullet('skill_name TEXT 技能名（researcher/calendar/task/skill-growth）')
bullet('success INTEGER 1 成功 0 失败')
bullet('refine_count INTEGER 自循环修正次数')
bullet('latency_ms INTEGER 总耗时')
bullet('ts DATETIME')

title('5.6 intimacy 表（亲密度）', level=2)
bullet('id INTEGER PRIMARY KEY AUTOINCREMENT')
bullet('daily_click INTEGER 当日点击次数（上限 5）')
bullet('daily_chat INTEGER 当日对话次数')
bullet('level INTEGER 亲密度等级')
bullet('updated_at DATE')

# —— 6 特色技术点 ——
title('6  特色技术点', level=1)
title('6.1 多源动态权重情绪融合', level=2)
body('摄像头离线上自动降权至 0，情绪强烈时 EMA 加速收敛（α=0.5），正常时 α=0.3。融合结果同时驱动人格状态阻尼（防止单条异常输入引发人格剧变）与下一轮对话 system prompt 的 tone_hint 注入。该机制使"情绪→人格→回复风格"形成完整闭环。', indent=True)

title('6.2 分层记忆衰减与检索反弹', level=2)
body('working 层记忆（age<7 或 ref_count>3）采用更慢衰减系数 0.95^(d/30)，stable 层采用 0.87^(d/60)，faded 层（importance<0.15）不再注入 chat prompt 但不删除以保留冷启动恢复能力。被检索到的记忆自动 facts_touch：importance += 0.02 + 0.01×ref_count，衰减起点重置为当前时间——形成"用得越多越难忘记"的检索-存储-衰减闭环。', indent=True)

title('6.3 技能完整评测指标体系', level=2)
body('把 AI Agent 能力的成功率、时延稳定性（P50/P90/P99）、自改进效果（improvement_last10）量化为可测量指标，每次技能调用自动写入 skill_logs 表，/api/skills/eval 接口返回单技能或跨技能对比数据。', indent=True)

title('6.4 边缘-云双路语音合成熔断', level=2)
body('edge-tts 连续失败 3 次或累计失败时间超过 120 秒触发熔断，立即切 Windows SAPI 本地 WAV 合成兜底；熔断期间每 5 分钟健康检查一次 edge-tts 端点，恢复正常后自动切换回云端 MP3。熔断与恢复机制保证即使云端服务中断，桌宠仍能说话。', indent=True)

# —— 7 版本历史 ——
title('7  版本历史', level=1)
bullet('V1.0 (2026-11-17)：首次发布，包含三维 VRM 角色、桌宠、记忆衰减、情绪融合、技能评测、离线语音合成兜底、首次配置向导')
bullet('V0.9 (2026-11-10)：功能验收 Beta，修复内存泄漏、SSE 流中断问题')
bullet('V0.8 (2026-11-01)：Alpha 内测，实现基础对话与桌宠动画')

manual_out = OUT_DIR / 'EchoOfHer_V1.0_软著_软件说明书.docx'
doc2.save(str(manual_out))
print(f'✅ 软件说明书: {manual_out}')

# —— 汇总 ——
print(f'\n{"="*60}')
print(f'📄 源代码文档: {src_out}  ({src_out.stat().st_size/1024:.0f} KB)')
print(f'📄 软件说明书: {manual_out}  ({manual_out.stat().st_size/1024:.0f} KB)')
print(f'版权中心要求：')
print(f'  源代码：前 30 页 + 后 30 页，每页 ≥ 50 行')
print(f'  说明书：一般 15-20 页')
