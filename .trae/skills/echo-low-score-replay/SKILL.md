---
name: echo-low-score-replay
description: Replay selected Echo Of Her low-score samples through the live backend and summarize check results. Use for low-score replay, fix validation, or regression comparison. Do not use to rewrite history or generate tips.
---

# Echo 低分样本真实重放验证

对指定 `review_queue` 样本做真实链路重放，保留原始用户请求，用独立 sid 区分新实验，并以 `thought_trace` 中实际落库的 check 为准。

## 执行流程

1. 明确要重放的 `review_queue.id`。用户说“原 5 条低分样本”时使用 `1 2 3 4 5`；其他情况先查询并让用户确认样本范围，不默认重放全部低分记录。
2. 确认后端运行的是当前源码。若本轮启动过后端，记录命令 id，验证结束后停止该进程；不要终止不属于本轮的进程。
3. 从工作区根目录运行脚本：

```powershell
python .trae\skills\echo-low-score-replay\scripts\replay_low_scores.py --case-id 1 --case-id 2 --case-id 3 --case-id 4 --case-id 5
```

4. 需要固定批次名时增加 `--batch replay-YYYYMMDD-用途`。不要复用历史批次 sid。先用 `--dry-run` 可以只检查样本 ID 和原始请求，不发送请求。
5. 等脚本结束，逐条核对：
   - 实际调用的技能是否符合预期；
   - 最终回复是否包含必要交付物；
   - `thought_trace` 的 check 状态与 issues；
   - `review_queue` 新样本的 score（若有）。
6. 汇总原分数、重放状态、重放分数和根因变化。pass 样本通常不会进入低分 `review_queue`，不能因为查不到新 review 行就判定 check 缺失。
7. 清理本轮临时文件，停止本轮启动的后端。用户要求记录时，再把结论追加到项目规划。

## 约束

- 不修改历史 `review_queue` 状态或 payload，不重判历史 check。
- 不修改 judge 提示词、0.6 阈值、路由或技能实现；这些属于独立修复任务。
- 不自动生成 tip，不把争议样本转为学习材料。
- 一次性重放只作为实验观测，不当作最终真值；搜索引擎召回波动与代码回归要分开归因。
- 真实重放会调用 LLM/搜索并产生新消息与 trace，仅限用户明确请求的样本范围。

## 脚本参数

- `--case-id`：必需，可重复，顺序即重放顺序。
- `--batch`：可选 sid 前缀，默认带当前时间戳。
- `--base-url`：默认 `http://127.0.0.1:17580`。
- `--database`：默认工作区内 `echo-of-her-public/echo.db`。
- `--dry-run`：只打印样本，不访问后端。
