const pptxgen = require("pptxgenjs");
const path = require("path");

// ============================================================
// THEME: Sakura & Midnight — match project aesthetic
// ============================================================
const C = {
  dark:    "#1B1F3B",   // midnight navy — titles, backgrounds
  mid:     "#3F3B6C",   // purple — accents
  accent:  "#9F7AEA",   // sakura purple — highlights
  pink:    "#F6AD55",   // warm sakura
  gold:    "#D4A574",   // warm gold
  bg:      "#FAF7F0",   // off-white — content bg
  text:    "#2D3748",   // dark gray — body text
  muted:   "#718096",   // light gray — captions
  light:   "#F5EFFF",   // light purple tint
  white:   "#FFFFFF",
};

const pres = new pptxgen();
pres.layout = "LAYOUT_16x9";

// Slide dimension constants
const SLIDE_W = 10;
const SLIDE_H = 5.625;
const M = 0.5;
const CONTENT_X = M;
const CONTENT_Y = M;
const CONTENT_W = SLIDE_W - 2 * M;
const CONTENT_H = SLIDE_H - 2 * M;

// ============================================================
// Container system
// ============================================================
function createVirtualNode(type, data, parentX = 0, parentY = 0) {
  const opts = data.opts || {};
  const node = {
    type, data,
    absX: parentX + (opts.x || 0),
    absY: parentY + (opts.y || 0),
    w: opts.w || 0, h: opts.h || 0,
    children: []
  };
  node.addShape = function(shapeType, opts = {}) {
    const child = createVirtualNode('shape', { shapeType, opts }, node.absX, node.absY);
    node.children.push(child);
    return child;
  };
  node.addText = function(text, opts = {}) {
    const safeOpts = { fit: "shrink", ...opts };
    const child = createVirtualNode('text', { text, opts: safeOpts }, node.absX, node.absY);
    node.children.push(child);
    return child;
  };
  node.addTable = function(tableData, opts = {}) {
    const child = createVirtualNode('table', { tableData, opts }, node.absX, node.absY);
    node.children.push(child);
    return child;
  };
  return node;
}

function flattenNode(node, realSlide) {
  const absOpts = { ...node.data.opts, x: node.absX, y: node.absY };
  if (node.type === 'shape') realSlide.addShape(node.data.shapeType, absOpts);
  else if (node.type === 'text') realSlide.addText(node.data.text, absOpts);
  else if (node.type === 'table') realSlide.addTable(node.data.tableData, absOpts);
  node.children.forEach(child => flattenNode(child, realSlide));
}

const originalAddSlide = pres.addSlide.bind(pres);
pres.addSlide = function(options) {
  const realSlide = originalAddSlide(options);
  const virtualSlide = {
    children: [],
    _realSlide: realSlide,
    set background(val) { realSlide.background = val; },
    get background() { return realSlide.background; },
    addShape: function(shapeType, opts = {}) {
      const node = createVirtualNode('shape', { shapeType, opts }, 0, 0);
      this.children.push(node);
      return node;
    },
    addText: function(text, opts = {}) {
      const safeOpts = { fit: "shrink", ...opts };
      const node = createVirtualNode('text', { text, opts: safeOpts }, 0, 0);
      this.children.push(node);
      return node;
    },
    addTable: function(tableData, opts = {}) {
      const node = createVirtualNode('table', { tableData, opts }, 0, 0);
      this.children.push(node);
      return node;
    },
    render: function() {
      this.children.forEach(child => flattenNode(child, realSlide));
    }
  };
  return virtualSlide;
};

// ============================================================
// SLIDE 1: Cover — dark
// ============================================================
{
  const slide = pres.addSlide();
  slide.background = { color: C.dark };

  // Decorative accent shape (right side)
  slide.addShape(pres.shapes.RECTANGLE, {
    x: 7.5, y: 0, w: 2.5, h: 5.625,
    fill: { color: C.mid }
  });
  slide.addShape(pres.shapes.OVAL, {
    x: 7.2, y: 2.8, w: 3.2, h: 3.2,
    fill: { color: C.accent }
  });

  // Tagline
  slide.addText("让 AI 不止于工具，而是能陪你成长的伙伴", {
    x: CONTENT_X, y: 1.6, w: CONTENT_W, h: 0.6,
    fontSize: 16, color: C.accent, italic: true, fontFace: "Georgia",
    charSpacing: 1
  });

  // Main title
  slide.addText("Echo of Her", {
    x: CONTENT_X, y: 2.2, w: CONTENT_W, h: 1.2,
    fontSize: 54, bold: true, color: C.white, fontFace: "Georgia",
    charSpacing: 2.5
  });

  // Subtitle
  slide.addText("情感化 AI Agent · 桌面陪伴框架", {
    x: CONTENT_X, y: 3.5, w: CONTENT_W, h: 0.6,
    fontSize: 20, color: C.gold, fontFace: "Calibri",
    charSpacing: 1
  });

  // Date / version
  slide.addText("v1.0.0  ·  2026.11", {
    x: CONTENT_X, y: 4.8, w: CONTENT_W, h: 0.5,
    fontSize: 11, color: C.muted, fontFace: "Calibri"
  });

  slide.render();
}

// ============================================================
// SLIDE 2: Table of Contents
// ============================================================
{
  const slide = pres.addSlide();
  slide.background = { color: C.bg };

  // Title
  slide.addText("目录 Contents", {
    x: CONTENT_X, y: CONTENT_Y, w: CONTENT_W, h: 0.7,
    fontSize: 32, bold: true, color: C.dark, fontFace: "Georgia",
    charSpacing: 1.5
  });

  // Line under title
  slide.addShape(pres.shapes.RECTANGLE, {
    x: CONTENT_X, y: 1.25, w: 1.5, h: 0.04,
    fill: { color: C.accent }
  });

  const items = [
    { num: "01", title: "项目概述", desc: "背景 · 定位 · 核心优势" },
    { num: "02", title: "技术架构", desc: "Electron + FastAPI + LLM" },
    { num: "03", title: "核心功能", desc: "三重学习 · 桌宠 · 技能" },
    { num: "04", title: "工程实现", desc: "65 API · 3D 渲染 · 天气/染色" },
    { num: "05", title: "商业模式", desc: "开源 + 分层商业化" },
  ];

  items.forEach((it, i) => {
    const y = 1.6 + i * 0.72;
    // Number
    slide.addText(it.num, {
      x: CONTENT_X, y: y, w: 0.8, h: 0.6,
      fontSize: 22, bold: true, color: C.accent, fontFace: "Georgia"
    });
    // Title
    slide.addText(it.title, {
      x: CONTENT_X + 0.8, y: y, w: 2, h: 0.35,
      fontSize: 16, bold: true, color: C.dark, fontFace: "Calibri"
    });
    // Desc
    slide.addText(it.desc, {
      x: CONTENT_X + 0.8, y: y + 0.3, w: 4, h: 0.3,
      fontSize: 12, color: C.muted, fontFace: "Calibri"
    });
  });

  slide.render();
}

// ============================================================
// SLIDE 3: Problem & Vision — 项目概述
// ============================================================
{
  const slide = pres.addSlide();
  slide.background = { color: C.bg };

  slide.addText("项目概述", {
    x: CONTENT_X, y: CONTENT_Y, w: CONTENT_W, h: 0.6,
    fontSize: 28, bold: true, color: C.dark, fontFace: "Georgia",
    charSpacing: 1.5
  });
  slide.addShape(pres.shapes.RECTANGLE, {
    x: CONTENT_X, y: 1.1, w: 1.2, h: 0.04, fill: { color: C.accent }
  });

  // Left: Problem
  slide.addText("❌ 当前 AI Agent 的问题", {
    x: CONTENT_X, y: 1.4, w: 4.5, h: 0.4,
    fontSize: 15, bold: true, color: C.mid, fontFace: "Calibri"
  });
  const problems = [
    "无状态 — 每次对话从零开始",
    "固定人格 — 对所有人一样",
    "只有工具性 — 完成任务就结束",
    "没有真实关系感",
  ];
  problems.forEach((t, i) => {
    slide.addText("•  " + t, {
      x: CONTENT_X, y: 1.9 + i * 0.45, w: 4.5, h: 0.4,
      fontSize: 12, color: C.text, fontFace: "Calibri"
    });
  });

  // Right: Vision
  slide.addText("✨ Echo of Her 的回答", {
    x: CONTENT_X + 5, y: 1.4, w: 4.5, h: 0.4,
    fontSize: 15, bold: true, color: C.mid, fontFace: "Calibri"
  });
  const visions = [
    "有记忆 — 记住你们之间的一切",
    "有成长 — 随相处慢慢变化",
    "会学习 — 越用越聪明",
    "亲密度系统 — 有真实关系感",
  ];
  visions.forEach((t, i) => {
    slide.addText("✓  " + t, {
      x: CONTENT_X + 5, y: 1.9 + i * 0.45, w: 4.5, h: 0.4,
      fontSize: 12, color: C.text, fontFace: "Calibri"
    });
  });

  // Bottom quote
  slide.addText('核心主张：「让 AI 不止于工具，而是能陪你成长的伙伴」', {
    x: CONTENT_X, y: 4.2, w: CONTENT_W, h: 0.6,
    fontSize: 14, italic: true, color: C.accent, fontFace: "Georgia",
    align: "center"
  });

  slide.render();
}

// ============================================================
// SLIDE 4: Architecture — 技术架构
// ============================================================
{
  const slide = pres.addSlide();
  slide.background = { color: C.bg };

  slide.addText("技术架构", {
    x: CONTENT_X, y: CONTENT_Y, w: CONTENT_W, h: 0.6,
    fontSize: 28, bold: true, color: C.dark, fontFace: "Georgia",
    charSpacing: 1.5
  });
  slide.addShape(pres.shapes.RECTANGLE, {
    x: CONTENT_X, y: 1.1, w: 1.2, h: 0.04, fill: { color: C.accent }
  });

  // 4 layers
  const layers = [
    { label: "Electron 桌面层", items: ["主窗口 820×720", "桌宠透明窗口", "系统托盘 + 单实例锁"], y: 1.35 },
    { label: "FastAPI 后端 (嵌入式 Python 3.11)", items: ["对话引擎 · 技能引擎", "记忆引擎 · 亲密度系统", "/api/weather · TTS/STT"], y: 2.45 },
    { label: "外部服务", items: ["DeepSeek LLM", "wttr.in 天气", "SerpAPI 搜索"], y: 3.55 },
    { label: "数据持久", items: ["SQLite echo.db", "会话/记忆/人格/历史"], y: 4.65 },
  ];

  layers.forEach((L) => {
    // Layer box
    slide.addShape(pres.shapes.ROUNDED_RECTANGLE, {
      x: CONTENT_X, y: L.y, w: CONTENT_W, h: 0.9,
      fill: { color: C.light },
      rectRadius: 0.08
    });
    // Label
    slide.addText(L.label, {
      x: CONTENT_X + 0.15, y: L.y + 0.08, w: CONTENT_W, h: 0.3,
      fontSize: 13, bold: true, color: C.dark, fontFace: "Calibri"
    });
    // Items
    L.items.forEach((t, i) => {
      slide.addText(t, {
        x: CONTENT_X + 0.15 + i * 2.9, y: L.y + 0.42, w: 2.8, h: 0.35,
        fontSize: 11, color: C.text, fontFace: "Calibri"
      });
    });
  });

  slide.render();
}

// ============================================================
// SLIDE 5: Core Features — 三重学习
// ============================================================
{
  const slide = pres.addSlide();
  slide.background = { color: C.bg };

  slide.addText("核心功能", {
    x: CONTENT_X, y: CONTENT_Y, w: CONTENT_W, h: 0.6,
    fontSize: 28, bold: true, color: C.dark, fontFace: "Georgia",
    charSpacing: 1.5
  });
  slide.addShape(pres.shapes.RECTANGLE, {
    x: CONTENT_X, y: 1.1, w: 1.2, h: 0.04, fill: { color: C.accent }
  });

  // 3 feature cards
  const cards = [
    {
      title: "三重学习体系",
      color: C.dark,
      points: [
        "偏好学习 — 5 维画像自动微调",
        "人格成长 — 10 阶段 S 曲线",
        "技能进化 — 4 级 × 3 技能",
      ]
    },
    {
      title: "桌面宠物系统",
      color: C.mid,
      points: [
        "VRM 3D 模型 + ShaderMaterial",
        "39 色外观自定义 + 6 姿态",
        "天气感知 · 主动对话",
      ]
    },
    {
      title: "PDCA 自循环",
      color: C.accent,
      points: [
        "Plan → Do → Check → Act",
        "自动验证 + 自动修正重试",
        "经验累积 → 技能进化",
      ]
    },
  ];

  cards.forEach((c, i) => {
    const x = CONTENT_X + i * 3.1;
    // Card background
    slide.addShape(pres.shapes.ROUNDED_RECTANGLE, {
      x: x, y: 1.4, w: 2.9, h: 3.8,
      fill: { color: C.white },
      rectRadius: 0.15,
      line: { color: c.color, width: 1.5 }
    });
    // Accent top bar
    slide.addShape(pres.shapes.RECTANGLE, {
      x: x, y: 1.4, w: 2.9, h: 0.08,
      fill: { color: c.color }
    });
    // Card title
    slide.addText(c.title, {
      x: x + 0.15, y: 1.65, w: 2.6, h: 0.5,
      fontSize: 16, bold: true, color: c.color, fontFace: "Calibri"
    });
    // Points
    c.points.forEach((t, j) => {
      slide.addText("• " + t, {
        x: x + 0.15, y: 2.25 + j * 0.55, w: 2.6, h: 0.5,
        fontSize: 11.5, color: C.text, fontFace: "Calibri"
      });
    });
  });

  slide.render();
}

// ============================================================
// SLIDE 6: Desktop Pet Detail — 桌宠能力
// ============================================================
{
  const slide = pres.addSlide();
  slide.background = { color: C.dark };

  slide.addText("桌面宠物亮点", {
    x: CONTENT_X, y: CONTENT_Y, w: CONTENT_W, h: 0.6,
    fontSize: 28, bold: true, color: C.white, fontFace: "Georgia",
    charSpacing: 1.5
  });
  slide.addShape(pres.shapes.RECTANGLE, {
    x: CONTENT_X, y: 1.1, w: 1.2, h: 0.04, fill: { color: C.accent }
  });

  // Left column
  const left = [
    ["🎨 外观定制", "14 发色 / 15 衣服 / 10 肤色\nShaderMaterial 实时染色"],
    ["💃 6 种姿态", "默认 · 靠墙 · 叉腰\n害羞 · 举手 · 思考"],
    ["🌤 天气面板", "后端 /api/weather\nIP 定位 + wttr.in"],
  ];

  left.forEach(([t, d], i) => {
    const y = 1.4 + i * 1.25;
    slide.addText(t, {
      x: CONTENT_X, y: y, w: 4.5, h: 0.4,
      fontSize: 15, bold: true, color: C.accent, fontFace: "Calibri"
    });
    slide.addText(d, {
      x: CONTENT_X, y: y + 0.45, w: 4.5, h: 0.8,
      fontSize: 12, color: "#E2E8F0", fontFace: "Calibri"
    });
  });

  // Right column
  const right = [
    ["💬 桌宠聊天", "独立窗口 / 透明置顶\n连续登录亲密度 +streak"],
    ["🖥 独立窗口", "BrowserWindow + 系统托盘\n可拖拽 + 自动行为"],
    ["🔊 语音交互", "edge-tts 云端 TTS\nMediaPipe + Kalidokit"],
  ];

  right.forEach(([t, d], i) => {
    const y = 1.4 + i * 1.25;
    slide.addText(t, {
      x: CONTENT_X + 5, y: y, w: 4.5, h: 0.4,
      fontSize: 15, bold: true, color: C.gold, fontFace: "Calibri"
    });
    slide.addText(d, {
      x: CONTENT_X + 5, y: y + 0.45, w: 4.5, h: 0.8,
      fontSize: 12, color: "#E2E8F0", fontFace: "Calibri"
    });
  });

  slide.render();
}

// ============================================================
// SLIDE 7: Engineering Metrics — 工程数据
// ============================================================
{
  const slide = pres.addSlide();
  slide.background = { color: C.bg };

  slide.addText("工程实现数据", {
    x: CONTENT_X, y: CONTENT_Y, w: CONTENT_W, h: 0.6,
    fontSize: 28, bold: true, color: C.dark, fontFace: "Georgia",
    charSpacing: 1.5
  });
  slide.addShape(pres.shapes.RECTANGLE, {
    x: CONTENT_X, y: 1.1, w: 1.2, h: 0.04, fill: { color: C.accent }
  });

  // Big number cards
  const stats = [
    { n: "65", l: "API 端点", sub: "含 2 WebSocket" },
    { n: "9.1K", l: "后端代码行", sub: "FastAPI + asyncio" },
    { n: "17.5K", l: "前端代码行", sub: "自研 + Three.js 管线" },
    { n: "39", l: "颜色预设", sub: "14 发 / 15 衣 / 10 肤" },
    { n: "43", l: "3D 材质", sub: "hair28/cloth4/skin11" },
    { n: "333MB", l: "安装包", sub: "嵌入式 Python + 全依赖" },
  ];

  stats.forEach((s, i) => {
    const col = i % 3;
    const row = Math.floor(i / 3);
    const x = CONTENT_X + col * 3.2;
    const y = 1.35 + row * 2.0;

    slide.addShape(pres.shapes.ROUNDED_RECTANGLE, {
      x: x, y: y, w: 3.0, h: 1.8,
      fill: { color: C.white },
      rectRadius: 0.12,
      line: { color: C.light, width: 1 }
    });
    slide.addText(s.n, {
      x: x + 0.15, y: y + 0.1, w: 2.7, h: 0.8,
      fontSize: 38, bold: true, color: C.dark, fontFace: "Georgia",
      charSpacing: 1.5
    });
    slide.addText(s.l, {
      x: x + 0.15, y: y + 0.9, w: 2.7, h: 0.4,
      fontSize: 14, bold: true, color: C.mid, fontFace: "Calibri"
    });
    slide.addText(s.sub, {
      x: x + 0.15, y: y + 1.3, w: 2.7, h: 0.4,
      fontSize: 10, color: C.muted, fontFace: "Calibri"
    });
  });

  slide.render();
}

// ============================================================
// SLIDE 8: Tech Stack — 技术栈
// ============================================================
{
  const slide = pres.addSlide();
  slide.background = { color: C.bg };

  slide.addText("技术栈", {
    x: CONTENT_X, y: CONTENT_Y, w: CONTENT_W, h: 0.6,
    fontSize: 28, bold: true, color: C.dark, fontFace: "Georgia",
    charSpacing: 1.5
  });
  slide.addShape(pres.shapes.RECTANGLE, {
    x: CONTENT_X, y: 1.1, w: 1.2, h: 0.04, fill: { color: C.accent }
  });

  const rows = [
    ["架构",    "Electron 33 · FastAPI · SQLite 嵌入式"],
    ["后端",    "Python 3.11 · asyncio · Uvicorn"],
    ["LLM",     "DeepSeek（主）+ Ollama qwen2.5（本地降级）"],
    ["语音",    "edge-tts（TTS）· 本地 faster-whisper"],
    ["工具",    "SerpAPI · wttr.in · Python 执行"],
    ["前端",    "HTML5 · CSS3 · Vanilla JS"],
    ["3D 渲染", "Three.js · @pixiv/three-vrm（ShaderMaterial）"],
    ["视觉",    "MediaPipe · Kalidokit · VRM 模型"],
  ];

  rows.forEach((r, i) => {
    const y = 1.4 + i * 0.52;
    // Label pill
    slide.addShape(pres.shapes.ROUNDED_RECTANGLE, {
      x: CONTENT_X, y: y, w: 1.5, h: 0.4,
      fill: { color: C.light },
      rectRadius: 0.08
    });
    slide.addText(r[0], {
      x: CONTENT_X, y: y, w: 1.5, h: 0.4,
      fontSize: 12, bold: true, color: C.mid, fontFace: "Calibri", align: "center", valign: "middle"
    });
    slide.addText(r[1], {
      x: CONTENT_X + 1.7, y: y, w: 7.3, h: 0.4,
      fontSize: 12.5, color: C.text, fontFace: "Calibri", valign: "middle"
    });
  });

  slide.render();
}

// ============================================================
// SLIDE 9: Competitive & Business — 差异化
// ============================================================
{
  const slide = pres.addSlide();
  slide.background = { color: C.bg };

  slide.addText("差异化壁垒", {
    x: CONTENT_X, y: CONTENT_Y, w: CONTENT_W, h: 0.6,
    fontSize: 28, bold: true, color: C.dark, fontFace: "Georgia",
    charSpacing: 1.5
  });
  slide.addShape(pres.shapes.RECTANGLE, {
    x: CONTENT_X, y: 1.1, w: 1.2, h: 0.04, fill: { color: C.accent }
  });

  const rows = [
    ["维度",         "Character.AI", "Replika", "Echo of Her"],
    ["有记忆",       "✅ 部分",     "✅",       "✅ 深度（76 条自动抽取）"],
    ["会学习",       "❌",          "❌",       "✅ 三重学习"],
    ["人格成长",     "❌",          "✅ 简单",   "✅ S 曲线 10 阶段"],
    ["桌面宠物",     "❌",          "❌",       "✅ 3D VRM + 外观定制"],
    ["开源可复现",   "❌ 闭源",      "❌ 闭源",   "✅ MIT 协议"],
  ];

  slide._realSlide.addTable(rows, {
    x: CONTENT_X, y: 1.4, w: CONTENT_W, h: 3.8,
    fontSize: 12, fontFace: "Calibri",
    border: { type: "solid", color: "#E2E8F0", pt: 0.5 },
    align: "left", valign: "middle",
  });

  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, {
    x: CONTENT_X, y: 4.6, w: CONTENT_W, h: 0.7,
    fill: { color: C.light }, rectRadius: 0.08
  });
  slide.addText("★ 定位：第一个将「Agent 工具性」和「人格成长性」深度融合的开源框架", {
    x: CONTENT_X + 0.15, y: 4.6, w: CONTENT_W - 0.3, h: 0.7,
    fontSize: 13, bold: true, color: C.dark, fontFace: "Calibri", align: "center", valign: "middle"
  });

  slide.render();
}

// ============================================================
// SLIDE 10: Roadmap & Closing — 路线图 + 结束
// ============================================================
{
  const slide = pres.addSlide();
  slide.background = { color: C.dark };

  slide.addText("下一步", {
    x: CONTENT_X, y: CONTENT_Y, w: CONTENT_W, h: 0.6,
    fontSize: 28, bold: true, color: C.white, fontFace: "Georgia",
    charSpacing: 1.5
  });
  slide.addShape(pres.shapes.RECTANGLE, {
    x: CONTENT_X, y: 1.1, w: 1.2, h: 0.04, fill: { color: C.accent }
  });

  // Roadmap items
  const phases = [
    { p: "现在", t: "开源发布 v1.0", d: "Electron + FastAPI 完整可运行安装包" },
    { p: "Phase 2", t: "云端同步", d: "SaaS 托管 · 记忆云同步 · 多设备访问" },
    { p: "Phase 3", t: "企业 API", d: "B 端集成 · 私有化部署 · 技能市场" },
    { p: "长期", t: "多模态", d: "图片理解 · 语音情感 · Agent 自主学习" },
  ];

  phases.forEach((ph, i) => {
    const y = 1.4 + i * 0.8;
    // Timeline dot
    slide.addShape(pres.shapes.OVAL, {
      x: CONTENT_X, y: y + 0.1, w: 0.22, h: 0.22,
      fill: { color: i === 0 ? C.accent : C.mid }
    });
    // Phase label
    slide.addText(ph.p, {
      x: CONTENT_X + 0.4, y: y, w: 1.2, h: 0.35,
      fontSize: 11, bold: true, color: C.accent, fontFace: "Calibri"
    });
    // Title
    slide.addText(ph.t, {
      x: CONTENT_X + 1.7, y: y, w: 2.5, h: 0.35,
      fontSize: 14, bold: true, color: C.white, fontFace: "Calibri"
    });
    // Desc
    slide.addText(ph.d, {
      x: CONTENT_X + 1.7, y: y + 0.35, w: 7.5, h: 0.35,
      fontSize: 11, color: "#A0AEC0", fontFace: "Calibri"
    });
  });

  // Thank you line
  slide.addText("Thank you.", {
    x: CONTENT_X, y: 4.8, w: CONTENT_W, h: 0.6,
    fontSize: 24, bold: true, color: C.accent, fontFace: "Georgia",
    align: "center", charSpacing: 2
  });

  slide.render();
}

// ============================================================
// SAVE
// ============================================================
const outPath = path.join(__dirname, "project-roadmap.pptx");
pres.writeFile({ fileName: outPath }).then(() => {
  console.log("PPT saved:", outPath);
}).catch(e => console.error(e));
