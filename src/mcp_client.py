"""MCP（Model Context Protocol）stdio 客户端适配器。

只做三件事：按用户配置启动服务器、发现工具、调用工具。
不下载包、不自动安装、不继承主进程的全部环境变量。

外部工具统一命名为 `mcp.<server>.<tool>`，由 tool_registry 收口审计。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
from pathlib import Path

from . import db

log = logging.getLogger(__name__)

PROTOCOL_VERSION = "2025-06-18"
CLIENT_INFO = {"name": "echo-of-her", "version": "1.0.0"}
MAX_LINE = 4_000_000
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_ENV_KEEP = (
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC",
    "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
    "APPDATA", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
    "PROGRAMDATA", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
    "LANG", "LC_ALL",
)


class McpError(Exception):
    pass


def _resolve_command(command: str) -> tuple[str, bool]:
    """返回 (可执行路径, 是否需要 cmd /c)；Windows 的 .cmd/.bat 必须包一层。"""
    found = shutil.which(command) or command
    suffix = Path(found).suffix.lower()
    return found, suffix in (".cmd", ".bat")


def _child_env(extra: dict | None) -> dict:
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    for key, value in (extra or {}).items():
        if isinstance(key, str) and isinstance(value, str):
            env[key] = value
    return env


def _result_text(result) -> str:
    if not isinstance(result, dict):
        return str(result or "")
    parts = []
    for item in result.get("content") or []:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "text":
            parts.append(str(item.get("text") or ""))
        elif item.get("type") == "resource":
            res = item.get("resource") or {}
            parts.append(str(res.get("text") or res.get("uri") or ""))
        else:
            parts.append(f"[{item.get('type')}]")
    if not parts and result.get("structuredContent"):
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    return "\n".join(p for p in parts if p).strip()


def normalize_schema(schema) -> dict:
    """把 MCP 的 JSON Schema 转成项目里统一的参数表。"""
    schema = schema if isinstance(schema, dict) else {}
    props = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    out = {}
    for key, spec in props.items():
        item = dict(spec) if isinstance(spec, dict) else {}
        item["required"] = key in required
        out[key] = item
    return out


class McpConnection:
    def __init__(self, name: str, command: str, args: list[str], env: dict | None = None):
        self.name = name
        self.command = command
        self.args = list(args or [])
        self.env = dict(env or {})
        self.tools: list[dict] = []
        self.last_error = ""
        self._proc = None
        self._reader = None
        self._stderr = None
        self._pending: dict[int, asyncio.Future] = {}
        self._next_id = 0
        self._write_lock = asyncio.Lock()
        self._start_lock = asyncio.Lock()
        self._stderr_tail = ""

    def _alive(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def start(self):
        async with self._start_lock:
            if self._alive():
                return
            exe, needs_shell = _resolve_command(self.command)
            argv = [exe] + self.args
            if needs_shell and os.name == "nt":
                argv = [os.environ.get("COMSPEC", "cmd.exe"), "/c"] + argv
            try:
                self._proc = await asyncio.create_subprocess_exec(
                    *argv,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    env=_child_env(self.env),
                )
            except Exception as e:
                self.last_error = f"启动失败: {e}"
                raise McpError(self.last_error)
            self._reader = asyncio.create_task(self._read_loop())
            self._stderr = asyncio.create_task(self._drain_stderr())
            try:
                await self.request("initialize", {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": CLIENT_INFO,
                }, timeout=20)
            except Exception as e:
                await self.close()
                self.last_error = f"握手失败: {e}"
                raise McpError(self.last_error)
            await self.notify("notifications/initialized", {})

    async def _drain_stderr(self):
        try:
            while self._proc and self._proc.stderr:
                line = await self._proc.stderr.readline()
                if not line:
                    break
                text = line.decode("utf-8", "replace").strip()
                if text:
                    self._stderr_tail = (self._stderr_tail + "\n" + text)[-2000:]
        except Exception:
            pass

    async def _read_loop(self):
        proc = self._proc
        try:
            while proc and proc.stdout:
                line = await proc.stdout.readline()
                if not line:
                    break
                if len(line) > MAX_LINE:
                    log.warning(f"[mcp:{self.name}] 单行消息过大，已丢弃")
                    continue
                try:
                    msg = json.loads(line.decode("utf-8", "replace"))
                except Exception:
                    continue
                if not isinstance(msg, dict):
                    continue
                mid = msg.get("id")
                fut = self._pending.pop(mid, None) if mid is not None else None
                if fut is None or fut.done():
                    continue
                if "error" in msg:
                    err = msg.get("error") or {}
                    fut.set_exception(McpError(str(err.get("message") or err)))
                else:
                    fut.set_result(msg.get("result") or {})
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(McpError("MCP 进程已退出"))
            self._pending.clear()

    async def notify(self, method: str, params: dict):
        if not self._alive():
            raise McpError("MCP 进程未运行")
        payload = {"jsonrpc": "2.0", "method": method, "params": params}
        await self._send(payload)

    async def request(self, method: str, params: dict | None = None, timeout: float = 30.0):
        if not self._alive():
            raise McpError("MCP 进程未运行")
        self._next_id += 1
        mid = self._next_id
        fut = asyncio.get_running_loop().create_future()
        self._pending[mid] = fut
        payload = {"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}}
        try:
            await self._send(payload)
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(mid, None)

    async def _send(self, payload: dict):
        line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        async with self._write_lock:
            if not self._alive():
                raise McpError("MCP 进程未运行")
            self._proc.stdin.write(line)
            await self._proc.stdin.drain()

    async def list_tools(self) -> list[dict]:
        tools, cursor = [], None
        for _ in range(10):
            result = await self.request(
                "tools/list", {"cursor": cursor} if cursor else {}, timeout=20
            )
            tools.extend(result.get("tools") or [])
            cursor = result.get("nextCursor")
            if not cursor:
                break
        self.tools = tools
        return tools

    async def call_tool(self, tool: str, arguments: dict, timeout: float = 30.0) -> dict:
        return await self.request(
            "tools/call", {"name": tool, "arguments": arguments or {}}, timeout=timeout
        )

    async def close(self):
        proc, self._proc = self._proc, None
        for task in (self._reader, self._stderr):
            if task:
                task.cancel()
        self._reader = self._stderr = None
        if proc and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), 3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(McpError("MCP 连接已关闭"))
        self._pending.clear()


# ─── 连接管理 ──────────────────────────────────────────

_conns: dict[str, McpConnection] = {}


def _row_public(row: dict) -> dict:
    return {
        "name": row.get("name"),
        "command": row.get("command"),
        "args": row.get("args") or [],
        "env_keys": sorted((row.get("env") or {}).keys()),
        "enabled": bool(row.get("enabled")),
        "tools": row.get("tools") or [],
        "last_error": row.get("last_error") or "",
        "updated_at": row.get("updated_at"),
    }


def list_servers() -> list[dict]:
    return [_row_public(r) for r in db.mcp_servers_list()]


def tool_aliases() -> dict:
    """工具别名与路径基准目录，按完整工具名索引。"""
    return db.mcp_aliases_map()


def list_tool_specs() -> list[dict]:
    """所有已启用服务器的工具（来自最近一次发现结果，不启动进程）。"""
    specs = []
    for row in db.mcp_servers_list():
        if not row.get("enabled"):
            continue
        for tool in row.get("tools") or []:
            tname = tool.get("name")
            if not tname:
                continue
            specs.append({
                "name": f"mcp.{row['name']}.{tname}",
                "server": row["name"],
                "tool": tname,
                "display_name": tool.get("title") or tname,
                "description": tool.get("description") or "",
                "params_schema": normalize_schema(tool.get("inputSchema")),
            })
    return specs


async def _get_conn(row: dict) -> McpConnection:
    name = row["name"]
    conn = _conns.get(name)
    if conn and conn._alive():
        return conn
    if conn:
        await conn.close()
    conn = McpConnection(name, row["command"], row.get("args") or [], row.get("env") or {})
    await conn.start()
    _conns[name] = conn
    return conn


async def add_server(name: str, command: str, args: list[str] | None = None,
                     env: dict | None = None) -> dict:
    """校验配置、实际连一次并发现工具，成功后才落库。"""
    if not NAME_RE.match(name or ""):
        raise McpError("服务器名只能包含字母、数字、下划线和短横线，最长 40")
    if not (command or "").strip():
        raise McpError("command 不能为空")
    if args and len(args) > 32:
        raise McpError("args 过多")
    existing = db.mcp_server_get(name)
    conn = McpConnection(name, command, list(args or []), dict(env or {}))
    try:
        await conn.start()
        tools = await conn.list_tools()
    except Exception as e:
        await conn.close()
        if existing:
            db.mcp_server_set_error(name, f"{type(e).__name__}: {e}")
        raise McpError(f"{type(e).__name__}: {e}")
    await _close_cached(name)
    _conns[name] = conn
    row = db.mcp_server_upsert(
        name, command, args or [], env or {}, tools=tools,
        enabled=(existing or {}).get("enabled", True),
    )
    return _row_public(row)


async def refresh(name: str) -> dict:
    row = db.mcp_server_get(name)
    if not row:
        raise McpError(f"未安装: {name}")
    await _close_cached(name)
    try:
        conn = await _get_conn(row)
        tools = await conn.list_tools()
    except Exception as e:
        db.mcp_server_set_error(name, f"{type(e).__name__}: {e}")
        raise McpError(f"{type(e).__name__}: {e}")
    db.mcp_server_set_tools(name, tools)
    return _row_public(db.mcp_server_get(name))


async def set_enabled(name: str, enabled: bool) -> bool:
    ok = db.mcp_server_set_enabled(name, enabled)
    if ok and not enabled:
        await _close_cached(name)
    return ok


async def remove_server(name: str) -> bool:
    await _close_cached(name)
    return db.mcp_server_delete(name)


async def _close_cached(name: str):
    conn = _conns.pop(name, None)
    if conn:
        await conn.close()


async def invoke_tool(full_name: str, params: dict, timeout: float = 30.0) -> dict:
    """调用 `mcp.<server>.<tool>`；返回统一结构，不抛异常。"""
    parts = (full_name or "").split(".", 2)
    if len(parts) != 3 or parts[0] != "mcp":
        return {"ok": False, "error_kind": "unknown_tool", "error": f"非法 MCP 工具名: {full_name}"}
    server, tool = parts[1], parts[2]
    row = db.mcp_server_get(server)
    if not row:
        return {"ok": False, "error_kind": "mcp_unavailable", "error": f"未安装: {server}"}
    if not row.get("enabled"):
        return {"ok": False, "error_kind": "disabled", "error": f"MCP 服务器已停用: {server}"}
    try:
        conn = await _get_conn(row)
        result = await conn.call_tool(tool, params or {}, timeout=timeout)
    except asyncio.TimeoutError:
        await _close_cached(server)
        db.mcp_server_set_error(server, "调用超时")
        return {"ok": False, "error_kind": "timeout", "error": f"{full_name} 超时"}
    except Exception as e:
        await _close_cached(server)
        db.mcp_server_set_error(server, f"{type(e).__name__}: {e}")
        return {"ok": False, "error_kind": "mcp_error",
                "error": f"{type(e).__name__}: {e}"[:300]}
    text = _result_text(result)
    if result.get("isError"):
        return {"ok": False, "error_kind": "mcp_error", "error": text[:300] or "工具返回错误"}
    if not text:
        return {"ok": False, "error_kind": "empty", "error": "工具没有返回内容"}
    data = result.get("structuredContent")
    return {"ok": True, "output": text, "data": data if isinstance(data, dict) else {}}


async def close_all():
    for name in list(_conns):
        await _close_cached(name)
