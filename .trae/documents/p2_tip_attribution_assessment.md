# P2.1 / P2.2 评估：tip 采纳追踪与注入归因

- 日期：2026-11-21
- 范围：先只读评估，随后实施最小改动 A（埋点）+ B（归因报告）
- 结论：改动前 `skill_tips` 只能支撑“生成与注入”，**无法支撑采纳追踪与注入归因**；现已补上 `tip_events` 与 `tip_audit`

---

## 一、现状链路

| 环节 | 代码位置 | 实际行为 | 是否可观测 |
|---|---|---|---|
| 生成 | `src/skills/skill_reflector.py` `reflect_after_execution` | 每次技能执行结束后用 LLM 复盘；`skill.tips` 默认 L1，直接写 `status=active` | 仅 `learning_journal` 留一句摘要 |
| 存储 | `src/db.py` `skill_tips_save` / `skill_tips_load_active` | 相似度 ≥0.8 合并 `evidence_count`，否则插入；无注入/命中/采纳字段 | 是（但字段不足） |
| 注入 | `src/skills/skill_growth.py` `get_optimized_prompt` | 取 `confidence × (1 + evidence_count×0.2)` 前 5 条，拼成纯文本 `【成长经验】` | 否 |
| 调用点 | `src/skills/base_skill.py` `_get_growth_injection` | 被 `writer.py:258`、`researcher.py:568`、`coder.py:241` 调用并拼进技能 system prompt | 否 |
| 结果 | `src/server.py` step 5 `check` | 写 `thought_trace(turn_id, kind=check, score)`，低分入 `review_queue` | 是（与 tip 无关联） |

关键事实：`get_optimized_prompt` 在拼字符串时丢掉了 `t['id']`（`f"{t['tip']}..."`），因此即使在同一进程内，也无法知道本轮注入了哪几条 tip。

---

## 二、数据现状快照（echo.db）

```
skill_tips: 19 条，全部 active；researcher 15 条，writer 4 条
evidence_count: 全部为 1
confidence: 0.40 ~ 0.86
source_execution_id: 全部 NULL
review_queue: skill_tip 类型 0 条（仅 low_score_trace 21 条 pending）
```

补充：`source_execution_id` 从未被赋值（`reflect_after_execution` 调 `skill_tips_save` 时未传），这条关联链路实际是空的。

---

## 三、P2.1 采纳追踪的缺口

1. **没有注入记录**
   - `skill_tips_load_active` 返回 `id`，但 `get_optimized_prompt` 只使用 `tip/situation`，id 被丢弃。
   - 没有任何表或日志记录“某轮注入了哪几条 tip”。

2. **没有结果关联**
   - `reflect_after_execution(skill_name, success, confidence, iterations, refine_count, duration, error)` 不含 `sid` 与 `turn_id`。
   - `route_and_run(sid, message)` 不含 `turn_id`；`SkillContext` 只有 `session_id`。
   - `thought_trace` 有 `turn_id` 与 `check.score`，但技能内部 system prompt 不进入 trace，两侧没有可 join 的键。

3. **没有采纳指标**
   - `evidence_count` 是“相似 tip 合并次数”，不是使用次数。
   - 缺注入次数、通过率、采纳率、最近注入时间。

4. **测试流量会写入生产表**
   - 复盘在 `base_skill.execute` 中无条件触发，不区分会话来源。
   - 库中 #14–#19 的内容（“成功+高置信度+仅 1 次迭代+零修正+耗时极短”）与重放/缓存命中场景一致，说明已有测试流量生成的 tip 混入。

---

## 四、P2.2 注入归因的缺口

1. **没有开关**
   - tip 被写死在技能 system prompt 内，没有“禁用 tips”的路径，无法做同 query 的有/无对照。
   - 现有 M2 的 `src/tools/causal_audit.py` 只覆盖 chat 层的参考资料/偏好/关系段，不覆盖技能 prompt 内的 tips。

2. **跨技能迁移不可归因**
   - `skill_growth.get_cross_skill_tips` 读取内存中的 `_optimizations[].learned_tips`，与 DB 的 tip 无关，且不持久化。

3. **观测不等于因果**
   - 即使补上注入记录，按置信度排序选 tip 本身存在选择偏差；只能得到“相关”，不能直接得到“tip 带来了提升”。真因果需要消融实验。

---

## 五、附带发现（会影响 tip 质量，但不阻塞归因实施）

1. **近重复挤占前 5**
   - #10 / #13 / #17 / #19 语义高度重合，0.8 的字符相似度阈值拦不住改写式重复。
   - 前 5 名可能全部是同一类“元观察”，而不是可执行技巧。

2. **置信度只升不降**
   - 只有人工审核会改状态；`skill_tip` 审核项为 0 条，因此 tips 一旦 active 就永久生效。

3. **部分 tip 描述的是复盘器自身**
   - 例如“把修正次数/迭代上限作为收敛判据”，属于执行统计的解读，不是可迁移的操作建议。

---

## 六、最小改动方案（A/B 已实施，C/D 未实施）

### A. 埋点（不改行为）

1. 新增表：

```sql
CREATE TABLE IF NOT EXISTS tip_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id TEXT NOT NULL,
    sid TEXT NOT NULL,
    skill TEXT NOT NULL,
    tip_id INTEGER NOT NULL,
    event TEXT NOT NULL,          -- injected / outcome
    score REAL,
    detail TEXT,
    created_at REAL
);
CREATE INDEX IF NOT EXISTS idx_tip_events_tip ON tip_events(tip_id, event);
CREATE INDEX IF NOT EXISTS idx_tip_events_turn ON tip_events(turn_id);
```

2. `route_and_run(sid, message, turn_id=None)`，把 `turn_id` 放进 `ctx.extra`。
3. `_get_growth_injection(ctx)` 使用带 id 的加载函数，逐条写 `injected` 事件（writer/researcher/coder 各改一行调用）。
4. `check` 落库后，按 `turn_id` 为当轮注入的 tip 补写 `outcome`（带 score / status），不触碰判分与复盘。

### B. 归因报告（只读）

新增 `src/tools/tip_audit.py`，输出 `reports/p2_tip_audit_<ts>.json`：

- 每条 tip：注入轮数、有结果轮数、通过率（score ≥0.6）、平均分、最近注入时间
- 与“同技能零注入轮次”的基线差值
- 零注入、零采纳、近重复提示清单

### C. 隔离测试流量（已实施）

- `base_skill.execute` 把 `ctx.session_id` 传给 `schedule_reflection` / `reflect_after_execution`。
- `skill_reflector.should_reflect` 跳过 `replay-` / `m2-` / `p2-live-` 前缀会话，不再生成 tip。

### D. 可选：真消融

- 增加进程级开关（如 `ECHO_DISABLE_SKILL_TIPS=1`），单独起后端跑同一批 query 的有/无 tips 对照，再复用 judge 分数比较。

---

## 七、验收口径（实施时）

1. 任一 `turn_id` 能查到本轮注入的 `tip_id` 列表，并能 join 到 `check.score`。
2. 报告能给出每条 tip 的注入次数、通过率、与零注入基线的差值。
3. 若采纳 C：重放批次不再新增 tip，`skill_tips` 不再被测试流量污染。
4. 不改现有注入排序与判分阈值；tip 清理仅按用户明确指令执行。

---

## 八、本轮明确未做

- 未修改 `review_queue`、历史判分或其他学习数据
- 未实施 D（进程级消融开关）

---

## 九、实施记录（2026-11-21）

### 已落地

| 文件 | 改动 |
|---|---|
| `src/db.py` | 新增 `tip_events` 表（`turn_id/sid/skill/tip_id/event/score/detail`）与唯一索引；新增 `tip_events_save_injected` / `tip_events_save_outcome` / `tip_events_turn` |
| `src/tip_tracking.py`（新增） | 用 contextvar 把 `route_and_run` 的 turn 绑定到技能执行；`record_injection` 写注入事件，无上下文或技能不匹配时静默跳过 |
| `src/skills/skill_growth.py` | `get_optimized_prompt` 选中 DB tips 时调用 `record_injection`，把 tip_id 写入事件 |
| `src/skills/skill_router.py` | `route_and_run(..., turn_id=None)`，执行技能前后 bind/reset turn 上下文 |
| `src/server.py` | 调用路由时传入 `turn_id`；`check` 判分后为当轮注入的 tip 补写 `outcome` |
| `src/tools/tip_audit.py`（新增） | 只读归因报告：每条 tip 的注入轮数、有结果轮数、通过率、平均分，以及同技能零注入基线 |
| `tests/test_tip_events.py`（新增） | 7 条：注入幂等、outcome 只写已注入 tip、无上下文不写、绑定后写入、turn 穿过 `wait_for`、判分后写 outcome、报告聚合 |
| `src/skills/skill_reflector.py` | 新增 `TEST_SID_PREFIXES` / `should_reflect`；`reflect_after_execution`、`schedule_reflection` 增加 `sid`，测试批次直接跳过 |
| `src/skills/base_skill.py` | 成功与失败两条路径都把 `ctx.session_id` 传给复盘 |
| `tests/test_reflector_skip.py`（新增） | 3 条：前缀判定、测试批次不调 LLM、真实会话仍复盘 |

### 验证

- `python -m pytest tests -q` → **91 passed**
- 对真实 `echo.db` 执行一次 `init_db()`（只加表），再运行 `python -m src.tools.tip_audit --days 90`：
  - 基线：coder 19 轮 / 通过率 0.947 / 均分 0.968；researcher 38 轮 / 0.658 / 0.754；writer 32 轮 / 0.812 / 0.842
  - 窗口内注入记录为 0，19 条 active tip 全部列为“零注入”（埋点从本次开始生效）
  - 报告：`reports/p2_tip_audit_20261121_142315.json`
- 复盘跳过端到端验证：用 `replay-p2-verify-01` 跑一次 researcher 真实对话，返回正常；`skill_tips` 数量 20 → 20，未生成新 tip。随后按用户要求清理全部存量 tip 与关联事件；清理后两表为空，P2.4 又新增 3 条不参与注入的 draft（见下节）。

### 采样记录（2026-11-21，6 条真实对话）

批次 `p2-live-20261121-01..06`，每条独立 sid，后端跑最新代码：

| 用例 | 触发技能 | 首字 | 判分 | 注入 / 结果事件 |
|---|---|---|---|---|
| 今天北京天气 | researcher | 19.44s | 0.95 pass | 5 / 5 |
| 光速是多少 | researcher | 5.97s | 0.90 pass | 5 / 5 |
| Python 3.13 新特性 | researcher | 6.30s | 1.00 pass | 5 / 5 |
| 整理列表推导式优点 | writer | 7.47s | 0.95 pass | 4 / 4 |
| 秋天小短文 | writer | 9.68s | 0.90 pass | 4 / 4 |
| 判断回文函数 | coder | 2.40s | 1.00 pass | 0 / 0（coder 无 active tip） |

- 6/6 pass，注入链路（`injected`）与判分回写（`outcome`）均正常。
- 当天 researcher 基线 20 轮 / 45%，包含历史低分 replay 与 M2 干预轮，**不能当作干净对照**；本批仅证明埋点可用，不构成 tip 有效的证据。
- 在先删除 tip #20、#10、#11、#12 后，剩余 16 条 tip 已按用户要求全部清理，并清空剩余 56 条 `tip_events`（28 条 `injected` / 28 条 `outcome`）。清理后两表为空；当前有 P2.4 的 3 条已审核 active tip，`tip_events` 仍为 0。

### P2.4 非争议低分候选生成（2026-11-21）

- 当前没有新的自然用户低分，因此只使用人工复核过的原始非争议样本 #2、#3、#5；判分争议 #1 明确排除。
- 新增 `src/llm.reflect_low_score_review`：输入用户请求、最终回复、参考产出与已确认问题，不输入耗时/迭代指标；提示词禁止生成样本特定编号、未核实 URL 或 judge 调整建议。
- 新增 `src/tools/tip_candidates.py`：必须显式传 `--case-id`，每条最多生成 1 条，固定保存为 `draft` 并新增 `review_queue(skill_tip)`；同一来源重复运行返回 `duplicate`，不改原 low_score_trace。
- 新增 `tests/test_tip_candidates.py`：覆盖提示词输入、draft 隔离、原记录不变、来源去重与无候选场景。

| tip | 审核 review | 来源 | 技能 | 候选规则摘要 |
|---:|---:|---:|---|---|
| #21 | #22 | 低分 #2 | coder | 用户要求写代码时直接交付完整可运行代码，不用思路或追问替代 |
| #22 | #23 | 低分 #3 | researcher | 官方来源请求优先查官方站，只使用本轮核实链接；缺失时明确说明，不猜 URL |
| #23 | #24 | 低分 #5 | researcher | 保留本轮资料的实际引用编号和可定位来源，不沿用其他样本编号 |

初稿里 researcher 的样本特定 `[8]/[2]` 示例与“未核实也提供页面路径”已人工修正，对应 draft 与新审核 payload 同步更新。生成时三条审核记录均为 `pending`，`source_review_id` 分别指向 #2/#3/#5。

生成时验证：原 21 条 low_score_trace 全部仍为 pending；active tip=0、tip_events=0；全量测试 **95 passed**。归因报告 `reports/p2_tip_audit_20261121_203251.json` 确认生成阶段无注入。

#### 人工审核结果

| review / tip | 决定 | 审核理由 |
|---|---|---|
| #22 / tip #21 | approved → active | 来源是明确代码交付缺陷；规则可复用，并补充必要输入输出与解释位置 |
| #23 / tip #22 | approved → active | 已移除未核实路径建议；包含检索期官方源定向与禁止猜测 URL，来源安全 |
| #24 / tip #23 | approved → active | 不含样本特定编号，只保留本轮资料引用，可减少笼统来源表述 |

三条均与现有硬规则存在一定重叠，但补充了更具体的执行细节，因此允许进入小流量验证；**审核通过不代表已经证明有增益**。决定与理由已写入 `learning_journal`，review #22–#24 均为 approved，tip #21–#23 均为 active。原 21 条 low_score_trace 的状态与 payload 未改。

审核后运行 `reports/p2_tip_audit_20261121_204002.json`：三条 active tip 均为零注入，`tip_events=0`，尚未积累效果数据。

### P2.3 有/无 tips 小流量对照（2026-11-21）

实现：`skill_growth.learning_tips_enabled` 读取 `ECHO_LEARNING_TIPS`；为 0 时直接返回 base prompt，跳过 DB tips、旧启发式经验与跨技能经验，不修改 active 状态。`src/tools/tip_ab_test.py` 通过两个真实 HTTP 后端做同请求配对、交错顺序、check 等待、路由/注入校验和无效轮次排除。

- control：17581，`ECHO_LEARNING_TIPS=0`；treatment：17580，为 1。
- 4 个任务×2 轮×2 臂，共 16 请求，sid 均带 `p2-live-`，复盘隔离继续生效。
- `coder-sorted` 的 4 轮都被路由为“不动手（直接对话）”，没有技能 check，不属于 tips 对照，全部排除。
- 剩余 12 轮路由正确，control 全部零注入，treatment 全部按技能注入，`invalid_assignment=[]`。

| 有效轮次 | control | treatment | 差值 |
|---|---:|---:|---:|
| 总体通过率 | 6/6 = 100% | 6/6 = 100% | 0 |
| 总体均分 | 0.9750 | 0.9667 | -0.0083 |
| coder 均分（各 2 轮） | 1.0000 | 1.0000 | 0 |
| researcher 均分（各 4 轮） | 0.9625 | 0.9500 | -0.0125 |
| 平均首字秒数 | 3.694 | 3.906 | 样本太小，不作延迟结论 |

配对分数差：coder-count 为 0、0；research-cache 为 +0.10、-0.05；research-sort 为 -0.10、0。researcher 一轮为正、两轮为负、一轮持平，方向混合。treatment 也曾遗漏 URL，control 也曾出现可追溯性问题，说明现有 tips 没有稳定消除目标缺陷。

结论：本轮没有观察到通过率或分数增益，不能证明 tips 有效，也不足以据小样本证明有害。tip #21–#23 保持 active，不在本阶段自动退休，交由 P2.5 统一决定。

数据完整性：写入 10 条 `injected` + 10 条 `outcome`；`skill_tips` 仍为 3 条 active；review_queue 仍只有原 21 条 pending low_score_trace 与 3 条 approved skill_tip；实验批次 reflect=0。全量 **99 passed**，两个后端均已停止。

报告：`reports/p2_tip_ab_20261121_205917.json`（已按有效集重算）与 `reports/p2_tip_audit_20261121_210145.json`。

#### 第二轮与两轮合并（GATE 修复后）

第二轮使用相同 4 任务×2 轮×2 臂，16 轮全部进入 coder/researcher 技能，`invalid_routing=[]`、`invalid_assignment=[]`，此前排除的 coder-sorted 已正常纳入。

| 指标 | 第二轮 control | 第二轮 treatment | 两轮合并 control | 两轮合并 treatment |
|---|---:|---:|---:|---:|
| 有效轮次 | 8 | 8 | 14 | 14 |
| 通过率 | 100% | 100% | 100% | 100% |
| 总体均分 | 0.9563 | 0.9625 | 0.9643 | 0.9643 |
| coder 均分 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| researcher 均分 | 0.9125 | 0.9250 | 0.9375 | 0.9375 |

第二轮总体差值 +0.0062，但首轮为 -0.0083；14 个有效配对的差值均值为 **0**。因此两轮合并仍没有观察到分数增益，延迟方向也跨轮不一致，不作延迟结论。

定向质量信号：第二轮 research-cache 有 tips 组两轮都给出 URL，对照组两轮都只有文档名称或泛称来源，两个配对各 +0.05；research-sort 有 tips 组仍用第三方编号 [4] 支撑官方论断，两个配对分别为 0、-0.05，说明 tip #23 未稳定解决引用约束。

第二轮新增 12 条 injected+12 条 outcome，active tip 仍为 3，review_queue 仍为 21 条 pending low_score_trace+3 条 approved skill_tip，reflect=0。两个后端均已停止。

报告：`reports/p2_tip_ab_20261121_212255.json`、`reports/p2_tip_ab_combined_20261121_212255.json`、`reports/p2_tip_audit_20261121_212418.json`。

### P2.5 tips 收敛（2026-11-21）

本轮不把两轮零增益机械解释为“tips 无效”，而以内容重叠、规则冲突和 prompt 污染风险作为收敛依据：

| tip | 决策 | 理由 |
|---|---|---|
| #21 coder | retired | 完整可运行代码、必要输出和最终代码块已由 coder 纯代码生成约束及确定性最终交付链覆盖；“代码后解释”还与内部纯代码约束重叠 |
| #22 researcher | 保留为合并后唯一 active | 吸收 #23 的同轮引用要求，统一官方源定位、同轮编号/标题/URL、禁止猜测与第三方冒充官方来源 |
| #23 researcher | retired（并入 #22） | 与 #22 同属来源忠实性规则，分条同时注入重复占用 prompt，且小流量中未稳定消除引用问题 |

合并后 #22 的 `evidence_count=2`、`confidence=0.9`，适用场景扩展为需要查证、比较或提供可核验来源的检索任务。#21/#23 只改状态为 retired，原始文案、来源 review ID 和历史事件均保留。

实现：

- `src/tools/tip_converge.py`：显式 ID、必填人工理由、dry-run、前后快照；不根据分数自动退休，不修改 review_queue、tip_events 或 thought_trace。
- `db.skill_tips_merge`：校验同技能 active，在单事务内更新 keep 并退役 drop；累计两边 evidence_count，confidence 取较高值。
- `MAX_TIP_INJECTIONS_PER_SKILL=3`：数据库加载层统一限额，`get_optimized_prompt` 不再显式请求 5 条。

验证与数据完整性：专项 **11 passed**，全量 **110 passed**。当前只有 #22 active；review_queue 仍是 21 条 pending low_score_trace + 3 条 approved skill_tip，tip_events 仍是 24 injected + 23 outcome，thought_trace 仍是 1459 条，learning_journal 只新增 2 条 converge 留痕。

**归因边界**：`p2_tip_audit_20261121_213956.json` 中 #22 的 8 次注入和 8 次结果都发生在文案合并前，只代表旧 #22，不能作为合并后规则的效果证据。后续需要新真实样本验证，research-sort 的引用问题不能宣称已经修复。

报告：`reports/p2_tip_convergence_20261121_213923.json`、`reports/p2_tip_audit_20261121_213956.json`。

### M2b 学习型注入复验（2026-11-21）

#### memory：合格受控样本 3/3 显示因果

`causal_audit` 新增 memory 单成分干预：只移除 `你记得：` 段，目标不存在时返回空，不回退到偏好或关系段。最终有效样本为 `m2b-memory-20261121-d/e/f`，其人物资料是虚拟受控信息，但 facts 均经真实 `/api/chat` 和后台提取链路生成，不是手工 INSERT，也不冒充自然用户数据。

采样时每轮使用唯一隔离回复，刷出原始事实及含事实的中间回复，同时避免达到滚动摘要阈值。最终 turn `d6a2942be5c9`、`02de40043f2a`、`6c44d108182f` 均满足：有 memory 注入、最近历史无事实、其它 system 段无事实。温度 0 下执行 1 次移除 + 2 次不变对照，3 条均为两个对照 SAME、移除后 DIFF，故记为 **3/3 causal、3/3 controls_stable**。

早期 a/b/c 样本仍有历史回复或滚动摘要泄漏，`m2b_memory_20261121_221232.json` 的 0/3 只是无效试跑，不能作为 memory 无效证据，也不与有效报告混合计算。

报告：`reports/m2b_memory_20261121_valid.json`。

#### 合并后 tip #22：分组有效，但未显示总体增益

`tip_ab_test` 新增 `--case`，本轮只运行 `research-sort`、`research-cache`，不把已无 active tip 的 coder 误记为分组异常。treatment=17580 正常开启 tips，control=17581 设置 `ECHO_LEARNING_TIPS=0`；2 案例×2 次×2 臂共 8 请求，全部路由至 researcher，`invalid_routing=[]`、`invalid_assignment=[]`，treatment 仅注入 #22，control 无注入。

| 指标 | control | treatment |
|---|---:|---:|
| 有效轮次 | 4 | 4 |
| pass | 2/4 | 2/4 |
| 平均分 | 0.700 | 0.675 |
| 平均首字秒数 | 4.945 | 4.879 |

配对差：research-sort 为 +0.10、0；research-cache 为 -0.10、-0.10。后者两臂均未取得 MDN 官方页面，低分主因是检索召回与必要来源缺失，提示词不能凭空补足来源。本轮不能证明 #22 有总体增益，也不足以证明有害；不自动晋升、合并或退休，不与合并前 #22 事件混合归因。延迟样本不足，不作延迟结论。

报告：`reports/m2b_tips_20261121_a.json`。

#### persona 与数据完整性

- `persona_profile=0`，没有由聊天记录导入流程产生的学习型 persona；默认 `【关于你们的关系】` 已在首轮 M2 覆盖，不重复包装成 M2b 成果。学习型 persona 仍是明确验证缺口。
- #21/#23 保持 retired，#22 保持 active，evidence_count=2、confidence=0.9；本批新增 #22 的 4 条 injected + 4 条 outcome，五类 trace 各 8 条，reflect=0，未生成新 tip。
- review_queue 现有 25 条 pending low_score_trace：历史 21 条未改状态或 payload，新增 #25–#28 来自本批 4 个 research-cache 低分；3 条 approved skill_tip 不变。
- 专项 9 passed，全量 **112 passed**；两个实验后端均已停止。

### 后续

1. 继续在真实使用中观察合并后的 #22，优先解决 research-cache 的 MDN 检索召回，再评估 tip 是否能改善最终转述；后续对照不混入历史 replay/M2 基线或合并前 outcome。
2. `coder-sorted` 漏判已修复：GATE_CUES 补齐 `函数/脚本/调试/算法/文案/邮件`，新增 RULE_MAP 全 cue 一致性与情绪 veto 测试。原请求第二次真实复放已恢复 coder act/observe/check 和 score=1.0；首次复放因 LLM 21.2s 超过 20s 技能超时而回退，超时配置未改，仍作为尾延迟问题单独观察。历史 4 轮直接对话继续排除，不回填分数。
3. memory 结果只代表本轮 3 条受控样本；persona 与偏好段自然样本仍不足，需有真实学习数据后复验。coder 20 秒技能超时继续单独观察，P3 可独立并行，P4 继续锁定。

### 检索修复后的 #22 复验（2026-11-22）

前述 research-cache 卡在官方页面召回，本次先修检索再复验。

**检索根因与修复**：

- `user_requires_official_source` 未覆盖「给出来源」，且「MDN」不算点名站点 → 官方补查从未执行；
- 补查形式为「整句中文 + `site:`」，实测 Google 忽略站点限定，返回 testerhome/tistory 等无关站点；
- 改为「技术关键词 + site:域名」（剥括号、去品牌名与泛词），并过滤 `google.com/goto` 跳转链。

验证：research-cache 单跑 `official_required=True`、`official_found=True`，来源为 MDN 英文版 + 中文版；全量 115 passed；提交 `82312d8`。

**新批次结果**（`reports/m2b_tips_20261122_a.json`，batch `m2-tips-20261122-a`）：

| 指标 | control | treatment |
|---|---:|---:|
| 有效轮次 | 4 | 4 |
| pass | 4/4 | 4/4 |
| 平均分 | 0.975 | 0.9875 |
| 平均首字秒数 | 8.73 | 8.08 |

配对差：research-cache `+0.05 / 0`，research-sort `0 / 0`；`invalid_routing`、`invalid_assignment` 为空；8 条回复均带官方来源。

**归因边界**：

- 与上一批（两臂 50%、0.700/0.675）不可合并：检索链路已变，属新条件下的独立样本；
- 分数跃升可由检索修复单独解释，不能归功于 #22；+0.05 的差异来自一次轻微冗余扣分，属判分噪声；
- 结论：仍不能证明 #22 有总体增益，也不足以证明有害；保持 active，不晋升、不合并、不退休。

**完整性**：#22 新增 4 injected + 4 outcome（全部 pass），`skill_tips` 仍 3 条，#21/#23 retired，review_queue 25 条 pending 未变，memory_facts 39，未生成新 tip。

**副作用**：research-cache 首轮 17–21s，二次约 5s（检索缓存）。官方补查带来一次额外搜索，是新增的延迟来源。


