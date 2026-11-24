# P4 零副作用准备（能力获取）

- 日期：2026-11-23
- 状态：准备稿。**不新增任何真实副作用**：不接外网、不写工作区外文件、不执行代码、不调整授权级别、不改历史学习数据。
- 目标：把「P4 一旦解锁就需要的东西」先定义清楚，等门禁通过后直接按清单落地。

---

## 一、门禁现状（2026-11-23 快照）

| 门禁 | 判定 | 证据 |
|---|---|---|
| tips 数量收敛 | ✅ | 3 条全部 retired、0 条 active（#22 经三轮对照无增益，人工退休并留痕）；注入上限 3 |
| M2 达成 | ✅（带口径） | 记忆型 3/3 因果达成；persona 型记机制验证通过、自然有效性转观察指标；详见主文档「M2 验收口径定案（2026-11-23）」 |
| M3 达成 | ✅（机制闭环） | 真实失败归因到具体 tip（outcome 0 分）；坏 tip 每 6 小时自动降级为 draft（生产口径、可恢复，`4c9db58`）；三轮对照后无有效 tip，不宣称成功率提升 |
| P0 误触发率稳定为 0 | ✅（回归固化） | 30 条闲聊复验 0 误触发并固化为回归测试；重问识别 20/20 标注对、真实链路归因落库（`1eb03f3`）；自然流量持续观察 |

**结论：四项门禁均已具备实测证据；29 条历史 `low_score_trace` 已于 2026-11-23 人工结案（approved，payload 未改，留痕 `converge/review.low_score_trace`），待审队列清零。可进入第五节 dry-run 演练。**

---

## 二、现有基础设施盘点（可直接复用）

| 模块 | 位置 | 现状 | P4 可复用点 |
|---|---|---|---|
| 授权级别 | [db.py](file:///e:/Trae%20CN/project/temp_20261115_01/echo-of-her-public/src/db.py#L226-L235) | 8 个 scope：`memory.write`/`preference.adjust`/`skill.tips`/`learning.autonomous` 为 L1；`persona.shift`/`memory.delete`/`proactive.ask`/`action.create` 为 L2；**未授权一律按 L2** | 新能力直接挂 scope，不另造权限系统 |
| L2 分流 | [skill_reflector.py](file:///e:/Trae%20CN/project/temp_20261115_01/echo-of-her-public/src/skills/skill_reflector.py#L40-L55)、[learning_scheduler.py](file:///e:/Trae%20CN/project/temp_20261115_01/echo-of-her-public/src/learning_scheduler.py#L259-L294)、[action_learner.py](file:///e:/Trae%20CN/project/temp_20261115_01/echo-of-her-public/src/action_learner.py#L129-L131) | L0/L1 直接生效，L2 进 `review_queue` 等确认 | 声明式编排产物走同一队列，无需新 UI |
| 待审队列 | `/api/learning/review`、`review_queue_resolve` | 支持 approved/rejected，只改状态与 `resolved_at` | P4 编排草案天然是"待审项" |
| 快照/回滚 | [snapshots.py](file:///e:/Trae%20CN/project/temp_20261115_01/echo-of-her-public/src/snapshots.py#L15-L20) | 覆盖 `user_profile`、`memory_facts`、`persona_profile`、`autonomy_grants`、`skill_tips` + `assets/actions`，保留最近 20 份 | 能力上线前的统一回滚闸门 |
| 来源守卫 | `src/source_guard.py` | 流式阶段拦截资料外 URL/引用编号，未核实链接加标记 | 外部检索类能力的输出合规基线 |
| 技能路由 | `src/skills/skill_router.py` | 当前 `rules` 模式，关键词 + 置信度，默认不动手 | 能力编排的触发入口，不替换 |
| 既有技能 | `researcher` / `writer` / `coder` | 已注册 3 个技能，有执行/复盘/指标链路 | 编排只组合它们，不生成任意 Python |
| 学习日志 | `learning_journal` + `/api/learning/journal` | route/distill/consolidate 均有记录 | 能力调用审计的落点 |

---

## 三、P4 候选能力清单与风险分级

等级：低 = 本地可逆；中 = 产生外部请求但无写权限；高 = 对外产生不可逆影响。

| 能力 | 现状 | 启用所需 | 风险 | 建议默认 | 回滚手段 |
|---|---|---|---|---|---|
| 声明式技能编排（JSON 组合既有技能） | 未实现 | `validate_spec` + 重试 + grants 接入 | 低 | L2，先审后跑 | 删除编排规格行，恢复快照 |
| 只读网页检索（SerpAPI/Google） | 已在 researcher 内使用 | 额度与超时治理 | 中 | L1 只读 | 无需回滚，结果不入库 |
| 只读网页抓取（指定 URL） | 已有 URL 校验/守卫 | 域名白名单 + 大小/超时上限 | 中 | L2 | 不落盘即无残留 |
| 工作区内文件写入 | 无 | 目录白名单 + 大小上限 + 覆盖确认 | 中 | L2 | 快照恢复 / git 回退 |
| 代码执行沙箱 | **明确不做**（红线） | — | 高 | 禁止 | — |
| 任意 Python 代码生成 | **明确不做**（红线） | — | 高 | 禁止 | — |
| 消息/日程外发 | 无 | 外部账号授权、发送前确认、频率限制 | 高 | 门禁通过后再议 | 不可撤回，只能事前确认 |
| 支付/账户类操作 | 无 | 不纳入 P4 范围 | 高 | 禁止 | — |
| 修改自身代码 | **红线禁止** | — | 高 | 禁止 | — |

---

## 四、权限矩阵（建议）

| 能力 | 触发者 | 建议级别 | 审计要求 |
|---|---|---|---|
| 编排草案生成 | 学习调度器 / LLM | L2 | 写入 `review_queue`（kind=`skill_orchestration`） |
| 编排执行 | 用户确认后 | L2 | `learning_journal` 记 scope、技能链、耗时、结果 |
| 只读检索/抓取 | 技能运行时 | L1 | 记 query、域名、命中数；不落原文 |
| 工作区写文件 | 技能运行时 | L2 | 记路径、大小、操作类型，执行前自动快照 |
| 外发类能力 | 任意 | 暂停 | 门禁未过不定义 scope |

原则：**没有对应 scope 的能力一律不可调用**；`grants_get` 的默认 L2 行为保持不变。

---

## 五、回滚预案（逐项可验证）

| 对象 | 回滚动作 | 验证方法 |
|---|---|---|
| tip 变差 | `skill_tips.status → retired`，保留证据 | `skill_tips_list(skill=...)` 不再含该条 |
| 人格偏移 | `persona_profile` 快照恢复；offset 历史可追溯 | `/api/persona/prompt` 前后 diff |
| 记忆污染 | 依赖 `supersedes_id` 链回退 | `facts_list_active` 计数与内容核对 |
| 新动作 | 删除 `assets/actions/<name>.json` 并重载 manifest | 动作列表不含该项 |
| 授权误调 | `autonomy_grants` 改回 L2 或快照恢复 | `/api/learning/grants` 显示 L2 |
| 整体回退 | `snapshots.create()` 事前留档 → 恢复 state.json + actions | 五表行数与内容一致 |

---

## 六、Dry-run 演练清单（全程零副作用）

1. 用现有 `validate_spec` 校验一份"researcher → writer"编排 JSON，不执行。
2. 用 mock 的检索结果跑一遍编排分发，只输出调用序列日志。
3. 模拟 L2 分流：确认编排草案进入 `review_queue` 且不触发执行。
4. 执行一次 `snapshots.create(reason="p4-dry-run")` 并恢复，确认五表与 actions 一致。
5. 校验前端只展示待审项，不提供"一键自动执行"。

验收标准：无外网请求、无工作区写入、无 `learning_journal` 的 route 记录、快照恢复前后行数一致。

**演练结果（2026-11-23，全部通过）**：

1. 规格校验：`researcher → writer` 合法规格 errors=[]；非法规格（未注册技能 `shell`、前向引用 `s9.output`）均被拦截。编排骨架为演练脚本内的草案校验器，未写入产品代码。
2. mock 分发：只打印调用序列 `researcher → writer`，未 import 任何真实技能、零外网请求。
3. L2 分流：草案以 `kind=skill_orchestration` 入队（id=41），无任何执行器消费该 kind，不触发执行；演练后已 rejected，队列清零。
4. 快照回滚：`create → 注入临时 tip+profile → restore`，五表行数恢复前后完全一致（8/57/3/8/3），临时变更全部回滚；动作库 10 个文件完整。快照 `20261123-232630`，回滚前自动留档 `20261123-232630-1`。
5. 前端：[settings.js](file:///e:/Trae%20CN/project/temp_20261115_01/echo-of-her-public/web/settings.js#L347-L350) 待审项只有 approve/reject 两个操作，无"一键自动执行"。
6. 留痕校验：`learning_journal` 的 route 行数演练前后均为 356，无新增。

---

## 七、P4 启动前 Go / No-Go 清单

- [x] P0 复验：30 条闲聊误触发 0 并固化回归；重问识别 20/20、真实链路归因落库（`1eb03f3`）
- [x] M3 结论：tip `#22` 第三轮对照仍无增益（0.908 vs 0.942，pass 率相同），已人工退休
- [x] M3 自动化：坏 tip 自动降级已接入调度（6 小时周期、生产口径，`4c9db58`）
- [x] M2 口径：已定案——persona 型受控样本仅作机制验证，自然有效性转观察指标
- [x] 清理：29 条 `low_score_trace` 已人工结案，待审队列清零
- [x] 编排规格字段与 `review_queue` payload 定稿：`kind=skill_orchestration`、`version=1`、`steps[{id,skill,input}]`，引用仅限 `${query}` 与前序步骤输出
- [x] 快照/回滚演练通过（见第六节）
- [x] 红线复核：不生成任意 Python、不改自身代码、不接支付（mock 分发未调用真实技能，非法技能名被校验拦截）

全部勾选后，再讨论把 `skill.orchestrate` scope 以 L2 加入授权表。

---

## 八、P4 第一步落地：技能编排执行器（2026-11-23）

- **授权**：`skill.orchestrate` 以 L2 加入 `DEFAULT_GRANTS`（[db.py](file:///e:/Trae%20CN/project/temp_20261115_01/echo-of-her-public/src/db.py#L236)），L0 时拒绝创建草案。
- **执行器**：[skill_orchestrator.py](file:///e:/Trae%20CN/project/temp_20261115_01/echo-of-her-public/src/skills/skill_orchestrator.py)。`create_draft` 只入待审队列；`run_approved` 只认 `approved`，逐步复用 `skill_manager.execute_skill`，失败即中止，留痕 `kind=orchestration`（不写 route，避免污染路由指标）。
- **规格定稿补充**：steps 支持 `params` 对象（字符串值同样做 `${}` 渲染），并强校验各技能必填参数（researcher.query / writer.topic / coder.task）——首轮真实验证发现缺 params 时 writer 脱离主题自由发挥，已修复。
- **API**：`POST /api/orchestrations`（草案）、`POST /api/orchestrations/{id}/run`（未批准返回 409）。批准仍走 `/api/learning/review/approve`，**批准≠执行**。
- **验证**：`tests/test_skill_orchestrator.py` 11 例（全量 202 passed）；真实链路 id=43：草案 pending → run 409 → approve → researcher(879 字)→writer(786 字)，输出紧扣「HTTP 缓存」并保留引用编号。
- **边界**：前端仍无一键执行入口；未接入聊天自动触发，编排只能由显式 API 调用。

---

## 九、P4.2 主动提问（2026-11-23）

链路此前已实现但零测试：distill 提取 gaps（**她答不上来的话题**）→ 同话题 count≥2 → 按 `proactive.ask` 授权分流（L0/L1 直接 armed，L2 入待审）→ approve 置 armed → 下一轮 `/api/chat` 末尾附提问（6h 冷却）。

- **补测试**：[test_proactive_ask.py](file:///e:/Trae%20CN/project/temp_20261115_01/echo-of-her-public/tests/test_proactive_ask.py) 6 例（阈值、L2 入队、L1 直通、弹出与冷却、拒绝不再问、消息不足不提炼），全量 208 passed。
- **真实验证**（`p4-live-gap2-20261123`）：两轮她承认不了解的话题 → gap「山野草花店内具体售卖的商品」count=2 → 待审 id=44 → approve armed → 第三轮回复末尾成功附上主动提问。
- **行为确认**：第一轮验证用"苔藓微景观"时她直接检索并解答，distill 正确地**没有**产生 gap——知识空白只针对她答不上来的话题，不是用户不懂的话题。

---

## 十、P4.3 编排聊天入口（2026-11-23）

- **触发**：`/api/chat` 路由前检测复合意图（`查/调研/研究…然后/再…写/整理/总结`，≤120 字）；命中则 `create_draft` 入待审并注入提示，由她告知"方案已备好、待批准"；未命中走原单技能路由。
- **边界**：suggest 为纯函数不入队；L0 时 create_draft 拒绝则回落原路由；批准≠执行不变。
- **前端**：待审列表新增「编排」「主动提问」标签与可读摘要（步骤链 + query）。
- **测试**：suggest 6 例（正/反语序、单技能、闲聊、超长、无副作用），全量 214 passed。
- **真实验证**：复合消息 → 草案 45 入队、回复明确"两步方案待批准"且未假装完成；单技能查询仍走 researcher 无草案；闲聊无草案。测试草案已驳回，队列清零。

---

## 十一、P4 观察口径（2026-11-23 起）

**基线**（全部来自受控测试 sid，真实使用证据为 0）：编排草案 approved 2 / rejected 2；提问待审 approved 1（已弹出）；knowledge_gaps 8 条（7 条 count=1 open 未达阈值，1 条 asked）；orchestration journal 4 条步骤全部成功；近 50 条 route/fail = 49 route + 1 reask。

**每周/每次使用后可查的指标**
| 指标 | 数据来源 | 介入阈值 |
|---|---|---|
| 草案批准率、拒绝原因 | review_queue `skill_orchestration` | 拒绝率 >50% → 收紧 `_COMPOUND_RE` 或改触发文案 |
| 闲聊误建议 | 人工抽查对话 | 出现 1 例即修正则并加回归 |
| 编排步骤失败 | learning_journal `orchestration`（output_summary 含"失败"） | 任一步失败 → 定位到具体技能，不扩大重试 |
| gap 达阈值率、提问批准率 | knowledge_gaps / review_queue `proactive_question` | 提问拒绝率 >50% → 阈值 count≥3 或冷却 6h→24h |
| 路由健康 | learning_journal route/fail 比例 | fail 占比异常上升 → 复核重问/否定归因 |

**纪律**：测试 sid（`p2-live-`/`p4-live-`/`m2b-`/`replay-`）不计入真实有效性结论；真实样本不足时只报"机制正常"，不报"功能有效"。
