"""能力适配器（D 的装配层）：让 granted 的能力真正能被调用。

manifest 约定（存在 `capabilities.manifest`）：

    {
      "adapter": "web_public_info",   # 代码里注册的适配器名，空串表示未接入
      "data_source": "public_web",    # 数据来源说明
      "auth": "none",                 # none / env:ENV_NAME / user_key
      "rate_limit": 6,                # 每 60 秒每会话最多调用次数
      "timeout": 20.0,
      "realtime": false,              # 结果是否代表实时数据
      "disclosure": "..."             # 必须随结果返回的边界说明
    }

适配器只做只读取数：不登录账号、不下单、不支付、不替用户行动。
没有适配器的能力返回 `adapter_missing`，而不是编造结果。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections import defaultdict
from typing import Awaitable, Callable

from . import capability, db

log = logging.getLogger(__name__)

AdapterFn = Callable[[str, dict], Awaitable[dict]]

ADAPTERS: dict[str, AdapterFn] = {}
_RATE: dict[tuple[str, str], list[float]] = defaultdict(list)
DEFAULT_TIMEOUT = 20.0
# 定向补检索至少要有这么多剩余预算，否则宁可只用首轮结果，避免整个调用超时
MIN_RETRY_BUDGET = 6.0


def register_adapter(name: str, fn: AdapterFn) -> None:
    ADAPTERS[name] = fn


def list_adapters() -> list[str]:
    return sorted(ADAPTERS)


def match_granted(sid: str, message: str, min_hits: int = 2) -> dict | None:
    """在已授权且已装配适配器的能力里，找与这句话最相关的一项。

    命中两个关键词，或命中任一多字关键词（「车票」「高铁」「外卖」这类
    本身已足够具体），才算匹配；单个「票」「买」这类单字不单独触发，
    避免把「发票怎么开」误判成票务查询。
    """
    if not message:
        return None
    best, best_score = None, 0
    for cap in capability.list_capabilities(sid):
        if cap.get("status") != "granted":
            continue
        if not (cap.get("manifest") or {}).get("adapter"):
            continue
        keywords = [k for k in capability.keywords_for(cap.get("name", "")) if k]
        hits = sum(1 for k in keywords if k in message)
        strong = any(len(k) >= 2 and k in message for k in keywords)
        if hits < min_hits and not strong:
            continue
        score = hits + (2 if strong else 0)
        if score > best_score:
            best, best_score = cap, score
    return best


# ─── 内置适配器 ─────────────────────────────────────

async def _web_public_info(query: str, params: dict) -> dict:
    """公开网页/百科检索。只返回公开资料，不声称实时余票。"""
    from .skills.search_tools import web_search
    resp = await web_search(query, limit=int(params.get("limit", 5)))
    return {
        "query": query,
        "source": resp.source,
        "results": [r.to_dict() for r in resp.results],
    }


async def _ticket_public_info(query: str, params: dict) -> dict:
    """票务公开资料：检索 + 结构化整理，字段太稀时补一次定向检索。"""
    from . import ticket_extract
    from .skills.search_tools import web_search
    limit = int(params.get("limit", 10))
    budget = float(params.get("_budget") or DEFAULT_TIMEOUT)
    started = time.monotonic()

    resp = await web_search(query, limit=limit)
    merged = ticket_extract.merge_results(
        query, [r.to_dict() for r in resp.results])
    trains = ticket_extract.extract_trains(merged)
    source = resp.source

    if ticket_extract.needs_more(trains):
        remaining = budget - (time.monotonic() - started)
        if remaining > MIN_RETRY_BUDGET:
            extra_query = ticket_extract.targeted_query(query)
            try:
                extra = await asyncio.wait_for(
                    web_search(extra_query, limit=limit),
                    timeout=max(2.0, remaining - 1.0),
                )
            except Exception as e:  # 定向检索失败就沿用首轮结果
                log.warning(f"[ticket] 定向检索失败（已忽略）: {e}")
            else:
                merged = ticket_extract.merge_results(
                    query, [r.to_dict() for r in extra.results])
                trains = ticket_extract.extract_trains(merged)
                source = source or extra.source

    return {
        "query": query,
        "source": source,
        "results": merged,
        "trains": trains,
    }


register_adapter("web_public_info", _web_public_info)
register_adapter("ticket_public_info", _ticket_public_info)


# ─── 调用 ──────────────────────────────────────────

def _rate_limited(sid: str, name: str, limit: int) -> bool:
    if not limit:
        return False
    now = time.time()
    bucket = _RATE[(sid, name)]
    bucket[:] = [t for t in bucket if now - t < 60]
    if len(bucket) >= limit:
        return True
    bucket.append(now)
    return False


def _finish(name, sid, t0, ok, error_kind="", error="", data=None,
            disclosure="", realtime=False, source=""):
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    try:
        db.tool_invocation_add(
            sid, f"capability:{name}", source="capability", ok=ok,
            error_kind=error_kind, error=error, elapsed_ms=elapsed_ms,
            params=json.dumps({"query": (data or {}).get("query", "")},
                              ensure_ascii=False)[:400],
        )
    except Exception as e:
        log.warning(f"[capability] 适配器审计写入失败（已忽略）: {e}")
    return {
        "ok": bool(ok),
        "capability": name,
        "data": data or {},
        "error": (error or "")[:300],
        "error_kind": error_kind,
        "disclosure": disclosure,
        "realtime": bool(realtime),
        "data_source": source,
        "elapsed_ms": elapsed_ms,
    }


async def invoke(name: str, params: dict | None = None,
                 sid: str = "default") -> dict:
    """按 manifest 装配并调用能力适配器；永不抛异常。"""
    t0 = time.monotonic()
    sid = sid or "default"
    params = dict(params or {})
    cap = capability.get_capability(name, sid)
    if not cap:
        return _finish(name, sid, t0, False, "unknown_capability", "能力不存在")
    if cap.get("category") == "presence" or cap.get("status") == "blocked":
        return _finish(name, sid, t0, False, "unavailable", "这项受现实限制")
    if cap.get("status") not in ("available", "granted"):
        return _finish(name, sid, t0, False, "not_granted", "还没有获得这项能力的授权")

    manifest = cap.get("manifest") or {}
    disclosure = manifest.get("disclosure", "")
    realtime = manifest.get("realtime", False)
    source = manifest.get("data_source", "")
    adapter_name = manifest.get("adapter") or ""
    if not adapter_name:
        return _finish(name, sid, t0, False, "adapter_missing",
                       "尚未接入数据源适配器", disclosure=disclosure,
                       realtime=realtime, source=source)

    auth = str(manifest.get("auth") or "none")
    if auth.startswith("env:"):
        env_key = auth.split(":", 1)[1].strip()
        if not env_key or not os.environ.get(env_key):
            return _finish(name, sid, t0, False, "auth_missing",
                           f"缺少环境变量 {env_key}", disclosure=disclosure,
                           realtime=realtime, source=source)

    query = (params.get("query") or params.get("message") or "").strip()
    if not query:
        return _finish(name, sid, t0, False, "missing_param", "需要 query",
                       disclosure=disclosure, realtime=realtime, source=source)

    if _rate_limited(sid, name, int(manifest.get("rate_limit") or 0)):
        return _finish(name, sid, t0, False, "rate_limited",
                       "调用太频繁，请稍后再试", disclosure=disclosure,
                       realtime=realtime, source=source)

    fn = ADAPTERS.get(adapter_name)
    if fn is None:
        return _finish(name, sid, t0, False, "adapter_missing",
                       f"适配器未注册: {adapter_name}", disclosure=disclosure,
                       realtime=realtime, source=source)

    timeout = float(manifest.get("timeout") or DEFAULT_TIMEOUT)
    params.setdefault("_budget", timeout)
    try:
        data = await asyncio.wait_for(fn(query, params), timeout=timeout)
    except asyncio.TimeoutError:
        return _finish(name, sid, t0, False, "timeout", "适配器执行超时",
                       disclosure=disclosure, realtime=realtime, source=source)
    except Exception as e:
        return _finish(name, sid, t0, False, "exception",
                       f"{e.__class__.__name__}: {e}", disclosure=disclosure,
                       realtime=realtime, source=source)

    data = data if isinstance(data, dict) else {"result": data}
    data.setdefault("query", query)
    results = data.get("results")
    ok = not (isinstance(results, list) and not results)
    return _finish(name, sid, t0, ok, "" if ok else "empty",
                   "" if ok else "没有找到可用的公开结果", data=data,
                   disclosure=disclosure, realtime=realtime, source=source)
