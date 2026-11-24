"""Replay selected review_queue samples without mutating historical review state."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
import time
import urllib.request

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_DATABASE = WORKSPACE_ROOT / "echo-of-her-public" / "echo.db"
TERMINAL_CHECK_STATES = {"pass", "low", "unavailable", "invalid"}


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case-id", type=int, action="append", required=True)
    parser.add_argument("--batch", default="replay-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    parser.add_argument("--base-url", default="http://127.0.0.1:17580")
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--request-timeout", type=float, default=180)
    parser.add_argument("--check-timeout", type=float, default=150)
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def load_cases(database, case_ids):
    placeholders = ",".join("?" for _ in case_ids)
    with sqlite3.connect(database) as conn:
        rows = conn.execute(
            f"SELECT id, payload FROM review_queue WHERE id IN ({placeholders})",
            case_ids,
        ).fetchall()
    payloads = {row_id: json.loads(payload) for row_id, payload in rows}
    missing = [case_id for case_id in case_ids if case_id not in payloads]
    if missing:
        raise ValueError(f"review_queue ids not found: {missing}")

    cases = []
    for case_id in case_ids:
        payload = payloads[case_id]
        message = payload.get("user_msg")
        if not message:
            raise ValueError(f"review_queue id {case_id} has no user_msg")
        cases.append({
            "case_id": case_id,
            "message": message,
            "expected_skill": payload.get("skill"),
            "original_score": payload.get("score"),
        })
    return cases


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


def latest_trace(database, sid, kind):
    with sqlite3.connect(database) as conn:
        row = conn.execute(
            "SELECT content FROM thought_trace WHERE sid=? AND kind=? ORDER BY id DESC LIMIT 1",
            (sid, kind),
        ).fetchone()
    return row[0] if row else None


def latest_review(database, sid):
    with sqlite3.connect(database) as conn:
        row = conn.execute(
            "SELECT payload FROM review_queue WHERE sid=? ORDER BY id DESC LIMIT 1",
            (sid,),
        ).fetchone()
    return json.loads(row[0]) if row else {}


def wait_for_check(database, sid, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        raw_check = latest_trace(database, sid, "check")
        if raw_check:
            try:
                check = json.loads(raw_check)
            except json.JSONDecodeError:
                check = {"status": "invalid", "issues": ["check payload is not JSON"]}
            if check.get("status") in TERMINAL_CHECK_STATES:
                return check
        time.sleep(2)
    return {"status": "missing_check", "issues": ["check did not reach a terminal state before timeout"]}


def actual_skill(database, sid):
    content = latest_trace(database, sid, "act") or ""
    match = re.search(r"调用\s+(\w+)", content)
    return match.group(1) if match else None


def replay_case(args, index, case):
    sid = f"{args.batch}-{index:02d}"
    reply, first_sec, sse_sec = chat(args.base_url, sid, case["message"], args.request_timeout)
    check = wait_for_check(args.database, sid, args.check_timeout)
    review = latest_review(args.database, sid)
    return {
        **case,
        "sid": sid,
        "actual_skill": actual_skill(args.database, sid),
        "first_sec": round(first_sec, 3) if first_sec is not None else None,
        "sse_sec": round(sse_sec, 3),
        "reply_len": len(reply),
        "has_code_block": "```" in reply,
        "has_url": bool(re.search(r"https?://", reply)),
        "has_repair_marker": "完整代码：" in reply or "可定位来源：" in reply,
        "check_status": check.get("status"),
        "check_score": review.get("score"),
        "check_issues": check.get("issues"),
        "reply_tail": reply[-500:],
    }


def main():
    args = parse_args()
    cases = load_cases(args.database, args.case_id)
    if args.dry_run:
        print(json.dumps({"dry_run": True, "cases": cases}, ensure_ascii=False, indent=2))
        return

    results = []
    for index, case in enumerate(cases, start=1):
        result = replay_case(args, index, case)
        results.append(result)
        print("CASE " + json.dumps(result, ensure_ascii=False), flush=True)
    print("SUMMARY " + json.dumps(results, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
