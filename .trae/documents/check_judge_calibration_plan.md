# 最小范围 Check judge 校准实施计划

## Repository Research

当前 Check 链路：

- `src/server.py:1005` 的 `_check_and_trace()` 负责现有硬校验、后台 LLM 判分和低分入池。
- `src/llm.py:350` 的 `judge_reply()` 用 LLM 输出 `score/passed/issues/feedback`，`temperature=0.0`。
- 现有硬校验覆盖：空回复、后端错误文本、未知引用编号；本次**不修改**这些规则。
- 低分判定在 `src/server.py:1044`：`not hard_issues and verdict["passed"] and score >= 0.6`。
- `tests/test_api_smoke.py` 不覆盖 Check 判分。

50 条真实样本暴露的是判分尺度不一致：

1. coder 缺必要代码交付，有时判得对，但类似“是否直接完成任务”的边界不稳定。
2. 官方来源缺失有时判 low/0.4，有时仍 pass/0.9。
3. WHO 样本未回答核心数值，只说明资料失效，却得到 pass。
4. writer 简单整理样本实际已完成请求，但被“未充分扩写”误判为严重失败。

本次范围严格限定为：**只校准 judge 提示词，并加隔离 LLM 的回归测试**。不新增硬校验，不改路由、技能执行、检索或最终回复生成。

## Files and Modules

- `src/llm.py`
  - 重写 `judge_reply()` 的 system prompt，明确判分优先级和边界。
  - 保持返回字段向后兼容：`score/passed/issues/feedback`。
  - 不改变调用位置、后台执行方式和 0.6 及格线。
- `tests/test_judge_calibration.py`（新增）
  - 用小型标注集验证 prompt 解析、字段合法性和边界意图。
  - 全部 monkeypatch 隔离真实 LLM，不联网、不读密钥。
- `今日对话整理与项目规划.md`
  - 完成后记录最小校准已完成，以及后续仍待修复的生成层/检索层问题。

## Implementation Steps

1. **重写 judge system prompt**
   - 先判断是否完成用户显式请求与必要交付物；这是最高优先级。
   - 事实、数值、实体和结论必须忠于参考资料，不得虚构。
   - 用户明确要求来源、链接、引用、官方出处时，必须检查是否有可追溯来源。
   - 诚实说明资料不足可以减少“虚构”扣分，但不能把未完成核心任务判成 pass。
   - 不把语气、简短或未按 judge 主观期望扩写当作失败；只有它们妨碍任务完成时才扣分。
   - 用户要求直接给结果时，反问、延后交付或只给思路应明确扣分。

2. **保持输出协议稳定**
   - 继续只要求 JSON：`score/passed/issues/feedback`。
   - 不新增 server 侧字段消费逻辑，避免扩大改动面。
   - 保留现有 `score` 越界、JSON 无效、`passed` 非 bool 的兜底。

3. **新增隔离测试**
   - `judge_reply` 能正确解析合法 JSON。
   - 非法 JSON / 分数越界 / 缺字段抛 `ValueError`，由 server 记为 unavailable。
   - 用一组简短标注样本说明 prompt 的判分意图：
     - coder 缺代码交付：期望 low。
     - MDN/官方来源丢失：期望 low。
     - writer 简单整理已完成：不应因未扩写判 low。
     - WHO 未回答核心数值：不应 pass。
   - 测试只验证协议和意图，不把 LLM 单次输出当作绝对真值。

4. **验证**
   - `python -m py_compile src\llm.py`
   - `python -m pytest tests -q`
   - 人工确认未改动 `server.py` 判分调用和硬校验行为。

5. **更新项目规划**
   - 记录最小 judge 校准完成、新增测试覆盖。
   - 明确后续仍需修复：最终回复代码/引用丢失、researcher 官方来源补查、M2 因果验收。

## Dependencies and Considerations

- 不修改 0.6 及格线；先让同类问题判分更一致。
- 不把 5 条历史低分自动重判或改状态，避免污染当前样本基线。
- 不改 `server.py` 的硬校验，因此显式缺代码/缺来源仍主要依赖 judge 语义判断，不能完全消除方差。
- 回归测试必须隔离 LLM，不能消耗 API 额度。

## Validation

- `python -m py_compile src\llm.py`
- `python -m pytest tests -q`
- 检查 `src/server.py` 在本次改动中无 diff。
- 可选：用 1 条 coder 或 writer 真实请求做一次轻量冒烟，确认 check 仍能写入。

## Risks

- **LLM 仍有方差**：提示词只能降低不一致，不能完全消除。处理：先保留争议样本入池，后续再考虑补充确定性规则。
- **测试误把 prompt 当确定性程序**：处理：测试只校验协议和明显边界，不断言每个语义样本 100% 稳定。
- **过度惩罚简短回复**：处理：prompt 明确只有简短妨碍任务完成时才扣分。
