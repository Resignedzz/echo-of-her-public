#!/usr/bin/env python
"""观察期周报：只读聚合 echo.db，输出 Markdown 到 reports/。

用法：
  python scripts/observe_weekly.py                 # 最近 7 天
  python scripts/observe_weekly.py --days 14
  python scripts/observe_weekly.py --db path/to/echo.db --out reports

只读连接（mode=ro），不写库、不改任何行为。
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import statistics
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def connect_ro(db: Path) -> sqlite3.Connection:
    uri = db.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row
    return con


def one(con: sqlite3.Connection, sql: str, params: tuple = ()):
    row = con.execute(sql, params).fetchone()
    return row[0] if row else None


def pct(part: int, whole: int) -> str:
    return f"{part / whole * 100:.1f}%" if whole else "—"


def parse_seconds(summary: str) -> float | None:
    m = re.search(r"([\d.]+)\s*s\s*$", summary or "")
    return float(m.group(1)) if m else None


def main() -> int:
    ap = argparse.ArgumentParser(description="Echo of Her 观察期周报")
    ap.add_argument("--db", default=str(REPO_ROOT / "echo.db"))
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--out", default=str(REPO_ROOT / "reports"))
    args = ap.parse_args()

    db = Path(args.db)
    if not db.exists():
        print(f"找不到数据库：{db}")
        return 1

    con = connect_ro(db)
    now = int(datetime.now().timestamp())
    start = now - args.days * 86400
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # ── 概览 ──
    sessions = one(con, "select count(distinct session_id) from messages where ts >= ?", (start,))
    messages = one(con, "select count(*) from messages where ts >= ?", (start,)) or 0
    user_msgs = one(con, "select count(*) from messages where ts >= ? and role='user'", (start,)) or 0
    turns = one(con, "select count(distinct turn_id) from thought_trace where created_at >= ?", (start,)) or 0

    # ── 技能路由 ──
    routes = con.execute(
        "select scope, output_summary from learning_journal where kind='route' and ran_at >= ?",
        (start,),
    ).fetchall()
    route_total = len(routes)
    skill_routes = sum(1 for r in routes if r["scope"] == "skill")
    skip_rows = [r for r in routes if r["scope"] == "skip"]
    fail_rows = [r for r in routes if r["scope"] == "fail"]
    no_output = sum(1 for r in skip_rows if "无可用产出" in (r["output_summary"] or ""))
    skip_routes = len(skip_rows) - no_output
    negate = sum(1 for r in fail_rows if "否定" in (r["output_summary"] or ""))
    reask = sum(1 for r in fail_rows if "重问" in (r["output_summary"] or ""))
    durations = [d for d in (parse_seconds(r["output_summary"]) for r in routes) if d is not None]
    avg_sec = f"{statistics.mean(durations):.1f}s" if durations else "—"

    # ── 回复质量 ──
    checks = con.execute(
        "select score from thought_trace where kind='check' and created_at >= ? and score is not null",
        (start,),
    ).fetchall()
    scores = [r["score"] for r in checks]
    avg_score = f"{statistics.mean(scores):.2f}" if scores else "—"
    low = sum(1 for s in scores if s < 0.6)
    high = sum(1 for s in scores if s >= 0.9)
    low_pool = one(
        con,
        "select count(*) from review_queue where kind='low_score_trace' and created_at >= ?",
        (start,),
    ) or 0
    low_closed = one(
        con,
        "select count(*) from review_queue where kind='low_score_trace' and created_at >= ? and resolved_at is not null",
        (start,),
    ) or 0

    # ── 拒答（M5：能说不且理由正当） ──
    ref_rows = con.execute(
        "select payload, status from review_queue where kind='refusal' and created_at >= ?",
        (start,),
    ).fetchall()
    ref_total = len(ref_rows)
    ref_hit = 0
    for r in ref_rows:
        try:
            p = json.loads(r["payload"] or "{}")
        except Exception:
            p = {}
        if p.get("evidence_hit"):
            ref_hit += 1
    ref_pending = sum(1 for r in ref_rows if r["status"] == "pending")
    ref_ok = sum(1 for r in ref_rows if r["status"] == "approved")
    ref_bad = sum(1 for r in ref_rows if r["status"] == "rejected")
    ref_per_100 = f"{ref_total / user_msgs * 100:.1f}" if user_msgs else "—"

    # ── 需求预测（M4：开口前预测建议/陪伴，下一句对照） ──
    try:
        pred_rows = con.execute(
            "select predicted, actual, matched from need_predictions "
            "where production=1 and label_version>=2 and created_at >= ?",
            (start,),
        ).fetchall()
    except sqlite3.OperationalError:
        pred_rows = []  # 旧库尚未迁移（下次启动 init_db 会建表）
    pred_total = len(pred_rows)
    pred_resolved = [r for r in pred_rows if r["actual"]]
    pred_unknown = sum(1 for r in pred_resolved if r["actual"] == "unknown")
    pred_eval = [r for r in pred_resolved if r["actual"] in ("advice", "company", "neutral")]
    pred_hits = sum(1 for r in pred_eval if r["matched"] == 1)
    pred_acc = pct(pred_hits, len(pred_eval))
    pred_company = sum(1 for r in pred_rows if r["predicted"] == "company")
    pred_binary = [r for r in pred_eval
                   if r["predicted"] in ("advice", "company")
                   and r["actual"] in ("advice", "company")]
    pred_binary_hits = sum(1 for r in pred_binary if r["matched"] == 1)
    pred_binary_acc = pct(pred_binary_hits, len(pred_binary))
    pred_dist = {k: sum(1 for r in pred_rows if r["predicted"] == k)
                 for k in ("advice", "company", "neutral")}
    actual_dist = {k: sum(1 for r in pred_resolved if r["actual"] == k)
                   for k in ("advice", "company", "neutral", "unknown")}

    # ── tips ──
    injected = one(con, "select count(*) from tip_events where event='injected' and created_at >= ?", (start,)) or 0
    outcomes = con.execute(
        "select score from tip_events where event='outcome' and created_at >= ? and score is not null", (start,)
    ).fetchall()
    scores_tip = [r["score"] for r in outcomes]
    tip_ok = sum(1 for s in scores_tip if s >= 0.8)
    tip_avg = f"{statistics.mean(scores_tip):.2f}" if scores_tip else "—"
    tips_active = one(con, "select count(*) from skill_tips where status='active'") or 0
    tips_retired = one(con, "select count(*) from skill_tips where status='retired'") or 0

    # ── 记忆 ──
    facts_new = one(con, "select count(*) from memory_facts where ts >= ?", (start,)) or 0
    facts_active = one(con, "select count(*) from memory_facts where status='active'") or 0
    facts_ref = one(con, "select count(*) from memory_facts where last_referenced >= ?", (start,)) or 0
    avg_ref = one(con, "select round(avg(ref_count), 2) from memory_facts where status='active'")
    rel_new = one(con, "select count(*) from relationship_memory where ts >= ?", (start,)) or 0
    distill = one(con, "select count(*) from learning_journal where kind='distill' and ran_at >= ?", (start,)) or 0
    consolidate = one(con, "select count(*) from learning_journal where kind='consolidate' and ran_at >= ?", (start,)) or 0
    gaps_open = one(con, "select count(*) from knowledge_gaps where status != 'resolved'") or 0

    # ── 提示词预算 ──
    pm = con.execute(
        "select total, layers from prompt_metrics where endpoint='chat' and ts >= ?", (start,)
    ).fetchall()
    pm_total = len(pm)
    pm_avg = f"{statistics.mean(r['total'] for r in pm):.0f}" if pm_total else "—"
    pm_max = max((r["total"] for r in pm), default=0)

    lines = [
        f"# 观察周报 {datetime.now():%Y-%m-%d}",
        "",
        f"- 统计窗口：最近 {args.days} 天",
        f"- 数据来源：`{db.name}`（只读）",
        "",
        "## 概览",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 活跃会话 | {sessions} |",
        f"| 消息总数 / 用户消息 | {messages} / {user_msgs} |",
        f"| 思考轮次 | {turns} |",
        "",
        "## 技能路由",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 路由总次数 | {route_total} |",
        f"| 调用技能 | {skill_routes}（{pct(skill_routes, route_total)}） |",
        f"| 跳过（不需要/置信不足） | {skip_routes}（{pct(skip_routes, route_total)}） |",
        f"| 技能无可用产出 | {no_output} |",
        f"| 负反馈：否定 / 重问 | {negate} / {reask} |",
        f"| 平均耗时 | {avg_sec} |",
        "",
        "## 回复质量",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 检查次数 / 覆盖率 | {len(scores)} / {pct(len(scores), turns)} |",
        f"| 平均分 | {avg_score} |",
        f"| 优良（≥0.9） | {high}（{pct(high, len(scores))}） |",
        f"| 低分（<0.6） | {low}（{pct(low, len(scores))}） |",
        f"| 低分入池 / 已结案 | {low_pool} / {low_closed} |",
        "",
        "## 拒答（M5）",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 拒答样本 | {ref_total} |",
        f"| 每百条用户消息 | {ref_per_100} |",
        f"| 回复点明依据 | {ref_hit}（{pct(ref_hit, ref_total)}） |",
        f"| 待审 / 理由成立 / 无依据 | {ref_pending} / {ref_ok} / {ref_bad} |",
        "",
        "## 需求预测（M4，口径 v2）",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 预测次数 | {pred_total} |",
        f"| 已对照 / 无法分类 | {len(pred_resolved)} / {pred_unknown} |",
        f"| 三分类可评估 / 命中 | {len(pred_eval)} / {pred_hits} |",
        f"| 三分类准确率（随机 33.3%） | {pred_acc} |",
        f"| 二分类子集 / 命中 / 准确率（随机 50%） | {len(pred_binary)} / {pred_binary_hits} / {pred_binary_acc} |",
        f"| 预测分布 advice/company/neutral | {pred_dist['advice']} / {pred_dist['company']} / {pred_dist['neutral']} |",
        f"| 实际分布 advice/company/neutral/unknown | {actual_dist['advice']} / {actual_dist['company']} / {actual_dist['neutral']} / {actual_dist['unknown']} |",
        "",
        "> 口径 v2：中性陈述单列 neutral；旧 v1 历史行保留审计，不计入本表。",
        "",
        "## 经验（tips）",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 注入次数 | {injected} |",
        f"| 结果样本 / 成功率（≥0.8） | {len(scores_tip)} / {pct(tip_ok, len(scores_tip))} |",
        f"| 平均分 | {tip_avg} |",
        f"| active / retired | {tips_active} / {tips_retired} |",
        "",
        "## 记忆",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 新增事实 | {facts_new} |",
        f"| active 总数 | {facts_active} |",
        f"| 窗口内被引用 | {facts_ref} |",
        f"| 平均引用次数 | {avg_ref if avg_ref is not None else '—'} |",
        f"| 新增关系记忆 | {rel_new} |",
        f"| distill / consolidate | {distill} / {consolidate} |",
        f"| 未解决知识缺口 | {gaps_open} |",
        "",
        "## 提示词预算",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| chat 请求数 | {pm_total} |",
        f"| 平均 / 最大长度 | {pm_avg} / {pm_max} |",
        "",
    ]

    # ── 关注点（阈值固定，便于跨周对比） ──
    flags = []
    if turns and len(scores) / turns < 0.5:
        flags.append(f"检查覆盖率仅 {pct(len(scores), turns)}，低于 50%，低分率可能失真")
    if scores and low / len(scores) > 0.15:
        flags.append(f"低分率 {pct(low, len(scores))} 超过 15%")
    if no_output:
        flags.append(f"技能无可用产出 {no_output} 次，需要查看执行错误")
    if negate + reask:
        flags.append(f"负反馈 {negate + reask} 次（否定 {negate} / 重问 {reask}），属用户侧信号，需看具体轮次")
    if len(scores_tip) < 20:
        flags.append(f"tip 结果样本仅 {len(scores_tip)} 条，成功率不具统计意义")
    if ref_total == 0 and user_msgs >= 50:
        flags.append("本周没有拒答样本：需人工抽查是「确实没有冲突请求」还是「一味顺从」（M5 失败信号）")
    elif ref_bad:
        flags.append(f"有 {ref_bad} 条拒答被评审为缺乏依据，需要检查立场注入是否把无关记忆当成了理由")
    elif ref_hit < ref_total * 0.5:
        flags.append(f"仅 {ref_hit}/{ref_total} 条拒答在回复里点明了依据，可追溯性不足")
    if pred_total == 0 and user_msgs >= 50:
        flags.append("本周没有需求预测样本：确认 /api/chat 的 M4 埋点是否在运行")
    elif len(pred_eval) >= 20 and pred_hits / len(pred_eval) <= 1 / 3:
        flags.append(f"三分类准确率 {pred_acc} 未高于随机基线 33.3%，先别据此改变行为")
    elif len(pred_binary) >= 20 and pred_binary_hits / len(pred_binary) <= 0.5:
        flags.append(f"二分类准确率 {pred_binary_acc} 未高于随机基线 50%，先别据此改变行为")
    elif pred_total >= 20 and pred_company / pred_total >= 0.9:
        flags.append(f"{pct(pred_company, pred_total)} 的预测都是「陪伴」，接近 M4 失败信号「永远选陪着你」")
    if not flags:
        flags.append("本周无触发阈值的异常项")
    lines += ["## 关注点", ""] + [f"- {f}" for f in flags] + [""]

    stamp = datetime.now().strftime("%Y%m%d")
    out = out_dir / f"observe_week_{stamp}.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"\n已写入：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
