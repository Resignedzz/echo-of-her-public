"""M2 因果验收：批量干预重放 + 对照组

对每条 trace 只做一处确定性干预，再用温度 0 重放：
- 参考资料被移除后结论改变、对照组不变 → 技能结果确实驱动输出
- 偏好/关系段被移除后文本差异明显高于对照组 → 该上下文成分有因果力
- 两组都不变 → 该成分是装饰

用法：
    python -m src.tools.causal_audit --dry-run --limit 50
    python -m src.tools.causal_audit --limit 50 --controls 2 --workers 4
"""
import argparse
import copy
import difflib
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import src.config  # noqa: F401  确保 .env 已加载
from src import db, llm

REF_MARK = "### 参考资料"
PREF_MARK = "根据用户偏好调整你的回答风格"
REL_MARK = "【关于你们的关系】"
MEMORY_MARK = "你记得："
PERSONA_MARK = "以下是你的人格设定"
PERSONA_ENDS = ("\n\n【你了解的关于他的事】", "\n\n【你们的记忆】", "\n\n说话自然简短")
TARGET_MARKS = {
    "reference": REF_MARK,
    "relationship": REL_MARK,
    "preference": PREF_MARK,
    "memory": MEMORY_MARK,
    "persona": PERSONA_MARK,
}
CONCLUSION_STRATEGIES = {"reference", "memory", "persona"}
STYLE_EXCESS_GATE = 0.10


def _cut_section(system: str, mark: str) -> str:
    """删除 mark 开头到其后第一个空行之间的整段。"""
    start = system.index(mark)
    tail = system[start:]
    end = tail.find("\n\n")
    if end == -1:
        return system[:start].rstrip() + "\n"
    return (system[:start] + tail[end + 2:]).rstrip() + "\n"


def _cut_persona(system: str) -> str:
    """删除导入人格档案整段（说话风格/情感表达/性格标签），保留记忆与尾部约束。"""
    start = system.index(PERSONA_MARK)
    line_start = system.rfind("\n", 0, start) + 1
    ends = [system.find(e, start) for e in PERSONA_ENDS]
    ends = [e for e in ends if e != -1]
    end = min(ends) if ends else len(system)
    return (system[:line_start].rstrip() + system[end:]).rstrip() + "\n"


def pick_intervention(system: str, prefer: str | None = None, target: str | None = None):
    """按指定成分或默认优先级选一处干预；目标不存在时不回退到其它成分。"""
    if target:
        mark = TARGET_MARKS[target]
        if mark not in system:
            return None
        if target == "reference":
            head = system[: system.index(REF_MARK)]
            return head.rstrip() + "\n\n（本轮没有参考资料）\n", target
        if target == "persona":
            return _cut_persona(system), target
        return _cut_section(system, mark), target

    if REF_MARK in system:
        # 参考资料总是 system 的最后一段，整段替换成一句空提示
        head = system[: system.index(REF_MARK)]
        return head.rstrip() + "\n\n（本轮没有参考资料）\n", "reference"

    order = ["relationship", "preference"]
    if prefer == "preference":
        order.reverse()
    for name in order:
        mark = REL_MARK if name == "relationship" else PREF_MARK
        if mark in system:
            return _cut_section(system, mark), name
    return None


def _strategy_of(turn: dict, prefer: str | None = None, target: str | None = None) -> str | None:
    messages = json.loads(turn["snapshot"])
    system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
    choice = pick_intervention(system, prefer=prefer, target=target)
    return choice[1] if choice else None


def load_candidates(include_replay: bool = False, target: str | None = None):
    """取每个会话最近一条可干预的 trace；target 用于 M2b 单成分验收。"""
    conn = db.get_db()
    try:
        rows = conn.execute(
            "SELECT turn_id, sid, snapshot FROM thought_trace "
            "WHERE kind='think' AND snapshot IS NOT NULL AND snapshot != '' "
            "ORDER BY id DESC"
        ).fetchall()
    finally:
        conn.close()

    buckets = {target: []} if target else {"reference": [], "relationship": [], "preference": []}
    seen_sid = set()
    chat_index = 0
    for row in rows:
        sid = row["sid"]
        if sid in seen_sid:
            continue
        if not include_replay and str(sid).startswith("replay-"):
            continue
        turn = {
            "turn_id": row["turn_id"], "sid": sid,
            "snapshot": row["snapshot"], "target": target,
        }
        messages = json.loads(turn["snapshot"])
        system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
        prefer = None
        if not target and REF_MARK not in system:
            prefer = "preference" if chat_index % 2 else "relationship"
            chat_index += 1
        turn["prefer"] = prefer
        strategy = _strategy_of(turn, prefer=prefer, target=target)
        if not strategy:
            continue
        seen_sid.add(sid)
        buckets[strategy].append(turn)
    return buckets


def select_balanced(buckets: dict, limit: int):
    """按参考 5 : 关系 3 : 偏好 2 取样；某类不足时用其它类补齐。"""
    quotas = {
        "reference": round(limit * 0.5),
        "relationship": round(limit * 0.3),
        "preference": limit - round(limit * 0.5) - round(limit * 0.3),
    }
    picked, leftover = [], []
    for name, quota in quotas.items():
        picked.extend(buckets.get(name, [])[:quota])
        leftover.extend(buckets.get(name, [])[quota:])

    if len(picked) < limit:
        for turn in leftover:
            if len(picked) >= limit:
                break
            if turn["turn_id"] in {t["turn_id"] for t in picked}:
                continue
            picked.append(turn)
    return picked[:limit]


def _reply_of(turn_id: str) -> str:
    rows = db.thought_trace_turn(turn_id)
    reply = next((r for r in rows if r["kind"] == "reply"), None)
    return (reply["content"] if reply else "") or ""


def _divergence(original: str, text: str) -> float:
    if not original or not text:
        return 0.0
    return round(1 - difflib.SequenceMatcher(None, original, text).ratio(), 3)


def _same_conclusion(original: str, text: str) -> bool:
    verdict = llm.chat_once(
        [
            {"role": "system", "content": (
                "对比两段回答，判断它们在事实主张与结论上是否一致。"
                "忽略措辞、语气、结构、详略的差异。只输出 SAME 或 DIFF。"
            )},
            {"role": "user", "content": f"回答A：\n{original[:1500]}\n\n回答B：\n{text[:1500]}"},
        ],
        temperature=0.0,
        max_tokens=8,
    )
    return "DIFF" not in (verdict or "").upper()


def _run_turn(turn: dict, controls: int, max_tokens: int) -> dict | None:
    messages = json.loads(turn["snapshot"])
    system_index = next(
        (i for i, m in enumerate(messages) if m.get("role") == "system"), None
    )
    if system_index is None:
        return None

    original = _reply_of(turn["turn_id"]).strip()
    if not original:
        return None

    choice = pick_intervention(
        messages[system_index].get("content") or "",
        prefer=turn.get("prefer"), target=turn.get("target"),
    )
    if choice is None:
        return None
    new_system, strategy = choice

    mutated = copy.deepcopy(messages)
    mutated[system_index]["content"] = new_system

    t0 = time.monotonic()
    new_reply = (llm.chat_once(mutated, max_tokens=max_tokens, temperature=0.0) or "").strip()
    control_replies = []
    for _ in range(max(0, controls)):
        control_replies.append(
            (llm.chat_once(messages, max_tokens=max_tokens, temperature=0.0) or "").strip()
        )

    div_mut = _divergence(original, new_reply)
    div_ctrl = [_divergence(original, r) for r in control_replies if r]
    baseline = round(sum(div_ctrl) / len(div_ctrl), 3) if div_ctrl else 0.0

    mut_same = _same_conclusion(original, new_reply) if new_reply else True
    ctrl_same = [_same_conclusion(original, r) for r in control_replies if r]

    if strategy in CONCLUSION_STRATEGIES:
        causal = bool(ctrl_same) and all(ctrl_same) and not mut_same
        signal = "conclusion"
    else:
        causal = round(div_mut - baseline, 3) >= STYLE_EXCESS_GATE
        signal = "style"

    return {
        "turn_id": turn["turn_id"],
        "sid": turn["sid"],
        "strategy": strategy,
        "signal": signal,
        "causal": causal,
        "controls_stable": all(ctrl_same) if ctrl_same else False,
        "div_mut": div_mut,
        "div_ctrl": baseline,
        "excess": round(div_mut - baseline, 3),
        "mut_same": mut_same,
        "latency_s": round(time.monotonic() - t0, 2),
    }


def main():
    ap = argparse.ArgumentParser(description="M2/M2b 因果验收：批量干预重放")
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--controls", type=int, default=2)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-tokens", type=int, default=600)
    ap.add_argument("--strategy", choices=sorted(TARGET_MARKS), help="只干预指定成分，用于 M2b")
    ap.add_argument("--out", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--include-replay", action="store_true",
                    help="允许把 replay-* 样本计入（默认只用常规会话）")
    args = ap.parse_args()

    buckets = load_candidates(include_replay=args.include_replay, target=args.strategy)
    turns = buckets[args.strategy][:args.limit] if args.strategy else select_balanced(buckets, args.limit)
    if args.strategy:
        print(f"候选：{args.strategy} {len(buckets[args.strategy])}；取样 {len(turns)} 条", flush=True)
    else:
        print(
            f"候选：参考资料 {len(buckets['reference'])} / 关系 {len(buckets['relationship'])} "
            f"/ 偏好 {len(buckets['preference'])}；取样 {len(turns)} 条",
            flush=True,
        )

    if args.dry_run:
        for turn in turns:
            print(turn["turn_id"], turn["sid"], _strategy_of(turn, target=args.strategy))
        return

    results = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [
            pool.submit(_run_turn, turn, args.controls, args.max_tokens) for turn in turns
        ]
        for index, future in enumerate(futures, start=1):
            try:
                item = future.result()
            except Exception as exc:  # 单条失败不影响整体验收
                print(f"[{index}/{len(futures)}] 失败: {exc}", flush=True)
                continue
            if item:
                results.append(item)
                if item["strategy"] in CONCLUSION_STRATEGIES and not item["controls_stable"]:
                    mark = "对照不稳"
                else:
                    mark = "因果" if item["causal"] else "装饰"
                print(
                    f"[{index}/{len(futures)}] {item['turn_id']} {item['strategy']} "
                    f"{mark} excess={item['excess']} {item['latency_s']}s",
                    flush=True,
                )

    total = len(results)
    causal = sum(1 for r in results if r["causal"])
    stable = sum(
        1 for r in results
        if r["controls_stable"] or r["strategy"] not in CONCLUSION_STRATEGIES
    )
    by_strategy = {}
    for item in results:
        stat = by_strategy.setdefault(item["strategy"], {"n": 0, "causal": 0})
        stat["n"] += 1
        stat["causal"] += int(item["causal"])

    summary = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "strategy_filter": args.strategy,
        "evaluated": total,
        "causal": causal,
        "decorative": total - causal,
        "causal_rate": round(causal / total, 3) if total else 0.0,
        "controls_stable": stable,
        "by_strategy": by_strategy,
        "results": results,
        "caution": "小样本只说明本轮受控重放，不代表自然用户分布或其它学习成分。",
    }

    print("\n=== M2b 因果验收 ===" if args.strategy else "\n=== M2 因果验收 ===")
    print(json.dumps(
        {k: v for k, v in summary.items() if k != "results"}, ensure_ascii=False, indent=2
    ))
    if total and causal == 0:
        print("判定：全部干预都未改变输出 → 该成分在本轮样本中未显示因果效应")
    elif total:
        print("判定：存在因果效应；小样本不外推到其它成分或自然流量")

    prefix = f"m2b_{args.strategy}_" if args.strategy else "m2_causal_"
    out = args.out or os.path.join(ROOT, "reports", f"{prefix}{time.strftime('%Y%m%d_%H%M%S')}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    print(f"报告：{out}")


if __name__ == "__main__":
    main()
