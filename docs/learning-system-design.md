# 自主学习系统设计 — Echo of Her

> 目标：让她拥有**自主学习能力**——自己决定什么时候学、学什么，
> 在用户授予的部分权限内执行，全程可查、可撤销。

---

## 1. 现状盘点

### 已有（在跑的）

| 机制 | 位置 | 行为 |
|---|---|---|
| 单轮记忆提取 | `llm.extract_facts` + `/api/chat` 后台任务 | 每轮对话后 LLM 提取事实写入 `memory_facts` |
| 偏好信号学习 | `preference_learner.py` | 信号词命中 → 5 维滑块即时调整 |
| 人格成长底盘 | `persona_growth.py` | 6 维 S 曲线随亲密度推进，10 级关系阶段 |
| 技能成长 | `skill_growth.py` | PDCA 记录、经验/等级、启发式技巧注入、跨技能迁移 |
| 深度提取 | `persona_extractor.py` | 导入聊天记录时 LLM 全量分析人格/关系记忆 |

### 缺口（"假学习"的部分）

1. **提取只看单轮**：`extract_facts(user_msg, reply)` 每次只看一对消息，无法识别跨轮模式（"他连续三周周五加班"）。
2. **无巩固机制**：记忆只增不减，无去重合并、无重要度重评、无遗忘衰减，`facts_touch` 存在但没被驱动。
3. **偏好只认信号词**：用户说"太长了"会调滑块，但"她推荐的电影我都去看了"这类隐含偏好学不到。
4. **技能总结是模板**：`_maybe_optimize` 不调 LLM，技巧内容是填空句式，没有真反思。
5. **进化不解锁能力**：`EvolutionStage` 只换称号/图标/描述，没有代码路径分支。
6. **没有自主性**：所有学习都是被动挂钩在 `/api/chat` 之后，她从不主动决定"我该学点什么了"。

---

## 2. 总体架构 — 学习循环

```
            ┌──────────────────────────────────────────────┐
            │              LearningScheduler               │
            │  决定"何时学"：静默触发 / 周期触发 / 事件触发  │
            └───────┬──────────┬──────────┬────────────────┘
                    │          │          │
              对话静默5min   每日/50轮   技能执行后
                    │          │          │
                    ▼          ▼          ▼
            ┌──────────┐ ┌───────────┐ ┌──────────────┐
            │ Distiller│ │Consolidator│ │SkillReflector│
            │ 增量提炼  │ │ 记忆巩固   │ │ 技能复盘      │
            └────┬─────┘ └─────┬─────┘ └──────┬───────┘
                 │             │              │
                 ▼             ▼              ▼
            ┌────────────────────────────────────┐
            │   review_queue / draft 产出暂存区    │
            └────────────────┬───────────────────┘
                             │ AutonomyManager 按权限分流
              ┌──────────────┼──────────────┐
              ▼              ▼              ▼
          L0 自动生效     L1 生效+通知    L2 请求用户确认
              │              │              │
              ▼              ▼              ▼
        memory_facts    preference     persona / 新能力
        skill_tips      sliders        记忆删除 / 主动提问
```

所有学习产出统一走 **draft → review → active** 三段状态，写入 `learning_journal` 全程留痕。

---

## 3. 自主权限模型（"给一部分权限"）

### 三档权限

| 档 | 行为 | 例子 |
|---|---|---|
| **L0 自主执行** | 不打扰用户，直接做 | 读历史消息、提炼记忆草稿、合并相似记忆、生成技巧草稿、自评重要度 |
| **L1 生效+告知** | 自动生效，但在「学习动态」里可见 | 事实写入长期记忆、偏好滑块调整、技巧转入正式库 |
| **L2 请求确认** | 打断用户，批准才执行 | 删除/覆盖记忆、人格方向变更、解锁新技能、主动发起学习提问 |

### 权限授予存储

```sql
CREATE TABLE autonomy_grants (
    id INTEGER PRIMARY KEY,
    scope TEXT NOT NULL,          -- memory.write / preference.adjust / skill.tips / persona.shift / ...
    level TEXT NOT NULL,          -- L0 / L1 / L2
    granted_at REAL,
    expires_at REAL,              -- 可空，空=长期
    revocable INTEGER DEFAULT 1
);
```

- 首次启动给一份**默认授权包**（记忆读写 L1、偏好调整 L1、技巧库 L1、人格/删除/新技能 L2），用户可在设置页逐项调整。
- 每条学习动态展示"这次学习用了哪个权限"，随时一键回收。

---

## 4. 自主学习触发器（LearningScheduler）

| 触发器 | 条件 | 动作 |
|---|---|---|
| 静默触发 | 对话 5 分钟无新消息 | 增量提炼本轮会话（Distiller） |
| 周期触发 | 每日 或 累计 50 轮 | 记忆巩固：去重、合并、重评分、衰减（Consolidator） |
| 事件触发 | 技能执行完成 | 复盘该次执行（SkillReflector） |
| 失败聚集 | 同技能连续失败 ≥2 次 | 提高复盘深度，标记"卡点" |
| 知识空白 | 同类问题答非所问 ≥2 次（由提炼器标记） | L2：主动问用户"我想多了解一下 XX，可以问你几个问题吗" |

实现：后端一个轻量 asyncio 调度循环（挂在 `lifespan`），事件用内存队列 + SQLite 持久化上次运行时间，重启不丢。

---

## 5. 各组件设计

### 5.1 Distiller — 增量对话提炼
- 输入：上次提炼以来的新消息（按 `learning_journal.last_message_id` 增量）。
- Prompt 复用 `persona_extractor` 的维度但改为**增量模式**：只提炼"新出现的"事实/偏好/模式，附带 `evidence_msg_ids`。
- 输出进 `review_queue`（L1 权限下自动生效）。
- 与现有 `extract_facts` 的关系：单轮提取保留为"即时通道"（快、浅），Distiller 是"慢速通道"（深、跨轮）。

### 5.2 Consolidator — 记忆巩固
- **去重合并**：相似度（现有 `_similarity` + LLM 复核）→ 合并为一条，`supersedes_id` 链保留可撤销。
- **重要度重评**：被 `facts_touch` 命中的加分，长期未被引用的衰减（遗忘曲线：`importance *= 0.9^(天数/30)`），低于阈值进 `faded` 状态（不删，仅不注入）。
- **冲突检测**：新旧事实矛盾（"不吃辣" vs "最近爱上火锅"）→ 保留两条并标记，L2 询问用户或下次对话自然确认。

### 5.3 SkillReflector — 技能复盘
- 输入：技能执行的 `GrowthRecord`（计划、迭代次数、置信度、错误、最终输出摘要）。
- LLM 产出**结构化技巧**：`{situation, tip, confidence, evidence_execution_id}`，进 `skill_tips` 表（draft → active）。
- `get_optimized_prompt` 改为从 `skill_tips` 取 active 技巧注入，替换现有启发式 `_maybe_optimize`。

### 5.4 AbilityGate — 能力解锁（进化真实化）
- 每个 `EvolutionStage` 声明一组 `unlocks`，映射到具体能力分支，例如：
  - 研究员 L3：允许单轮任务内多轮搜索（search_tools 循环上限 1→3）
  - 研究员 L5：解锁来源可信度排序
  - 写作者 L4：解锁指定文风模仿
- 执行时由 `skill_executor` 查询等级决定分支，不再只是换称号。

### 5.5 人格成长增强
- S 曲线保留为底盘（保底节奏）。
- 新增**经验驱动微调**：Consolidator 统计记忆分布（如"共同经历"类记忆占比高 → sharing 维度额外 +），让人格变化真的由"聊了什么"驱动，而非只看聊了多久。

---

## 6. 数据模型变更

```sql
-- 学习日志：每次学习的完整留痕
CREATE TABLE learning_journal (
    id INTEGER PRIMARY KEY,
    sid TEXT, kind TEXT,            -- distill / consolidate / reflect / proactive
    scope TEXT,                     -- 使用的权限 scope
    input_range TEXT,               -- 涉及的消息 id 范围或执行 id
    output_summary TEXT,
    items_produced INTEGER,
    ran_at REAL
);

-- 结构化技巧库
CREATE TABLE skill_tips (
    id INTEGER PRIMARY KEY,
    skill TEXT, situation TEXT, tip TEXT,
    confidence REAL, evidence_count INTEGER DEFAULT 1,
    source_execution_id TEXT,
    status TEXT DEFAULT 'draft',    -- draft / active / retired
    created_at REAL
);

-- 待确认队列（L2 权限的产出暂存）
CREATE TABLE review_queue (
    id INTEGER PRIMARY KEY,
    sid TEXT, kind TEXT, payload TEXT,   -- JSON：待生效的记忆合并/偏好变更/人格调整
    status TEXT DEFAULT 'pending',       -- pending / approved / rejected
    created_at REAL, resolved_at REAL
);

-- memory_facts 增量字段
ALTER TABLE memory_facts ADD COLUMN confidence REAL DEFAULT 0.5;
ALTER TABLE memory_facts ADD COLUMN status TEXT DEFAULT 'active';   -- active / faded
ALTER TABLE memory_facts ADD COLUMN supersedes_id INTEGER;
```

---

## 7. 接线点

| 改动 | 文件 |
|---|---|
| `/api/chat` 流式完成后 `scheduler.notify_turn(sid)` | `src/server.py` |
| `LearningScheduler` asyncio 循环挂入 `lifespan` | `src/server.py` |
| `distill_session` / `reflect_execution` prompt | `src/llm.py`（新增） |
| 执行完成回调 `SkillReflector` | `src/skills/skill_executor.py` |
| `get_optimized_prompt` 改读 `skill_tips` | `src/skills/skill_growth.py` |
| 进化 unlocks 分支 | `src/skills/skill_executor.py` + 各技能 |
| 偏好慢速通道产出进 `review_queue` | `src/preference_learner.py` |
| 新 API：`/api/learning/journal`、`/api/learning/review`、`/api/learning/grants` | `src/server.py` |
| 设置页权限面板 + 学习动态时间线 | `index.html` / `web/settings.js`（新增） |

---

## 8. 分阶段实施

| 阶段 | 内容 | 验证方式 |
|---|---|---|
| **P1 基础循环** | LearningScheduler + Distiller 增量提炼 + 去重合并 + learning_journal | 聊 10 轮后静默 5 分钟，journal 有记录、facts 无重复 |
| **P2 复盘与权限** | SkillReflector + skill_tips + review_queue + 权限面板 UI | 跑 3 次 researcher，tips 表出现非模板技巧；回收权限后不再自动生效 |
| **P3 能力解锁** | EvolutionStage unlocks 分支（先做研究员多轮搜索） | L3 前后同一复杂查询的搜索轮数不同 |
| **P4 主动学习** | 知识空白检测 + L2 主动提问 + 遗忘曲线 + 人格经验驱动 | 构造空白话题，她主动发问；30 天未引用的记忆进 faded |

每个阶段独立可交付、可回滚（所有产出走 draft/review，不动现有即时通道）。

---

## 9. 安全原则

1. **一切可撤销**：合并有 supersedes 链，技巧有 retired 状态，人格调整有 journal 回放。
2. **默认最小权限**：未授权的 scope 一律按 L2 处理。
3. **学习不阻塞对话**：全部后台异步，任何学习失败静默降级为"不学"，绝不影响聊天。
4. **透明**：学习动态页能看到她每次学了什么、依据是什么、用了什么权限。
