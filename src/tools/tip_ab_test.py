"""P2.3：有/无学习 tips 的配对小流量真实 HTTP 对照。

需要两个后端进程：对照进程 ECHO_LEARNING_TIPS=0，实验进程为 1。
测试 sid 使用 p2-live- 前缀，不触发复盘或生成新 tip。
"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
import time
import urllib.request

from ..config import DB_PATH

TERMINAL_CHECK_STATES = {"pass", "low", "unavailable", "invalid"}
CASES = [
    {
        "case_id": "coder-count",
        "skill": "coder",
        "message": '写代码：统计句子 "echo of her echo of code" 中每个单词出现次数，按单词排序打印。',
    },
    {
        "case_id": "coder-sorted",
        "skill": "coder",
        "message": "写一个 Python 函数，判断列表是否为升序并返回布尔值，附上调用示例。",
    },
    {
        "case_id": "research-sort",
        "skill": "researcher",
        "message": "查一下 Python 官方文档中 list.sort() 与 sorted() 的区别，给出官方文档来源。",
    },
    {
        "case_id": "research-cache",
        "skill": "researcher",
        "message": "查一下 MDN 对 HTTP 缓存中 Cache-Control: no-store 与 no-cache 的解释，比较二者区别并给出来源。",
    },
]


def chat(base_url, sid, message, timeout):
    body = json.dumps({"sid": sid, "message": message}).encode("utf-8")
    request = urllib.request.Request(
        base_url.rstrip("/") + "/api/chat",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    reply = ""
    first_sec = None
    started = time.monotonic()
    with urllib.request.urlopen(request, timeout=timeout) as response:
        for raw_line in response:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line.startswith("data: "):
                continue
            raw_payload = line[6:]
            if raw_payload == "[DONE]":
                break
            try:
                event = json.loads(raw_payload)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "text":
                if first_sec is None:
                    first_sec = time.monotonic() - started
                reply += event.get("content", "")
    return reply, first_sec, time.monotonic() - started


def wait_for_check(database, sid, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with sqlite3.connect(database) as conn:
            row = conn.execute(
                "SELECT score, content FROM thought_trace WHERE sid=? AND kind='check' "
                "ORDER BY id DESC LIMIT 1",
                (sid,),
            ).fetchone()
        if row:
            try:
                check = json.loads(row[1] or "{}")
            except json.JSONDecodeError:
                check = {"status": "invalid", "issues": ["check payload is not JSON"]}
            if check.get("status") in TERMINAL_CHECK_STATES:
                return {
                    "check_score": row[0],
                    "check_status": check.get("status"),
                    "check_issues": check.get("issues") or [],
                }
        time.sleep(2)
    return {"check_score": None, "check_status": "missing_check", "check_issues": []}


def turn_metadata(database, sid):
    with sqlite3.connect(database) as conn:
        act = conn.execute(
            "SELECT content FROM thought_trace WHERE sid=? AND kind='act' ORDER BY id DESC LIMIT 1",
            (sid,),
        ).fetchone()
        tip_rows = conn.execute(
            "SELECT DISTINCT tip_id FROM tip_events WHERE sid=? AND event='injected' ORDER BY tip_id",
            (sid,),
        ).fetchall()
    match = re.search(r"调用\s+(\w+)", act[0] if act else "")
    actual_skill = match.group(1) if match else ("direct" if act and "不动手" in act[0] else None)
    return actual_skill, [row[0] for row in tip_rows]


def run_turn(args, case, arm, repeat):
    sid = f"{args.batch}-r{repeat}-{case['case_id']}-{arm}"
    base_url = args.control_url if arm == "control" else args.treatment_url
    reply, first_sec, sse_sec = chat(base_url, sid, case["message"], args.request_timeout)
    actual_skill, tip_ids = turn_metadata(args.database, sid)
    if actual_skill == "direct":
        check = {"check_score": None, "check_status": "not_routed", "check_issues": []}
    else:
        check = wait_for_check(args.database, sid, args.check_timeout)
    result = {
        "case_id": case["case_id"],
        "expected_skill": case["skill"],
        "arm": arm,
        "repeat": repeat,
        "sid": sid,
        "first_sec": round(first_sec, 3) if first_sec is not None else None,
        "sse_sec": round(sse_sec, 3),
        "reply_len": len(reply),
        "has_code_block": "```" in reply,
        "has_url": bool(re.search(r"https?://", reply)),
        "has_citation": bool(re.search(r"\[\d+\]", reply)),
        "has_unverified_mark": "来源链接未核实" in reply,
        "reply_tail": reply[-800:],
        **check,
        "actual_skill": actual_skill,
        "injected_tip_ids": tip_ids,
    }
    return result


def _metrics(rows):
    scores = [r["check_score"] for r in rows if r["check_score"] is not None]
    first = [r["first_sec"] for r in rows if r["first_sec"] is not None]
    return {
        "turns": len(rows),
        "pass_turns": sum(r["check_status"] == "pass" for r in rows),
        "pass_rate": round(sum(r["check_status"] == "pass" for r in rows) / len(rows), 4) if rows else None,
        "avg_score": round(sum(scores) / len(scores), 4) if scores else None,
        "avg_first_sec": round(sum(first) / len(first), 3) if first else None,
    }


def summarize(turns):
    def route_invalid(r):
        return r.get("actual_skill") != r["expected_skill"]

    def assignment_invalid(r):
        return ((r["arm"] == "control" and r["injected_tip_ids"])
                or (r["arm"] == "treatment" and not r["injected_tip_ids"]))

    invalid_routing = [
        {"sid": r["sid"], "arm": r["arm"], "actual_skill": r.get("actual_skill")}
        for r in turns if route_invalid(r)
    ]
    invalid_assignment = [
        {"sid": r["sid"], "arm": r["arm"], "tip_ids": r["injected_tip_ids"]}
        for r in turns if not route_invalid(r) and assignment_invalid(r)
    ]
    eligible = [r for r in turns if not route_invalid(r) and not assignment_invalid(r)]

    by_arm = {arm: _metrics([r for r in eligible if r["arm"] == arm]) for arm in ("control", "treatment")}
    by_skill = {}
    for skill in sorted({r["expected_skill"] for r in eligible}):
        rows = [r for r in eligible if r["expected_skill"] == skill]
        by_skill[skill] = {
            arm: _metrics([r for r in rows if r["arm"] == arm])
            for arm in ("control", "treatment")
        }
    pairs = []
    for key in sorted({(r["case_id"], r["repeat"]) for r in eligible}):
        rows = [r for r in eligible if (r["case_id"], r["repeat"]) == key]
        control = next((r for r in rows if r["arm"] == "control"), None)
        treatment = next((r for r in rows if r["arm"] == "treatment"), None)
        if control and treatment:
            pairs.append({
                "case_id": key[0],
                "repeat": key[1],
                "score_delta": (
                    round(treatment["check_score"] - control["check_score"], 4)
                    if control["check_score"] is not None and treatment["check_score"] is not None
                    else None
                ),
                "control_status": control["check_status"],
                "treatment_status": treatment["check_status"],
            })
    return {
        "eligible_turns": len(eligible),
        "by_arm": by_arm,
        "by_skill": by_skill,
        "pairs": pairs,
        "invalid_routing": invalid_routing,
        "invalid_assignment": invalid_assignment,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control-url", default="http://127.0.0.1:17581")
    parser.add_argument("--treatment-url", default="http://127.0.0.1:17580")
    parser.add_argument("--database", type=Path, default=DB_PATH)
    parser.add_argument("--batch", default="p2-live-p23-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--case", action="append", choices=[case["case_id"] for case in CASES],
                        help="只运行指定案例，可重复；缺省运行全部")
    parser.add_argument("--request-timeout", type=float, default=180)
    parser.add_argument("--check-timeout", type=float, default=150)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.repeats < 1:
        raise ValueError("--repeats 必须 >= 1")
    cases = [case for case in CASES if not args.case or case["case_id"] in args.case]
    if args.dry_run:
        print(json.dumps({
            "batch": args.batch,
            "turns": len(cases) * args.repeats * 2,
            "cases": cases,
            "control_url": args.control_url,
            "treatment_url": args.treatment_url,
        }, ensure_ascii=False, indent=2))
        return

    turns = []
    for repeat in range(1, args.repeats + 1):
        for index, case in enumerate(cases):
            arms = ("control", "treatment") if (repeat + index) % 2 else ("treatment", "control")
            for arm in arms:
                result = run_turn(args, case, arm, repeat)
                turns.append(result)
                print("TURN " + json.dumps(result, ensure_ascii=False), flush=True)

    report = {
        "batch": args.batch,
        "repeats": args.repeats,
        "control_url": args.control_url,
        "treatment_url": args.treatment_url,
        "cases": cases,
        "turns": turns,
        "summary": summarize(turns),
        "caution": "小流量配对结果只用于发现方向，不作为统计显著性或自动晋升依据。",
    }
    out = args.out or Path("reports") / f"p2_tip_ab_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SUMMARY " + json.dumps(report["summary"], ensure_ascii=False), flush=True)
    print(f"报告：{out.resolve()}", flush=True)


if __name__ == "__main__":
    main()
