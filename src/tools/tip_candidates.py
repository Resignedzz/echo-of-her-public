"""P2.4：从人工复核过的低分 review 生成 draft 候选 tip。

调用方必须显式指定非争议 review_queue ID；本工具不改原低分记录、不激活 tip。
"""
import argparse
import json

from .. import db
from ..llm import reflect_low_score_review


def _load_case(case_id):
    row = db.review_queue_get(case_id)
    if not row or row["kind"] != "low_score_trace":
        raise ValueError(f"review_queue #{case_id} 不是 low_score_trace")
    payload = json.loads(row["payload"] or "{}")
    if not payload.get("skill") or not payload.get("user_msg"):
        raise ValueError(f"review_queue #{case_id} 缺少 skill 或 user_msg")
    return row, payload


def _existing_candidates():
    existing = {}
    for row in db.review_queue_list(limit=10000):
        if row["kind"] != "skill_tip":
            continue
        try:
            payload = json.loads(row["payload"] or "{}")
        except json.JSONDecodeError:
            continue
        source_id = payload.get("source_review_id")
        if source_id is not None:
            existing[int(source_id)] = row["id"]
    return existing


def generate_candidate(case_id):
    """为一条非争议低分样本生成至多一条 draft tip，并新增待审核记录。"""
    row, payload = _load_case(case_id)
    existing = _existing_candidates()
    if case_id in existing:
        return {
            "case_id": case_id,
            "status": "duplicate",
            "review_id": existing[case_id],
        }

    skill = payload["skill"]
    known = [r["tip"] for r in db.skill_tips_list(skill=skill, limit=20)]
    tips = reflect_low_score_review(payload, known_tips=known)
    if not tips:
        return {"case_id": case_id, "skill": skill, "status": "no_tip"}

    candidate = tips[0]
    tip_id = db.skill_tips_save(
        skill,
        candidate["situation"],
        candidate["tip"],
        candidate["confidence"],
        source_execution_id=case_id,  # P2.4：记录来源 low_score_trace 的 review id
        status="draft",
    )
    review_id = db.review_queue_add(row["sid"], "skill_tip", {
        "tip_id": tip_id,
        "skill": skill,
        "situation": candidate["situation"],
        "tip": candidate["tip"],
        "confidence": candidate["confidence"],
        "source_review_id": case_id,
        "source_turn_id": payload.get("turn_id"),
        "candidate_only": True,
    })
    db.learning_journal_save(
        row["sid"], "reflect", "skill.tips", skill,
        f"低分样本 #{case_id} 生成候选 tip #{tip_id}，等待人工审核", 1,
    )
    return {
        "case_id": case_id,
        "skill": skill,
        "status": "draft",
        "tip_id": tip_id,
        "review_id": review_id,
        **candidate,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case-id", type=int, action="append", required=True,
                        help="人工复核过的非争议 low_score_trace ID，可重复传入")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.dry_run:
        cases = []
        for case_id in args.case_id:
            row, payload = _load_case(case_id)
            cases.append({
                "case_id": case_id,
                "sid": row["sid"],
                "skill": payload["skill"],
                "score": payload.get("score"),
                "user_msg": payload["user_msg"],
            })
        print(json.dumps({"dry_run": True, "cases": cases}, ensure_ascii=False, indent=2))
        return

    results = []
    for case_id in args.case_id:
        result = generate_candidate(case_id)
        results.append(result)
        print("CANDIDATE " + json.dumps(result, ensure_ascii=False), flush=True)
    print("SUMMARY " + json.dumps(results, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
