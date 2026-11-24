# 最终回复层与 researcher 缺陷修复实施计划

## Repository Research

当前技能结果的使用方式：

- `src/skills/skill_router.py:289` 把技能产出拼成 `### 参考资料` 注入 system prompt，明确要求“用你自己的语气，别整段照搬”。
- `src/server.py:715` 的流式生成只保存 LLM 输出，没有在保存前检查必要交付物是否被模型删掉。
- `src/server.py:724` 之后的 `clean_reply` 会保存到消息、trace，并作为 `_check_and_trace()` 的最终回复。
- `src/skills/base_skill.py:104` 的 `execute()` 已支持自循环：`_verify()` 失败会调用 `_refine()`，最多 `max_iterations` 次。

两类已确认缺陷：

1. **最终回复层丢必要交付物**
   - coder 样本：技能产出已有完整代码和运行结果，但最终回复只讲思路并反问“要不要贴代码”。
   - MDN 样本：参考资料已有 `[8]`，最终回复删除所有编号，只剩“MDN 是主要依据”。
   - 根因：注入提示强调转述和简短，没有强约束保留必要代码块/来源；生成后也没有确定性补救。

2. **researcher 缺官方来源补查**
   - 两个 Python 官方来源样本，参考资料只有博客/社区，最终回复只能诚实降级。
   - 当前 `researcher._verify()` 只检查是否有来源、是否有 `[n]`，不区分用户是否明确要求“官方来源”。
   - 当前 `_refine()` 只在 feedback 含“来源”时加深深度，不会定向补查官方域名或具体章节。

本次范围：修复这两类已确认缺陷，并加可测试的纯函数/隔离测试；不调整 judge 阈值，不改 50 条历史样本状态。

## Files and Modules

- `src/skills/skill_router.py`
  - 调整注入提示：技能结果转述时不得删除用户明确要求的代码块、链接、引用编号和其他必要交付物。
  - 按技能追加保留约束。
- `src/server.py`
  - 新增生成后的确定性补救函数：当 coder 显式请求代码但回复无代码块时，从技能结果补回完整代码；当用户显式要求来源/引用/链接但回复无可定位来源时，从技能结果补回来源编号或链接。
  - 补救文本追加到 SSE 输出、保存消息和 check 用的 `clean_reply`，保证用户看到的和判分看到的一致。
- `src/skills/skills/researcher.py`
  - 新增纯函数：判断用户是否要求官方来源、判断搜索结果是否来自官方/可定位来源、生成定向补查查询。
  - 在首轮搜索后，如果用户要求官方来源且当前结果无官方来源，执行一次定向补查并合并结果。
  - `_verify()` 增加官方来源约束：显式要求时缺少官方来源即失败，并给出可执行反馈。
  - `_refine()` 在官方来源缺失时设置定向补查参数，触发一次更聚焦的重试。
- `tests/` 新增
  - `test_final_reply_repair.py`：验证代码/引用补救纯函数和边界。
  - `test_researcher_official_source.py`：用 monkeypatch 隔离 `web_search`，验证官方来源补查和 verify/refine 行为。
- `今日对话整理与项目规划.md`
  - 记录修复完成、测试结果和后续真实重放计划。

## Implementation Steps

1. **抽出最终回复补救纯函数**
   - 函数职责：输入 `skill_name/user_msg/reference_output/reply`，返回需要追加的补救文本（可能为空）。
   - coder 规则：
     - 仅当用户消息含明确交付词（写代码/写个函数/脚本/算法/调试）且技能为 coder。
     - 若 `reply` 没有 fenced code block，而 `reference_output` 有，追加“完整代码：”+ 代码块。
   - researcher 规则：
     - 仅当用户消息含明确来源词（官方来源/来源/链接/引用/出处）。
     - 若 `reply` 没有 URL，也没有能在 reference 中找到的 `[n]`，从 `reference_output` 提取引用编号或链接，追加“可定位来源：...”。
   - 所有规则失败安全：提取不到就返回空，不编造。

2. **把补救接入 SSE 与保存链路**
   - 在 `full_reply` 流式生成完成、清理错误后调用补救函数。
   - 若补救非空，先发一条 SSE `text` chunk，再写入 `clean_reply`。
   - `_check_and_trace()` 看到的是补救后的最终回复。

3. **强化技能注入提示**
   - 通用规则：用户明确要求的交付物必须保留。
   - coder：必须直接给完整代码，不能只问要不要。
   - researcher：要求来源时保留 `[n]` 或链接，不能只写笼统来源。
   - 不取消“别整段照搬”，但把它限定为解释部分，不能覆盖必要交付物。

4. **researcher 官方来源补查**
   - 定义官方来源判定：
     - 已知官方域名/路径：`docs.python.org`、`python.org`、`developer.mozilla.org`、`who.int`、`w3.org`、`react.dev` 等。
     - 或 URL/source/title 含明确“官方/official/docs/documentation”信号。
   - 定义定向补查查询：
     - 优先根据主题选择 `site:docs.python.org` / `site:developer.mozilla.org` / `site:who.int`。
     - 无法判断时使用 `"{query} 官方文档 官方来源"`。
   - 首轮结果无官方来源时，补查一次 `limit=3`，把官方结果合并到列表前面；普通结果保留但不作为主源。
   - 如果补查仍无官方来源，合成提示明确要求：不要编造官方来源，可给二手资料但必须说明“未检索到官方来源”。

5. **researcher verify/refine 闭环**
   - `_verify()` 增加维度 `official_source_required`：
     - 用户要求官方来源且结果无官方来源 → `passed=False`，score 不高于 0.5，feedback 指明“请定向补查官方域名/具体章节，不要用二手资料冒充官方来源”。
   - `_refine()` 检测该反馈后，设置 `require_official_source=True`，避免重复普通搜索。
   - 控制最多一次额外官方补查，避免检索额度和延迟失控。

6. **测试与验证**
   - 纯函数测试：
     - coder 缺代码 → 补回代码；已有代码 → 不重复追加。
     - researcher 缺来源 → 补回 `[n]` 或 URL；已有 → 不追加。
     - 无明确关键词 → 不触发补救。
   - researcher 隔离测试：
     - mock 首轮无官方、补查有官方 → 合并结果包含官方来源。
     - mock 补查无官方 → 结果不假装成功，verify 失败反馈正确。
   - 运行 `python -m py_compile` 和 `python -m pytest tests -q`。
   - 可选真实冒烟：1 条 coder + 1 条 researcher 官方来源请求，确认 check 仍写入且补救生效。

7. **更新项目规划**
   - 记录修复已完成、新增测试覆盖。
   - 明确仍需用原 5 条低分样本做真实重放，确认修复后 pass/low 变化。

## Dependencies and Considerations

- 补救是最后防线，不替代提示词约束；两层一起上。
- 不自动把旧低分重判；是否重放由后续单独验证决定。
- researcher 补查只在用户明确要求官方/来源/链接/引用/出处时触发，避免普通查询额外消耗额度。
- 保持 researcher 前台 45s 超时不变；官方补查只做一次，避免尾延迟恶化。
- 不修改 judge 阈值和历史 review_queue 状态。

## Validation

- `python -m py_compile src\server.py src\skills\skill_router.py src\skills\skills\researcher.py`
- `python -m pytest tests -q`
- 检查新增补救函数在缺少关键词时返回空，避免误伤普通聊天。
- 检查 researcher 官方补查只在显式要求时发生。

## Risks

- **补救文本重复**：已有代码/来源时不追加；通过检测 fenced code/URL/`[n]` 避免。
- **补救影响流式体验**：补救发生在流结束后，会追加一小段文本；这是为了保证必要交付物不丢，优先于纯流畅性。
- **官方域名白名单不全**：先覆盖 Python/MDN/WHO/W3C 等高频场景；其它场景用“官方文档/官方来源”泛化补查，并明确不能编造。
- **补查增加延迟**：只触发一次且仅在显式要求时；如果超时，按现有失败静默降级处理。
