"""P2 tip 采纳归因报告（只读）。

数据来源：
- tip_events：某轮注入了哪些 tip（injected）与对应的判分结果（outcome）
- thought_trace：未注入 tip 的判分轮次，作为同技能基线

用法：
    python -m src.tools.tip_audit
    python -m src.tools.tip_audit --days 7 --json
"""
import argparse
import json
import os
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import src.config  # noqa: F401  确保 .env 已加载
from src import db

PASS_SCORE = 0.6


def _pct(passed, total):
    return round(passed / total, 3) if total else None


def build_report(db_path=None, days=30):
    """聚合 tip 注入次数、通过率与同技能零注入基线。"""
    path = str(db_path or db.DB_PATH)
    since = time.time() - max(days, 1) * 86400
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        tip_meta = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM skill_tips")}

        stats = conn.execute(
            "SELECT i.tip_id AS tip_id, i.skill AS skill, "
            "       COUNT(DISTINCT i.turn_id) AS injected_turns, "
            "       COUNT(DISTINCT o.turn_id) AS outcome_turns, "
            "       AVG(o.score) AS avg_score, "
            "       SUM(CASE WHEN o.score >= ? THEN 1 ELSE 0 END) AS passed "
            "FROM tip_events i "
            "LEFT JOIN tip_events o ON o.turn_id=i.turn_id AND o.tip_id=i.tip_id "
            "     AND o.event='outcome' "
            "WHERE i.event='injected' AND i.created_at >= ? "
            "GROUP BY i.tip_id, i.skill",
            (PASS_SCORE, since),
        ).fetchall()

        baseline_rows = conn.execute(
            "SELECT ref AS skill, COUNT(*) AS turns, "
            "       AVG(score) AS avg_score, "
            "       SUM(CASE WHEN score >= ? THEN 1 ELSE 0 END) AS passed "
            "FROM thought_trace "
            "WHERE kind='check' AND score IS NOT NULL AND created_at >= ? "
            "  AND turn_id NOT IN (SELECT turn_id FROM tip_events WHERE event='injected') "
            "GROUP BY ref",
            (PASS_SCORE, since),
        ).fetchall()
    finally:
        conn.close()

    tips = []
    for row in stats:
        meta = tip_meta.get(row["tip_id"], {})
        outcome_turns = row["outcome_turns"] or 0
        tips.append({
            "id": row["tip_id"],
            "skill": row["skill"],
            "status": meta.get("status"),
            "confidence": meta.get("confidence"),
            "evidence_count": meta.get("evidence_count"),
            "tip": (meta.get("tip") or "")[:80],
            "injected_turns": row["injected_turns"],
            "outcome_turns": outcome_turns,
            "pass_rate": _pct(row["passed"] or 0, outcome_turns),
            "avg_score": round(row["avg_score"], 3) if row["avg_score"] is not None else None,
        })
    tips.sort(key=lambda t: (-t["injected_turns"], t["id"]))

    baseline = {}
    for row in baseline_rows:
        skill = row["skill"] or ""
        baseline[skill] = {
            "turns": row["turns"],
            "pass_rate": _pct(row["passed"] or 0, row["turns"]),
            "avg_score": round(row["avg_score"], 3) if row["avg_score"] is not None else None,
        }

    injected_ids = {t["id"] for t in tips}
    zero_injection = [
        tip_id for tip_id, meta in tip_meta.items()
        if meta.get("status") == "active" and tip_id not in injected_ids
    ]
    zero_pass = [
        t["id"] for t in tips
        if t["outcome_turns"] > 0 and t["pass_rate"] == 0
    ]

    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "window_days": days,
        "baseline_by_skill": baseline,
        "tips": tips,
        "zero_injection": sorted(zero_injection),
        "zero_pass": sorted(zero_pass),
    }


def _print_table(report):
    print(f"=== Tip 采纳归因（最近 {report['window_days']} 天）===")
    for skill, stat in report["baseline_by_skill"].items():
        print(
            f"[基线] {skill or '未标注'}：{stat['turns']} 轮 "
            f"通过率 {stat['pass_rate']} 平均分 {stat['avg_score']}"
        )
    if not report["tips"]:
        print("（窗口内没有注入记录）")
    else:
        print(f"{'ID':>3} {'技能':<10} {'状态':<7} {'注入':>4} {'有结果':>5} {'通过率':>6} {'平均分':>6}  tip")
        for t in report["tips"]:
            print(
                f"{t['id']:>3} {t['skill']:<10} {str(t['status']):<7} "
                f"{t['injected_turns']:>4} {t['outcome_turns']:>5} "
                f"{str(t['pass_rate']):>6} {str(t['avg_score']):>6}  {t['tip']}"
            )
    if report["zero_injection"]:
        print(f"零注入 active tip：{report['zero_injection']}")
    if report["zero_pass"]:
        print(f"零通过 tip：{report['zero_pass']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="", help="数据库路径（默认 echo.db）")
    parser.add_argument("--days", type=int, default=30, help="统计窗口天数")
    parser.add_argument("--out", default="", help="报告输出路径")
    parser.add_argument("--json", action="store_true", help="只输出 JSON")
    args = parser.parse_args()

    report = build_report(args.db or None, args.days)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_table(report)

    out = args.out or os.path.join(
        ROOT, "reports", f"p2_tip_audit_{time.strftime('%Y%m%d_%H%M%S')}.json"
    )
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(f"报告：{out}")


if __name__ == "__main__":
    main()
