# Echo of Her
> 桌面 AI 伴侣 — 她的回响

一个会思考、会学习、会成长的 AI 女孩。基于 **FastAPI + 原生 Web 前端 + Electron 桌面壳**，集成 3D 形象、语音对话、技能系统（Agent 内核）、持久记忆、人格成长与情绪感知。

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | FastAPI（Python 3，67 个 API，含 2 个 WebSocket） |
| LLM | DeepSeek API（优先）/ Ollama 本地（备用，自动降级） |
| TTS | edge-tts（8 种中文音色，SSE 逐句流式） |
| STT | 本地 Whisper（faster-whisper + huggingface-hub） |
| 前端 | 原生 HTML/CSS/JS（无构建步骤，直接运行） |
| 3D | Three.js + VRM 模型 + 粒子特效 |
| 桌面壳 | Electron（无边框悬浮窗 + 系统托盘） |
| 存储 | SQLite（echo.db） |

## 快速开始

### 前置要求
- Python 3.8+
- Node.js 18+（仅 Electron 桌面模式需要）
- DeepSeek API Key（推荐）或 Ollama 本地模型

### 启动后端

```bash
# 1. 安装 Python 依赖
pip install -r requirements.txt

# 2. 配置 API Key（复制 .env.example 为 .env 并填入 DEEPSEEK_API_KEY）

# 3. 启动服务
python -m uvicorn src.server:app --host 127.0.0.1 --port 8080

# 4. 打开浏览器
# http://localhost:8080
```

**API 文档**：启动后访问 `http://localhost:8080/docs`

### Electron 桌面模式

```bash
cd electron-app
npm install
npm start
```

## 项目结构

```
echo-of-her/
├── src/                        # Python 后端
│   ├── server.py               # FastAPI 入口 + 全部 API 路由
│   ├── llm.py                  # LLM 适配（DeepSeek/Ollama 自动降级）
│   ├── db.py                   # SQLite 数据层
│   ├── tts.py / stt.py         # 语音合成 / 语音识别
│   ├── emotion.py              # 摄像头情绪感知
│   ├── persona_growth.py       # 人格成长引擎（6 维度 S 曲线 + 10 关系阶段）
│   ├── preference_learner.py   # 用户偏好学习（5 维画像）
│   ├── persona_extractor.py    # 聊天记录 → 人格提取
│   ├── chat_parser.py          # 聊天记录导入解析
│   ├── config.py               # 配置（自动加载 .env）
│   └── skills/                 # 技能系统（Agent 内核）
│       ├── base_skill.py       # 技能基类（PDCA 自循环）
│       ├── skill_growth.py     # 成长引擎（经验/等级/技巧/进化）
│       ├── skill_manager.py    # 技能管理器
│       ├── task_planner.py     # LLM 任务规划（DAG）
│       ├── skill_executor.py   # DAG 执行引擎
│       ├── search_tools.py     # SerpAPI / 本地 / 维基百科搜索
│       └── skills/             # 已实现技能：研究员 / 写作 / 代码工程师
├── web/                        # 前端页面（对话/记忆/技能/人格/设置/桌宠）
├── electron-app/               # Electron 桌面壳
├── pet-standalone/             # 独立桌宠窗口
├── sync-server/                # 同步服务
├── assets/                     # 音色样本、图标、MediaPipe、桌宠精灵图
├── models/                     # VRM/GLB 3D 模型
├── docs/                       # 功能清单与规划文档
├── _archive/                   # 历史归档（不再维护）
│   ├── *.py / *.cjs            #   调试与修复迭代脚本（69 个）
│   └── screenshots/            #   调试用截图（42 张）
├── server.py                   # 向后兼容入口（转发到 src.server）
└── echo.db                     # SQLite 数据库（运行时生成）
```

## 核心功能

- **对话系统**：SSE 流式回复、语音对话（TTS 逐句播放 + STT）、后台打断监听、主动关心（情绪低落/长时间沉默触发）
- **技能系统**：3 个技能（研究员 / 写作 / 代码工程师），PDCA 自循环（构建 → 执行 → 5 维验证 → 自动修正），LLM 规划 DAG 多技能协作
- **技能进化**：每技能 4 阶段蜕变（名称/图标/能力解锁），经验值 + 学到的技巧自动注入 Prompt
- **人格成长**：6 个成长维度随亲密度 S 型曲线渐变，10 级关系阶段（初识 → 永恒），永久持久化
- **偏好学习**：5 维用户画像，明确反馈（±8）+ 风格匹配（±1~3）双通道渐变学习
- **记忆系统**：4 层记忆（身份/对话/事实/关系），每轮对话后自动提取事实，支持聊天记录导入提取人格
- **情绪感知**：摄像头表情分析 + 对话文本情绪追踪，驱动 3D 表情、灯光与粒子共鸣场
- **3D 桌宠**：VRM 模型渲染、自动眨眼、viseme 口型同步、粒子角色模式、动作系统

## 配置

在 `.env` 中配置（参考 `.env.example`）：

```
DEEPSEEK_API_KEY=sk-...
LLM_BACKEND=deepseek        # 或 ollama
```

更多常量（音色表、Ollama 地址、情绪检测间隔等）见 `src/config.py`。

## 许可

MIT
