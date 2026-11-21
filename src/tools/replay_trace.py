"""思考重放器（P1.4）

用途：验证某一轮回复里，某个上下文成分是否具有因果效力。
做法：读回该轮 think 步骤的快照（原始 messages），改动其中一处，
      用同样的方式再问一次模型，比较新旧回复的差异率。

差异率接近 0 → 该成分没影响结论（思考是装饰）
差异率明显 > 0 → 该成分确实驱动了输出（思考有因果力）

用法：
    python -m src.tools.replay_trace --list
    python -m src.tools.replay_trace --turn 7f3a2c91b0d4 --drop-fact 42
    python -m src.tools.replay_trace --turn 7f3a2c91b0d4 --replace "上海=>杭州"
    python -m src.tools.replay_trace --turn 7f3a2c91b0d4 --strip "事实"
"""

import argparse
import asyncio
import difflib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import src.config  # noqa: F401  确保 .env 已加载
from src import db, llm


def _load(turn_id):
    rows = db.thought_trace_turn(turn_id)
    if not rows:
        print(f"未找到轨迹：{turn_id}")
        return None, None
    think = next((r for r in rows if r["kind"] == "think"), None)
    reply = next((r for r in rows if r["kind"] == "reply"), None)
    if not think or not think.get("snapshot"):
        print("该轮没有 think 快照，无法重放")
        return None, None
    return json.loads(think["snapshot"]), (reply["content"] if reply else "")


def _apply(messages, args):
    """按参数改动快照，返回 (改动后的 messages, 改动说明)"""
    before = json.dumps(messages, ensure_ascii=False)
    after = before

    if args.drop_fact:
        # 事实通常以 "- " 开头的行注入 system，按 id 或前 20 字匹配
        lines = after.split("\n")
        kept = [ln for ln in lines if args.drop_fact not in ln]
        removed = len(lines) - len(kept)
        after = "\n".join(kept)
        note = f"删除含「{args.drop_fact}」的行 {removed} 条"

    elif args.replace:
        if "=>" not in args.replace:
            raise SystemExit("--replace 格式应为 旧文本=>新文本")
        old, new = args.replace.split("=>", 1)
        cnt = after.count(old)
        after = after.replace(old, new)
        note = f"替换「{old}」→「{new}」共 {cnt} 处"

    elif args.strip:
        lines = after.split("\n")
        kept = [ln for ln in lines if args.strip not in ln]
        after = "\n".join(kept)
        note = f"移除含「{args.strip}」的行 {len(lines) - len(kept)} 条"

    else:
        note = "未做改动（对照组：只验证采样波动）"

    return json.loads(after), note


async def main():
    ap = argparse.ArgumentParser(description="思考重放：验证上下文成分的因果效力")
    ap.add_argument("--list", action="store_true", help="列出最近的轮次")
    ap.add_argument("--turn", help="要重放的 turn_id")
    ap.add_argument("--drop-fact", help="删除快照中含该字符串的行")
    ap.add_argument("--replace", help="替换文本，格式 旧=>新")
    ap.add_argument("--strip", help="删除含该字符串的整行")
    ap.add_argument("--max-tokens", type=int, default=800)
    ap.add_argument("--temperature", type=float, default=0.0,
                    help="重放温度，默认 0 以保证可复现")
    ap.add_argument("--expect", help="确定性探针：新回复中应出现的字符串")
    ap.add_argument("--absent", help="确定性探针：新回复中不应出现的字符串")
    ap.add_argument("--controls", type=int, default=1,
                    help="对照组次数：不改动重放，用于测采样噪声基线")
    args = ap.parse_args()

    if args.list or not args.turn:
        rows = db.thought_trace_recent(limit=20)
        if not rows:
            print("还没有任何轨迹，先跑几轮对话")
            return
        print(f"{'turn_id':<14}{'步骤':>4}  sid")
        for r in rows:
            print(f"{r['turn_id']:<14}{r['steps']:>4}  {r['sid']}")
        return

    messages, original = _load(args.turn)
    if messages is None:
        return

    mutated, note = _apply(messages, args)
    print(f"改动：{note}")
    print("重放中...")

    new_reply = llm.chat_once(mutated, max_tokens=args.max_tokens,
                              temperature=args.temperature)
    new_reply = (new_reply or "").strip()

    if not original or not new_reply:
        print("缺少原文或新回复，无法比较")
        print("--- 新回复 ---")
        print(new_reply[:500])
        return

    def div(text):
        return round(1 - difflib.SequenceMatcher(None, original, text).ratio(), 3)

    def same_conclusion(text):
        """用 LLM 判官判断两段回答的结论是否一致（忽略措辞差异）"""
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

    divergence = div(new_reply)
    mutation_same = same_conclusion(new_reply)

    # 对照组：不改动、同样温度重放，衡量纯粹的采样噪声
    controls = []
    control_same = []
    control_texts = []
    for _ in range(max(0, args.controls)):
        r = llm.chat_once(messages, max_tokens=args.max_tokens,
                          temperature=args.temperature)
        r = (r or "").strip()
        if r:
            controls.append(div(r))
            control_same.append(same_conclusion(r))
            control_texts.append(r)
    baseline = round(sum(controls) / len(controls), 3) if controls else 0.0
    excess = round(divergence - baseline, 3)

    print(f"\n干预组：文本差异率 {divergence}，结论{'一致' if mutation_same else '改变'}")
    print(f"对照组：文本差异率 {baseline}（n={len(controls)}，纯采样噪声），"
          f"结论{'全部一致' if all(control_same) else '本身就不稳定'}")
    print(f"净效应 excess = {excess}")

    if controls and not all(control_same):
        print("判定：对照组自己都判不一致 → 噪声过大，本次结果不可信（加 --controls）")
    elif not mutation_same and all(control_same):
        print("判定：该成分确实驱动了结论 → 思考有因果力")
    elif mutation_same and all(control_same):
        print("判定：改了它结论也不变 → 该成分是装饰")
    else:
        print("判定：信号混杂，建议增加对照组次数复测")

    # 确定性探针：比文本相似度稳，适合"替换实体 / 删事实"这类干预
    if args.expect or args.absent:
        def probe(text):
            if args.expect and args.expect not in text:
                return False
            if args.absent and args.absent in text:
                return False
            return True

        mut_ok = probe(new_reply)
        ctrl_pass = [probe(t) for t in control_texts]
        print(f"探针：干预组{'通过' if mut_ok else '未通过'}；"
              f"对照组通过 {sum(ctrl_pass)}/{len(ctrl_pass)}")
        if not mut_ok:
            print("探针判定：干预没有体现在回复里 → 该成分未被使用")
        elif ctrl_pass and not any(ctrl_pass):
            print("探针判定：只有干预组通过 → 该成分确实驱动了输出")
        else:
            print("探针判定：对照组也通过 → 探针区分力不足，换更独特的字符串")

    print("\n--- 原回复（前 200 字）---")
    print(original[:200])
    print("\n--- 新回复（前 200 字）---")
    print(new_reply[:200])


if __name__ == "__main__":
    asyncio.run(main())
