"""变更前快照：动作库 + 学习数据落盘，并支持回滚。

安全边界：AI 只能在学习系统允许的子空间里改参数；每次高影响变更前由服务端自动留档，
回滚是纯机械的文件/数据恢复，不经过模型，也不需要模型参与判断。
"""
from __future__ import annotations

import json
import shutil
import time

from .config import BASE_DIR
from . import db

SNAP_DIR = BASE_DIR / "data" / "snapshots"
ACTIONS_DIR = BASE_DIR / "assets" / "actions"
KEEP = 20  # 只保留最近 N 个快照

# 参与快照的表：学习/人格/授权相关的可变数据
_TABLES = ("user_profile", "memory_facts", "persona_profile", "autonomy_grants", "skill_tips")


def _dump_tables() -> dict:
    out = {}
    conn = db.get_db()
    try:
        for table in _TABLES:
            try:
                rows = conn.execute(f"SELECT * FROM {table}").fetchall()
            except Exception:
                continue
            out[table] = [dict(r) for r in rows]
    finally:
        conn.close()
    return out


def _new_id() -> str:
    base = time.strftime("%Y%m%d-%H%M%S")
    sid, n = base, 1
    while (SNAP_DIR / sid).exists():
        sid = f"{base}-{n}"
        n += 1
    return sid


def create(reason: str = "manual") -> dict:
    """创建快照，返回元信息"""
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    sid = _new_id()
    d = SNAP_DIR / sid
    d.mkdir(parents=True, exist_ok=True)

    if ACTIONS_DIR.exists():
        shutil.copytree(ACTIONS_DIR, d / "actions")
    state = _dump_tables()
    (d / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    action_dir = d / "actions"
    meta = {
        "id": sid,
        "reason": reason,
        "created_at": time.time(),
        "actions": len([p for p in action_dir.glob("*.json") if p.name != "manifest.json"]) if action_dir.exists() else 0,
        "rows": {k: len(v) for k, v in state.items()},
    }
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    _prune()
    return meta


def _prune() -> None:
    if not SNAP_DIR.exists():
        return
    dirs = sorted([p for p in SNAP_DIR.iterdir() if p.is_dir()], key=lambda p: p.name)
    for old in dirs[:-KEEP]:
        shutil.rmtree(old, ignore_errors=True)


def list_snapshots(limit: int = KEEP) -> list[dict]:
    if not SNAP_DIR.exists():
        return []
    items = []
    dirs = sorted([p for p in SNAP_DIR.iterdir() if p.is_dir()], key=lambda p: p.name, reverse=True)
    for p in dirs[:limit]:
        try:
            meta = json.loads((p / "meta.json").read_text(encoding="utf-8"))
        except Exception:
            meta = {"id": p.name, "reason": "unknown", "created_at": 0}
        items.append(meta)
    return items


def _restore_tables(state: dict) -> dict:
    counts = {}
    conn = db.get_db()
    try:
        cur = conn.cursor()
        for table, rows in state.items():
            if table not in _TABLES:
                continue
            try:
                cur.execute(f"DELETE FROM {table}")
            except Exception:
                continue
            if not rows:
                counts[table] = 0
                continue
            cols = list(rows[0].keys())
            sql = (
                f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) "
                f"VALUES ({','.join('?' * len(cols))})"
            )
            cur.executemany(sql, [[r.get(c) for c in cols] for r in rows])
            counts[table] = len(rows)
        conn.commit()
    finally:
        conn.close()
    return counts


def restore(sid: str) -> dict:
    """回滚到指定快照；回滚前会再留一档，保证回滚本身也可逆"""
    d = SNAP_DIR / sid
    state_file = d / "state.json"
    if not state_file.exists():
        return {"ok": False, "error": f"快照不存在: {sid}"}

    pre = create(f"before-restore:{sid}")
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except Exception as e:
        return {"ok": False, "error": f"快照损坏: {e}"}

    # 动作库：以快照为准整体替换（manifest 也在其中）
    restored_actions = 0
    snap_actions = d / "actions"
    if snap_actions.exists():
        for p in ACTIONS_DIR.glob("*.json"):
            p.unlink(missing_ok=True)
        for p in snap_actions.glob("*.json"):
            shutil.copy2(p, ACTIONS_DIR / p.name)
            restored_actions += 1

    counts = _restore_tables(state)
    return {
        "ok": True,
        "snapshot": sid,
        "pre_restore_snapshot": pre["id"],
        "restored_actions": restored_actions,
        "restored_rows": counts,
    }
