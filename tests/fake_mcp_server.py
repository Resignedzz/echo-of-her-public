"""测试用的最小 MCP stdio 服务器：只实现 initialize / tools/list / tools/call。"""
import json
import sys

TOOLS = [
    {
        "name": "echo",
        "title": "回声",
        "description": "原样返回输入文本",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "要返回的文本"}},
            "required": ["text"],
        },
    }
]


def reply(mid, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": result},
                                ensure_ascii=False) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        msg = json.loads(line)
    except Exception:
        continue
    method = msg.get("method")
    mid = msg.get("id")
    if mid is None:
        continue
    if method == "initialize":
        reply(mid, {
            "protocolVersion": msg.get("params", {}).get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "fake", "version": "0.0.1"},
        })
    elif method == "tools/list":
        reply(mid, {"tools": TOOLS})
    elif method == "tools/call":
        args = (msg.get("params") or {}).get("arguments") or {}
        text = str(args.get("text", ""))
        reply(mid, {
            "content": [{"type": "text", "text": f"echo: {text}"}],
            "structuredContent": {"text": text},
            "isError": False,
        })
    elif method == "ping":
        reply(mid, {})
    else:
        sys.stdout.write(json.dumps({
            "jsonrpc": "2.0", "id": mid,
            "error": {"code": -32601, "message": f"unknown method {method}"},
        }) + "\n")
        sys.stdout.flush()
