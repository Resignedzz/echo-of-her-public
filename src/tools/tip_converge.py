"""P2.5：按人工明确决策合并、退役 tip，并保存前后快照。

本工具只处理命令行显式指定的 active tip ID，不按小样本分数自动退休，
也不修改 review_queue、tip_events 或历史 thought_trace。
"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import time

from .. import db
from ..config import BASE_DIR


def _active_tip(tips_by_id, tip_id):
    row = tips_by_id.get(tip_id)
    if not row or row["status"] != "active":
        raise ValueError(f"tip #{tip_id} 不存在或不是 active")
    return row


def apply_convergence(keep_id=None, drop_id=None, merged_tip="",
                      merged_situation=None, retire_ids=(), reason="", dry_run=False):
    """验证并执行一次人工收敛；dry_run 只返回计划，不写任何数据。"""
    if not reason.strip():
        raise ValueError("必须填写收敛理由")
    retire_ids = list(dict.fromkeys(retire_ids))
    merge_requested = keep_id is not None or drop_id is not None
    if merge_requested and (keep_id is None or drop_id is None or not merged_tip.strip()):
        raise ValueError("合并必须同时指定 keep_id、drop_id 和非空 merged_tip")
    if not merge_requested and not retire_ids:
        raise ValueError("至少需要一项合并或退役操作")
    if keep_id in retire_ids or drop_id in retire_ids:
        raise ValueError("参与合并的 tip 不能同时出现在退役列表")

    before = db.skill_tips_list(limit=10000)
    tips_by_id = {row["id"]: row for row in before}
    operations = []
    if merge_requested:
        keep = _active_tip(tips_by_id, keep_id)
        drop = _active_tip(tips_by_id, drop_id)
        if keep["skill"] != drop["skill"]:
            raise ValueError("只能合并同技能 tip")
        operations.append({
            "type": "merge",
            "keep_id": keep_id,
            "drop_id": drop_id,
            "skill": keep["skill"],
            "merged_tip": merged_tip.strip(),
            "merged_situation": merged_situation,
        })
    for tip_id in retire_ids:
        row = _active_tip(tips_by_id, tip_id)
        operations.append({"type": "retire", "tip_id": tip_id, "skill": row["skill"]})

    report = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "dry_run": dry_run,
        "reason": reason.strip(),
        "max_injections_per_skill": db.MAX_TIP_INJECTIONS_PER_SKILL,
        "operations": operations,
        "before": before,
        "after": None,
        "history_policy": "不修改 review_queue、tip_events 或历史 thought_trace",
        "caution": "收敛依据为内容重叠与确定性规则覆盖；小样本分数不单独触发退休。",
    }
    if dry_run:
        return report

    if merge_requested:
        merged = db.skill_tips_merge(
            keep_id, drop_id, merged_tip.strip(), merged_situation,
        )
        db.learning_journal_save(
            None, "converge", "skill.tips", merged["skill"],
            f"tip #{drop_id} 合并进 #{keep_id} 并退役；{reason.strip()}", 1,
        )
    for tip_id in retire_ids:
        row = tips_by_id[tip_id]
        db.skill_tips_set_status(tip_id, "retired")
        db.learning_journal_save(
            None, "converge", "skill.tips", row["skill"],
            f"tip #{tip_id} 退役；{reason.strip()}", 0,
        )
    report["after"] = db.skill_tips_list(limit=10000)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--merge", nargs=2, type=int, metavar=("KEEP_ID", "DROP_ID"))
    parser.add_argument("--tip", default="", help="合并后的完整 tip 文案")
    parser.add_argument("--situation", help="合并后的适用场景；缺省保留 keep tip 的场景")
    parser.add_argument("--retire", type=int, action="append", default=[], help="退役 active tip ID，可重复")
    parser.add_argument("--reason", required=True, help="人工收敛理由")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    merge = args.merge or (None, None)
    report = apply_convergence(
        keep_id=merge[0], drop_id=merge[1], merged_tip=args.tip,
        merged_situation=args.situation, retire_ids=args.retire,
        reason=args.reason, dry_run=args.dry_run,
    )
    if args.dry_run:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    out = args.out or BASE_DIR / "reports" / f"p2_tip_convergence_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    active = [row["id"] for row in report["after"] if row["status"] == "active"]
    print("SUMMARY " + json.dumps({"active_tip_ids": active, "operations": report["operations"]}, ensure_ascii=False))
    print(f"报告：{out.resolve()}")


if __name__ == "__main__":
    main()
