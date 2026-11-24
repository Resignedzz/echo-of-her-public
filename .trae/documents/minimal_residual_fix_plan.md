# 真实重放残留缺陷最小修复实施计划

## 仓库调研结论

真实重放 `replay-20261120-lowfix-b-01..05` 后，`#1 writer`、`#2 coder` 已转 pass，但 `#3/#4/#5 researcher` 仍 low。结合 trace、review_queue payload 和源码定位，根因不是旧修复完全失效，而是三处新暴露的最小缺口：

1. `src/reply_repair.py` 的 `repair_source()` 只判断参考资料里有没有 `[n]` 或 URL，不判断这些引用是否满足用户的“官方来源”要求。`#4` 中参考资料的 `[1][2][3]` 实际是 Google/腾讯文档等无关结果，仍被补成“可定位来源”，造成误导性引用。
2. `src/skills/skills/researcher.py` 的 `_synthesize_answer()` 构建 `sources_text` 时只包含 `title / source / snippet`，没有把 `src.url` 放进参考资料。因此即使搜索结果里有官方 URL，技能输出和最终回复也容易只留下章节名或 `[n]`，缺少可定位 URL。
3. `src/llm.py` 的流式聊天固定 `max_tokens=512`，`src/server.py` 所有回复都走这个默认值。任务型 researcher/coder 回复在来源说明、表格和代码附近被截断，`#5` 明确在“来源说明”处截断，导致必要交付物丢失。

当前约束不变：不修改历史 `review_queue` 状态，不改 0.6 及格线，不自动生成 tip，不做无关重构。

## 涉及文件和模块

- `src/reply_repair.py`
  - 让 `repair_source()` 支持结构化技能来源数据；用户要求官方来源时，只补官方域名/官方信号的 URL 和对应引用编号。
- `src/skills/skill_router.py`
  - `route_and_run()` 返回值增加 `data`，把技能结果的 `result.data` 透传给最终回复补救链路。
- `src/server.py`
  - 调用 `repair_final_reply()` 时传入 `_routed["data"]`；路由命中任务技能时提高流式回复 `max_tokens`。
- `src/skills/skills/researcher.py`
  - 在合成参考资料文本中保留每个来源的 URL；在回答末尾确定性追加“来源链接”区块，避免模型省略 URL。
- `src/llm.py`
  - `chat_stream()` / `_deepseek_stream()` 支持传入 `max_tokens`，默认仍为 512，避免影响普通闲聊。
- `tests/test_final_reply_repair.py`
  - 增补官方来源与非官方引用的边界测试。
- `tests/test_researcher_official_source.py`
  - 增补官方结果 URL 进入技能输出的测试。

## 实施步骤

1. **收紧最终回复来源补救**
   - 给 `repair_final_reply()` / `repair_source()` 增加可选 `skill_data` 参数，保持旧调用兼容。
   - 新增纯函数判断某条来源是否为官方来源（域名或官方信号）。
   - 当用户消息要求官方来源时：
     - 只从 `skill_data["sources"]` 中挑官方来源；
     - 优先补 URL，其次补这些官方来源在 `sources` 列表中的引用编号；
     - 没有官方来源时返回空字符串，绝不把非官方 `[n]` 标成可定位来源。
   - 当用户只要求普通来源/链接/引用时，保留现有从参考资料补 URL/引用的行为，但仍只补能在资料中定位到的内容。

2. **透传技能结构化数据**
   - 在 `route_and_run()` 返回字典里加 `"data": result.data or {}`。
   - 在 `server.py` 补救调用处传入 `_routed.get("data", {})`。
   - 检查 `_check_and_trace()` 仍使用原 `output`，不改变 judge 输入语义。

3. **让 researcher 输出保留 URL**
   - 修改 `_synthesize_answer()` 的 `sources_text`，每条来源追加 `链接: <url>`（无 URL 时写空或省略）。
   - 在 LLM 合成后、返回前确定性追加短区块：
     - 找到官方来源时：`来源链接：[n] 标题 — URL`，最多前 2 条官方来源；
     - 未找到时：不追加虚假官方链接，只保留模型已说明的“未检索到官方来源”。
   - 不改动搜索次数、阈值和迭代逻辑。

4. **避免任务型回复被 512 tokens 截断**
   - 给 `llm.chat_stream()` 和 `_deepseek_stream()` 增加 `max_tokens: int = 512` 参数。
   - `server.py` 中：普通回复仍 512；`_routed` 命中时传 1024，只影响实际动手的任务回复。
   - 不全局提高所有聊天输出，避免闲聊变长和延迟/成本上升。

5. **补测试**
   - `reply_repair`：官方要求 + 非官方引用不补救；官方要求 + 官方 source URL 补救；普通来源需求仍可补救。
   - `researcher`：mock 搜索结果包含官方 URL，确认输出包含该 URL；无官方 URL 时不伪造。
   - 不新增异步测试模式，沿用现有同步包装或纯函数测试。

## 验证

1. 运行：
   - `python -m py_compile src\llm.py src\server.py src\reply_repair.py src\skills\skill_router.py src\skills\skills\researcher.py`
   - `python -m pytest tests -q`
2. 从当前源码目录临时重启后端，使用新 sid 批次重放原 5 条低分样本。
3. 重点验收：
   - `#2 coder` 仍 pass，代码块不丢；
   - `#4 researcher` 不再把无关 `[1][2][3]` 标为可定位来源；
   - `#3/#4/#5` 若搜索结果有官方 URL，最终回复包含可定位 URL；若确实没有，明确说明未检索到官方来源，不伪造；
   - `#5` 不再在来源说明处被 512 token 截断。
4. 不修改历史低分样本状态；只记录新批次重放结果。

## 风险与处理

- **风险：补救逻辑过度收紧后，普通来源需求也不补引用。**
  处理：普通来源路径保留旧逻辑，只有“官方来源”关键词触发更严格过滤。
- **风险：追加来源链接区块导致回答啰嗦或重复。**
  处理：最多追加前 2 条官方来源，且只在用户要求官方来源时追加；非官方普通请求不改变输出结构。
- **风险：提高任务型 max_tokens 导致延迟或成本上升。**
  处理：仅在 `_routed` 命中时从 512 提到 1024，普通闲聊不变；重放时观察 SSE 总耗时。
- **风险：真实搜索仍拿不到官方结果。**
  处理：本轮只修复“有 URL 不保留”和“无官方却冒充”两类工程缺陷；若搜索引擎召回仍差，再单独评估搜索 query/源策略，不混入本次最小修复。
