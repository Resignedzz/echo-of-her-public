#!/usr/bin/env python
"""检索评测：固定问题集 + 期望要点，离线确定性回归 + 可选在线评分。

用法：
  python scripts/eval_retrieval.py                    # 离线确定性评测（CI 用，不联网、不调 LLM）
  python scripts/eval_retrieval.py --live             # 真实检索 + LLM 合成，按期望要点打分
  python scripts/eval_retrieval.py --live --limit 10  # 只跑前 10 条
  python scripts/eval_retrieval.py --dataset evaluation/retrieval_questions.jsonl --out reports

离线模式只检查检索管线的确定性决策：查询清洗、意图识别（时效/官方/对比）、
缺口补查、来源可信度排序。它不依赖网络与模型，适合 CI 回归。
在线模式会真实调用 researcher（搜索 + LLM），计算要点覆盖率、引用、来源数、
官方命中与延迟，产出 Markdown/JSON 报告；需要网络与模型可用。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_DATASET = REPO_ROOT / "evaluation" / "retrieval_questions.jsonl"
DEFAULT_OUT = REPO_ROOT / "reports"


# ─── 数据集 ─────────────────────────────────────────


def load_dataset(path: Path | str = DEFAULT_DATASET) -> list[dict]:
    """读取 JSONL 评测集，逐行校验必要字段。"""
    path = Path(path)
    cases: list[dict] = []
    with path.open("r", encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                case = json.loads(line)
            except json.JSONDecodeError as e:
                raise ValueError(f"{path}:{lineno} JSON 解析失败: {e}") from e
            for key in ("id", "question", "key_points", "expect"):
                if key not in case:
                    raise ValueError(f"{path}:{lineno} 缺少字段 {key}")
            if not isinstance(case["key_points"], list) or not case["key_points"]:
                raise ValueError(f"{path}:{lineno} key_points 不能为空")
            cases.append(case)
    if not cases:
        raise ValueError(f"{path} 没有评测样本")
    return cases


# ─── 离线确定性评测 ─────────────────────────────────


def check_offline_case(case: dict) -> dict:
    """单条样本的确定性检查（无网络、无 LLM）。"""
    from src.skills.search_tools import (
        build_gap_queries,
        is_comparison_query,
        rank_results,
        SearchResult,
        _wants_fresh,
    )
    from src.skills.skills.researcher import (
        _search_query,
        user_requires_official_source,
    )

    failures: list[str] = []
    question = case["question"]
    expect = case["expect"]

    cleaned = _search_query(question)
    if not cleaned:
        failures.append("查询清洗后为空")
    if re.match(r"^(?:查一下|查一查|搜一下|搜一搜|搜索|查询|检索)", cleaned):
        failures.append("查询清洗后仍带口语前缀")

    fresh = _wants_fresh(question)
    if fresh != bool(expect.get("fresh")):
        failures.append(f"时效判断={fresh}，期望={expect.get('fresh')}")

    official = user_requires_official_source(question)
    if official != bool(expect.get("official")):
        failures.append(f"官方来源判断={official}，期望={expect.get('official')}")

    comparison = is_comparison_query(question)
    if comparison != bool(expect.get("comparison")):
        failures.append(f"对比判断={comparison}，期望={expect.get('comparison')}")

    entities = case.get("entities") or []
    if expect.get("comparison") and entities:
        gaps = build_gap_queries(question, [])
        if not gaps:
            failures.append("对比问题未生成补充查询")
        else:
            joined = " ".join(gaps).lower()
            missing = [e for e in entities if e.lower() not in joined]
            if missing:
                failures.append(f"补充查询缺少实体: {missing}")

    fixtures = case.get("fixture_sources") or []
    top_host = case.get("expect_top_host")
    if fixtures and top_host:
        results = [
            SearchResult(
                title=f.get("title", ""),
                snippet=f.get("snippet", ""),
                url=f.get("url", ""),
                relevance=float(f.get("relevance", 1.0)),
            )
            for f in fixtures
        ]
        ranked = rank_results(results, fresh=bool(expect.get("fresh")))
        got_host = urlparse(ranked[0].url).netloc.lower()
        if got_host != top_host:
            failures.append(f"可信度排序首位={got_host}，期望={top_host}")

    if len(case["key_points"]) < 2:
        failures.append("期望要点少于 2 条")

    return {
        "id": case["id"],
        "category": case.get("category", ""),
        "question": question,
        "ok": not failures,
        "failures": failures,
    }


def run_offline(cases: list[dict]) -> dict:
    results = [check_offline_case(c) for c in cases]
    passed = sum(1 for r in results if r["ok"])
    total = len(results)
    by_category: dict[str, dict] = {}
    for r in results:
        bucket = by_category.setdefault(r["category"], {"total": 0, "passed": 0})
        bucket["total"] += 1
        bucket["passed"] += int(r["ok"])
    return {
        "mode": "offline",
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": passed / total if total else 0.0,
        "by_category": by_category,
        "cases": results,
    }


# ─── 在线评测（真实检索 + LLM） ─────────────────────


def _build_live_skill():
    from src.skills import skill_growth
    from src.skills.skills.researcher import ResearcherSkill

    skill = ResearcherSkill()
    stage1 = skill_growth.EvolutionStage(
        stage=1, name="研究员", icon="🔍", unlock_level=1, title="探索者",
        description="", abilities=[], color="#64b5f6",
    )
    skill.get_current_stage = lambda: stage1
    skill._get_evolution_injection = lambda: ""
    skill._get_preference_injection = lambda: ""
    skill._get_growth_injection = lambda: ""
    return skill


async def _run_live_case(skill, case: dict, depth: str) -> dict:
    from src.skills.base_skill import SkillContext

    question = case["question"]
    start = time.perf_counter()
    try:
        ctx = SkillContext(user_input=question, extra={})
        result = await skill._execute(ctx, query=question, depth=depth)
    except Exception as e:  # 单条失败不影响整份报告
        return {
            "id": case["id"], "category": case.get("category", ""),
            "question": question, "error": str(e), "passed": False,
        }

    elapsed = time.perf_counter() - start
    answer = result.output or ""
    data = result.data or {}
    key_points = case["key_points"]
    matched = [kp for kp in key_points if kp.lower() in answer.lower()]
    coverage = len(matched) / len(key_points) if key_points else 0.0
    sources = int(data.get("sources_count") or len(data.get("sources") or []))
    official_ok = (not case["expect"].get("official")) or bool(data.get("official_source_found"))
    passed = bool(result.success) and coverage >= 0.6 and official_ok and sources >= 1

    return {
        "id": case["id"],
        "category": case.get("category", ""),
        "question": question,
        "passed": passed,
        "success": bool(result.success),
        "coverage": round(coverage, 3),
        "matched_points": matched,
        "missing_points": [kp for kp in key_points if kp not in matched],
        "source_count": sources,
        "has_citation": bool(re.search(r"\[\d+\]", answer)),
        "official_required": bool(case["expect"].get("official")),
        "official_found": bool(data.get("official_source_found")),
        "research_rounds": data.get("research_rounds", 1),
        "multi_hop": bool(data.get("multi_hop")),
        "fulltext_sources": data.get("fulltext_sources", 0),
        "latency": round(elapsed, 2),
        "answer_chars": len(answer),
    }


async def run_live(cases: list[dict], depth: str = "brief") -> dict:
    skill = _build_live_skill()
    results = []
    for i, case in enumerate(cases, start=1):
        r = await _run_live_case(skill, case, depth)
        results.append(r)
        status = "PASS" if r.get("passed") else "FAIL"
        print(f"[{i}/{len(cases)}] {status} {case['id']} {r.get('latency', 0)}s", flush=True)

    ok = [r for r in results if r.get("passed")]
    scored = [r for r in results if "coverage" in r]
    return {
        "mode": "live",
        "depth": depth,
        "total": len(results),
        "passed": len(ok),
        "pass_rate": len(ok) / len(results) if results else 0.0,
        "avg_coverage": (sum(r["coverage"] for r in scored) / len(scored)) if scored else 0.0,
        "avg_source_count": (sum(r["source_count"] for r in scored) / len(scored)) if scored else 0.0,
        "avg_latency": (sum(r["latency"] for r in scored) / len(scored)) if scored else 0.0,
        "citation_rate": (sum(1 for r in scored if r["has_citation"]) / len(scored)) if scored else 0.0,
        "cases": results,
    }


# ─── 报告输出 ───────────────────────────────────────


def _write_reports(report: dict, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    mode = report.get("mode", "offline")
    json_path = out_dir / f"retrieval_eval_{mode}_{stamp}.json"
    md_path = out_dir / f"retrieval_eval_{mode}_{stamp}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path


def render_markdown(report: dict) -> str:
    mode = report.get("mode", "offline")
    lines = [f"# 检索评测报告（{mode}）", ""]
    lines.append(f"- 样本数：{report['total']}")
    lines.append(f"- 通过：{report['passed']}（{report['pass_rate'] * 100:.1f}%）")
    if mode == "live":
        lines.append(f"- 平均要点覆盖：{report['avg_coverage'] * 100:.1f}%")
        lines.append(f"- 平均来源数：{report['avg_source_count']:.1f}")
        lines.append(f"- 引用标注率：{report['citation_rate'] * 100:.1f}%")
        lines.append(f"- 平均延迟：{report['avg_latency']:.2f}s")
    else:
        lines.append(f"- 失败：{report['failed']}")
    lines.append("")
    lines.append("| 类别 | 通过 / 总数 |")
    lines.append("| --- | --- |")
    if mode == "offline":
        for cat, stat in sorted(report["by_category"].items()):
            lines.append(f"| {cat} | {stat['passed']} / {stat['total']} |")
    else:
        by_cat: dict[str, dict] = {}
        for r in report["cases"]:
            bucket = by_cat.setdefault(r.get("category", ""), {"total": 0, "passed": 0})
            bucket["total"] += 1
            bucket["passed"] += int(bool(r.get("passed")))
        for cat, stat in sorted(by_cat.items()):
            lines.append(f"| {cat} | {stat['passed']} / {stat['total']} |")
    lines.append("")
    lines.append("## 失败样本")
    failed = [r for r in report["cases"] if not r.get("passed") and not r.get("ok")]
    if not failed:
        lines.append("无")
    else:
        for r in failed:
            if mode == "live":
                if r.get("error"):
                    detail = f"错误：{r['error']}"
                else:
                    missing = "、".join(r.get("missing_points") or []) or "无"
                    detail = f"覆盖 {r.get('coverage', 0) * 100:.0f}%，缺失要点：{missing}"
            else:
                detail = "；".join(r.get("failures") or [r.get("error", "")])
            lines.append(f"- `{r['id']}` {r.get('question', '')} — {detail}")
    return "\n".join(lines) + "\n"


# ─── CLI ────────────────────────────────────────────


def main() -> int:
    ap = argparse.ArgumentParser(description="Echo of Her 检索评测")
    ap.add_argument("--dataset", default=str(DEFAULT_DATASET))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--live", action="store_true", help="真实检索 + LLM 评分（需联网）")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 条（0 表示全部）")
    ap.add_argument("--depth", default="brief", choices=["brief", "standard", "deep"])
    args = ap.parse_args()

    cases = load_dataset(args.dataset)
    if args.limit > 0:
        cases = cases[: args.limit]

    if args.live:
        report = asyncio.run(run_live(cases, depth=args.depth))
        threshold = 0.6
    else:
        report = run_offline(cases)
        threshold = 1.0

    json_path, md_path = _write_reports(report, Path(args.out))
    print(f"\n通过率 {report['passed']}/{report['total']} = {report['pass_rate'] * 100:.1f}%")
    print(f"报告：{md_path}")
    print(f"JSON：{json_path}")
    return 0 if report["pass_rate"] >= threshold else 1


if __name__ == "__main__":
    raise SystemExit(main())
