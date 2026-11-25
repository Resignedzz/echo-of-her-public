"""统一工具注册与调用层。

把散落的「直接调 skill_manager」收口成一份可查询、可审计的工具清单：
- 每个工具有参数 schema、超时、风险、可选授权 scope、启停状态；
- 所有调用走同一入口：存在性 → 启停 → 权限 → 必填参数 → 超时 → 审计；
- 失败返回结构化错误，不抛异常，聊天链路可以静默降级；
- 每次调用写 `tool_invocations`，`/api/tools` 直接展示健康度。

本模块只做注册与调用，不创建新技能，也不执行未声明的外部动作。
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

from . import db, mcp_client, tip_tracking
from .skills import skill_manager
from .skills.base_skill import SkillContext, SkillResult

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 20.0
DISABLED_KEY = "tools.disabled"

# 各工具的运行参数；未列出的技能使用默认值
TOOL_DEFAULTS = {
    "researcher": {"timeout": 45.0, "risk": "low", "capability": "research.web"},
    "writer": {"timeout": 20.0, "risk": "low", "capability": "writing.draft"},
    "coder": {"timeout": 20.0, "risk": "medium", "capability": "coding.python"},
}


def _disabled() -> set[str]:
    raw = db.profile_get(DISABLED_KEY, "[]") or "[]"
    try:
        data = json.loads(raw)
        return {str(x) for x in data} if isinstance(data, list) else set()
    except Exception:
        return set()


def _entry(info: dict) -> dict:
    name = info.get("name", "")
    cfg = TOOL_DEFAULTS.get(name, {})
    return {
        "name": name,
        "display_name": info.get("display_name", ""),
        "description": info.get("description", ""),
        "icon": info.get("icon", "✨"),
        "category": info.get("category", "general"),
        "params_schema": info.get("params_schema") or {},
        "timeout": float(cfg.get("timeout", DEFAULT_TIMEOUT)),
        "risk": cfg.get("risk", "low"),
        "grant_scope": cfg.get("grant_scope", ""),
        "capability": cfg.get("capability", ""),
        "enabled": name not in _disabled(),
        "health": health(name),
        "source": "skill",
        "server": "",
    }


def _mcp_entry(spec: dict) -> dict:
    name = spec.get("name", "")
    return {
        "name": name,
        "display_name": spec.get("display_name") or name,
        "description": spec.get("description", ""),
        "icon": "🔌",
        "category": "mcp",
        "params_schema": spec.get("params_schema") or {},
        "timeout": 30.0,
        "risk": "medium",
        "grant_scope": "",
        "capability": "",
        "enabled": name not in _disabled(),
        "health": health(name),
        "source": "mcp",
        "server": spec.get("server", ""),
    }


def list_tools() -> list[dict]:
    """当前注册的所有工具，附带健康度。"""
    tools = [_entry(info) for info in skill_manager.list_skills()]
    try:
        tools.extend(_mcp_entry(spec) for spec in mcp_client.list_tool_specs())
    except Exception as e:
        log.warning(f"[tools] MCP 工具清单读取失败（已忽略）: {e}")
    return tools


def get_tool(name: str) -> dict | None:
    for info in skill_manager.list_skills():
        if info.get("name") == name:
            return _entry(info)
    try:
        for spec in mcp_client.list_tool_specs():
            if spec.get("name") == name:
                return _mcp_entry(spec)
    except Exception as e:
        log.warning(f"[tools] MCP 工具查询失败（已忽略）: {e}")
    return None


def set_enabled(name: str, enabled: bool) -> bool:
    """启用/停用工具；返回是否找到该工具。"""
    if not get_tool(name):
        return False
    disabled = _disabled()
    if enabled:
        disabled.discard(name)
    else:
        disabled.add(name)
    db.profile_set(DISABLED_KEY, json.dumps(sorted(disabled), ensure_ascii=False))
    return True


def health(name: str, limit: int = 20) -> dict:
    """最近 N 次调用的成功率与最后错误；没有调用记录时返回 None 值。"""
    try:
        rows = db.tool_invocations_recent(name, limit)
    except Exception:
        rows = []
    calls = len(rows)
    ok = sum(1 for r in rows if r.get("ok"))
    last_error = ""
    last_ok_at = None
    for r in rows:
        if r.get("ok") and last_ok_at is None:
            last_ok_at = r.get("created_at")
        if not r.get("ok") and not last_error:
            last_error = r.get("error") or r.get("error_kind") or ""
    return {
        "calls": calls,
        "success_rate": round(ok / calls, 3) if calls else None,
        "last_ok_at": last_ok_at,
        "last_error": last_error,
    }


def _input_text(params: dict) -> str:
    for key in ("query", "topic", "task"):
        val = params.get(key)
        if isinstance(val, str) and val.strip():
            return val
    for val in params.values():
        if isinstance(val, str) and val.strip():
            return val
    return ""


def _snapshot(params: dict) -> str:
    try:
        return json.dumps(params, ensure_ascii=False)[:400]
    except Exception:
        return ""


def _finish(name, sid, source, t0, params, ok, error_kind="", error="", result=None):
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    try:
        db.tool_invocation_add(
            sid, name, source=source, ok=ok, error_kind=error_kind,
            error=error, elapsed_ms=elapsed_ms, params=_snapshot(params),
        )
    except Exception as e:
        log.warning(f"[tools] 审计写入失败（已忽略）: {e}")
    out = {
        "ok": bool(ok),
        "tool": name,
        "output": (result.output or "") if result is not None else "",
        "data": (result.data or {}) if result is not None else {},
        "error": (error or (result.error if result is not None else ""))[:300],
        "error_kind": error_kind,
        "elapsed_ms": elapsed_ms,
    }
    if result is not None:
        out["_result"] = result
    return out


async def invoke(name: str, params: dict | None = None, sid: str = "default",
                 source: str = "api", turn_id: str | None = None,
                 timeout: float | None = None) -> dict:
    """统一调用入口。永不抛异常，返回 {ok, tool, output, data, error, error_kind, elapsed_ms}。"""
    t0 = time.monotonic()
    params = dict(params or {})
    entry = get_tool(name)
    if not entry:
        return _finish(name, sid, source, t0, params, False, "unknown_tool", f"未知工具: {name}")
    if not entry["enabled"]:
        return _finish(name, sid, source, t0, params, False, "disabled", "工具已停用")

    scope = entry.get("grant_scope")
    if scope and db.grants_get(scope) == "L2":
        return _finish(name, sid, source, t0, params, False, "permission",
                       f"{scope} 需要用户确认")

    schema = entry.get("params_schema") or {}
    missing = [
        key for key, spec in schema.items()
        if isinstance(spec, dict) and spec.get("required") and key not in params
    ]
    if missing:
        return _finish(name, sid, source, t0, params, False, "missing_param",
                       "缺少必填参数: " + ", ".join(missing))

    if entry.get("source") == "mcp":
        limit = timeout or entry.get("timeout") or 30.0
        out = await mcp_client.invoke_tool(name, params, timeout=limit)
        ok = bool(out.get("ok"))
        result = SkillResult(
            success=ok,
            output=out.get("output") or "",
            data=out.get("data") or {},
            error=out.get("error") or "",
        )
        return _finish(name, sid, source, t0, params, ok,
                       out.get("error_kind", ""), out.get("error", ""), result)

    ctx = SkillContext(user_input=_input_text(params), session_id=sid)
    token = tip_tracking.bind_turn(turn_id, sid, name) if turn_id else None
    try:
        result = await asyncio.wait_for(
            skill_manager.execute_skill(name, ctx, **params),
            timeout=float(timeout or entry["timeout"] or DEFAULT_TIMEOUT),
        )
    except asyncio.TimeoutError:
        return _finish(name, sid, source, t0, params, False, "timeout", "执行超时")
    except Exception as e:
        return _finish(name, sid, source, t0, params, False, "exception",
                       f"{e.__class__.__name__}: {e}")
    finally:
        if token is not None:
            tip_tracking.reset_turn(token)

    ok = bool(result.success)
    error_kind = ""
    if not ok:
        error_kind = "error"
    elif not (result.output or "").strip():
        error_kind = "empty"
    return _finish(name, sid, source, t0, params, ok, error_kind, result=result)
