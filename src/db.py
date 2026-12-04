"""
Echo of Her — 数据层（SQLite）
"""
import json
import time
from pathlib import Path

import sqlite3

from .config import DB_PATH

# 语义召回的打分权重与相似度门槛（对外暴露，便于前端解释"为什么记得"）
FACTS_WEIGHTS = {"semantic": 0.75, "importance": 0.15, "recency": 0.10}
FACTS_MIN_COS = 0.30
# 记忆强度（艾宾浩斯式衰减）参数
FACTS_HALF_LIFE_BASE_DAYS = 30.0
FACTS_DORMANT_RETENTION = 0.10

_emotion_map_chars = None


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '她',
            avatar TEXT DEFAULT '',
            created_at REAL NOT NULL,
            last_active REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL REFERENCES sessions(id),
            role TEXT NOT NULL CHECK(role IN ('user','assistant','system')),
            content TEXT NOT NULL,
            ts REAL NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(id)
        );
        CREATE INDEX IF NOT EXISTS idx_msg_session ON messages(session_id, ts);
        CREATE TABLE IF NOT EXISTS user_profile (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS memory_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            fact TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'general',
            importance REAL NOT NULL DEFAULT 0.5,
            ref_count INTEGER NOT NULL DEFAULT 0,
            last_referenced REAL,
            source_msg_id INTEGER,
            ts REAL NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(id)
        );
        CREATE INDEX IF NOT EXISTS idx_facts_session ON memory_facts(session_id);
        CREATE INDEX IF NOT EXISTS idx_facts_category ON memory_facts(session_id, category);

        -- 记忆事实的语义向量（模型/维度变化时按 model 区分，可随时重建）
        CREATE TABLE IF NOT EXISTS fact_vectors (
            fact_id INTEGER PRIMARY KEY,
            session_id TEXT NOT NULL,
            model TEXT NOT NULL,
            dim INTEGER NOT NULL,
            vec BLOB NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_fact_vectors_session ON fact_vectors(session_id, model);

        -- 人格档案表
        CREATE TABLE IF NOT EXISTS persona_profile (
            session_id TEXT PRIMARY KEY,
            speaking_style TEXT DEFAULT '{}',
            emotional_pattern TEXT DEFAULT '{}',
            attachment_type TEXT DEFAULT '',
            decision_pattern TEXT DEFAULT '{}',
            interpersonal TEXT DEFAULT '{}',
            tags TEXT DEFAULT '[]',
            nickname_for_user TEXT DEFAULT '',
            nickname_self TEXT DEFAULT '',
            source_raw TEXT DEFAULT '',
            version INTEGER NOT NULL DEFAULT 1,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );

        -- 关系记忆表
        CREATE TABLE IF NOT EXISTS relationship_memory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL REFERENCES sessions(id),
            category TEXT NOT NULL DEFAULT 'general',
            content TEXT NOT NULL,
            importance REAL NOT NULL DEFAULT 0.5,
            ref_count INTEGER NOT NULL DEFAULT 0,
            last_referenced REAL,
            source_raw TEXT,
            ts REAL NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(id)
        );
        CREATE INDEX IF NOT EXISTS idx_relmem_session ON relationship_memory(session_id);
        CREATE INDEX IF NOT EXISTS idx_relmem_category ON relationship_memory(session_id, category);

        -- 亲密度表
        CREATE TABLE IF NOT EXISTS intimacy_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            delta INTEGER NOT NULL DEFAULT 1,
            reason TEXT DEFAULT '',
            ts REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_intimacy_session ON intimacy_log(session_id);

        -- Prompt 分层长度基线（人格蒸馏 Step 0：只记录，不改行为）
        CREATE TABLE IF NOT EXISTS prompt_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sid TEXT NOT NULL DEFAULT '',
            endpoint TEXT NOT NULL,      -- persona_prompt / chat
            layers TEXT NOT NULL,        -- JSON: {层名: 字符数}
            total INTEGER NOT NULL,
            ts REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_prompt_metrics_ts ON prompt_metrics(ts);

        -- 学习日志（学习系统 P1：全程留痕）
        CREATE TABLE IF NOT EXISTS learning_journal (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sid TEXT,
            kind TEXT,               -- distill / consolidate / reflect / proactive
            scope TEXT,              -- 使用的权限 scope
            input_range TEXT,        -- JSON：涉及的消息 id 范围
            output_summary TEXT,
            items_produced INTEGER,
            ran_at REAL
        );
        CREATE INDEX IF NOT EXISTS idx_journal_sid ON learning_journal(sid, kind);

        -- 待确认队列（L2 权限产出暂存；P1 用于偏好产出留痕）
        CREATE TABLE IF NOT EXISTS review_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sid TEXT,
            kind TEXT,
            payload TEXT,            -- JSON
            status TEXT DEFAULT 'pending',   -- pending / approved / rejected
            created_at REAL,
            resolved_at REAL
        );

        -- 技能技巧（学习系统 P2：SkillReflector 复盘产出）
        CREATE TABLE IF NOT EXISTS skill_tips (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            skill TEXT NOT NULL,
            situation TEXT DEFAULT '',
            tip TEXT NOT NULL,
            confidence REAL DEFAULT 0.5,
            evidence_count INTEGER DEFAULT 1,
            source_execution_id INTEGER,
            status TEXT DEFAULT 'draft',     -- draft / active / retired
            created_at REAL
        );
        CREATE INDEX IF NOT EXISTS idx_tips_skill ON skill_tips(skill, status);

        -- 技巧注入事件（学习系统 P2：采纳追踪 / 注入归因）
        CREATE TABLE IF NOT EXISTS tip_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            turn_id TEXT NOT NULL,
            sid TEXT NOT NULL DEFAULT '',
            skill TEXT NOT NULL,
            tip_id INTEGER NOT NULL,
            event TEXT NOT NULL,          -- injected / outcome
            score REAL,
            detail TEXT DEFAULT '',
            created_at REAL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_tip_events_unique
            ON tip_events(turn_id, tip_id, event);
        CREATE INDEX IF NOT EXISTS idx_tip_events_tip ON tip_events(tip_id, event);

        -- 自主权授权（学习系统 P2：L0 自主 / L1 生效+告知 / L2 请求确认）
        CREATE TABLE IF NOT EXISTS autonomy_grants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scope TEXT UNIQUE NOT NULL,
            level TEXT NOT NULL DEFAULT 'L2',
            granted_at REAL,
            expires_at REAL,
            revocable INTEGER DEFAULT 1
        );

        -- 知识空白（学习系统 P4：distill 标记的"她答不上来"的话题）
        CREATE TABLE IF NOT EXISTS knowledge_gaps (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sid TEXT,
            topic TEXT NOT NULL,
            question TEXT DEFAULT '',
            count INTEGER DEFAULT 1,
            status TEXT DEFAULT 'open',   -- open / pending_review / armed / asked
            asked_at REAL,
            last_seen REAL,
            created_at REAL
        );
        CREATE INDEX IF NOT EXISTS idx_gaps_sid ON knowledge_gaps(sid, status);

        -- 能力清单（D：能力声明 + 获取授权；sid='' 为内置能力，个人行覆盖同名内置）
        CREATE TABLE IF NOT EXISTS capabilities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sid TEXT NOT NULL DEFAULT '',
            name TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT 'info',   -- info / action / expression / presence
            description TEXT DEFAULT '',
            provides TEXT DEFAULT '',                -- 能做什么
            limits TEXT DEFAULT '',                  -- 做不到什么
            data_source TEXT DEFAULT '',             -- serpapi / local / user / none
            risk TEXT NOT NULL DEFAULT 'low',        -- low / medium / high
            status TEXT NOT NULL DEFAULT 'available',-- available / missing / pending / granted / blocked / disabled
            grant_scope TEXT DEFAULT '',
            manifest TEXT DEFAULT '{}',
            builtin INTEGER DEFAULT 0,
            created_at REAL,
            updated_at REAL,
            UNIQUE(sid, name)
        );
        CREATE INDEX IF NOT EXISTS idx_capabilities_sid ON capabilities(sid, status);

        -- 工具调用审计（统一工具层：谁在什么入口调了什么、成没成、耗时多少）
        -- MCP 外部工具服务器（stdio）：只存配置与最近一次发现的工具清单
        -- MCP 工具别名与路径基准目录（让中文请求也能匹配、参数可解析）
        CREATE TABLE IF NOT EXISTS mcp_tool_aliases (
            tool TEXT PRIMARY KEY,
            aliases TEXT NOT NULL DEFAULT '[]',
            base_dir TEXT NOT NULL DEFAULT '',
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS mcp_servers (
            name TEXT PRIMARY KEY,
            command TEXT NOT NULL,
            args TEXT NOT NULL DEFAULT '[]',
            env TEXT NOT NULL DEFAULT '{}',
            tools TEXT NOT NULL DEFAULT '[]',
            enabled INTEGER NOT NULL DEFAULT 1,
            last_error TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS tool_invocations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sid TEXT DEFAULT '',
            tool TEXT NOT NULL,
            source TEXT DEFAULT '',       -- chat / api / orchestration / learning / test
            ok INTEGER NOT NULL DEFAULT 0,
            error_kind TEXT DEFAULT '',   -- unknown_tool / disabled / permission / missing_param / timeout / empty / exception
            error TEXT DEFAULT '',
            elapsed_ms INTEGER DEFAULT 0,
            params TEXT DEFAULT '',       -- 参数快照（截断，便于复现）
            created_at REAL
        );
        CREATE INDEX IF NOT EXISTS idx_tool_inv_tool ON tool_invocations(tool, created_at);
        CREATE INDEX IF NOT EXISTS idx_tool_inv_created ON tool_invocations(created_at);

        -- 思考留痕（P1：可观测 / 可干预重放）
        CREATE TABLE IF NOT EXISTS thought_trace (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            turn_id TEXT NOT NULL,
            sid TEXT NOT NULL,
            step INTEGER NOT NULL,
            kind TEXT NOT NULL,          -- think / act / observe / check / reply
            ref TEXT DEFAULT '',
            content TEXT DEFAULT '',
            score REAL,
            latency_ms INTEGER,
            snapshot TEXT,               -- think 步骤的消息快照，用于重放
            created_at REAL
        );
        CREATE INDEX IF NOT EXISTS idx_trace_turn ON thought_trace(sid, turn_id, step);
        CREATE INDEX IF NOT EXISTS idx_trace_created ON thought_trace(created_at);

        -- M4：开口前的需求预测与事后的实际对照（纯观测，不参与回复）
        CREATE TABLE IF NOT EXISTS need_predictions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sid TEXT NOT NULL,
            turn_id TEXT NOT NULL,        -- 做出预测的轮次
            predicted TEXT NOT NULL,      -- advice / company
            confidence REAL NOT NULL DEFAULT 0.5,
            basis TEXT DEFAULT '',
            actual TEXT,                  -- advice / company / unknown / NULL(还没等到下一句)
            actual_turn_id TEXT,
            matched INTEGER,              -- 1 命中 / 0 未命中 / NULL 无法分类
            production INTEGER NOT NULL DEFAULT 1,  -- 0=受控测试会话，不计入指标
            label_version INTEGER NOT NULL DEFAULT 2,  -- 口径版本：1=旧三分类 / 2=neutral 细分
            created_at REAL NOT NULL,
            resolved_at REAL
        );
        CREATE INDEX IF NOT EXISTS idx_need_pred_sid ON need_predictions(sid, resolved_at);
        CREATE INDEX IF NOT EXISTS idx_need_pred_created ON need_predictions(created_at);
    """)
    # memory_facts 增量字段（学习系统 P1；SQLite ALTER 无 IF NOT EXISTS，重复列报错即跳过）
    for ddl in (
        "ALTER TABLE memory_facts ADD COLUMN confidence REAL DEFAULT 0.5",
        "ALTER TABLE memory_facts ADD COLUMN status TEXT DEFAULT 'active'",  # active / merged / faded
        "ALTER TABLE memory_facts ADD COLUMN supersedes_id INTEGER",
        "ALTER TABLE memory_facts ADD COLUMN last_decay_at REAL",  # P4：上次遗忘曲线衰减时间（幂等）
        # 情景记忆 V1：来源原话、置顶、事实/事件类型
        "ALTER TABLE memory_facts ADD COLUMN source_excerpt TEXT",
        "ALTER TABLE memory_facts ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE memory_facts ADD COLUMN event_type TEXT DEFAULT 'fact'",
        "ALTER TABLE memory_facts ADD COLUMN event_at TEXT",
        # M4 口径升级：旧行默认 v1，新写入显式传 v2
        "ALTER TABLE need_predictions ADD COLUMN label_version INTEGER NOT NULL DEFAULT 1",
    ):
        try:
            conn.execute(ddl)
        except sqlite3.OperationalError:
            pass  # 列已存在
    conn.commit()
    _seed_default_grants(conn)
    conn.close()


# 默认授权包（学习系统 P2）：低风险 L1，高风险 L2，未授权一律 L2
DEFAULT_GRANTS = {
    "memory.write": "L1",       # 写入/更新记忆
    "preference.adjust": "L1",  # 调整偏好滑块
    "skill.tips": "L1",         # 沉淀技能技巧
    "persona.shift": "L2",      # 修改人格档案
    "memory.delete": "L2",      # 删除记忆
    "proactive.ask": "L2",      # 发现知识空白后主动向用户提问（P4）
    "learning.autonomous": "L1", # 自主学习（后台主动查询知识并记进知识库，P5）
    "action.create": "L2",      # 自主生成新动作并写入动作库（需用户确认）
    "skill.orchestrate": "L2",  # 技能编排：草案需确认，批准≠执行（P4）
}


def _seed_default_grants(conn):
    """首次启动写入默认授权包（已存在的 scope 不覆盖）"""
    now = time.time()
    for scope, level in DEFAULT_GRANTS.items():
        conn.execute(
            "INSERT OR IGNORE INTO autonomy_grants (scope, level, granted_at) VALUES (?,?,?)",
            (scope, level, now),
        )
    conn.commit()


# ─── Session ──────────────────────────────────────────

def session_get_or_create(session_id, name="她", avatar=""):
    conn = get_db()
    now = time.time()
    row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if row:
        conn.execute(
            "UPDATE sessions SET last_active=?, name=?, avatar=? WHERE id=?",
            (now, name or row["name"], avatar or row["avatar"], session_id),
        )
    else:
        conn.execute(
            "INSERT INTO sessions (id, name, avatar, created_at, last_active) VALUES (?,?,?,?,?)",
            (session_id, name, avatar, now, now),
        )
    conn.commit()
    row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    result = dict(row)
    conn.close()
    return result


# ─── Messages ─────────────────────────────────────────

def messages_save(session_id, role, content):
    content = (content or "").strip()
    if not content or content in ("[]", "{}", "[ ]", "{ }"):
        return
    conn = get_db()
    now = time.time()
    # 确保 session 存在（外键约束）
    conn.execute(
        "INSERT OR IGNORE INTO sessions (id, name, created_at, last_active) VALUES (?, '她', ?, ?)",
        (session_id, now, now),
    )
    # 去重：5 秒内同 session 同 role 同内容视为重复，不存
    dup = conn.execute(
        "SELECT id FROM messages WHERE session_id=? AND role=? AND content=? AND ts>? ORDER BY ts DESC LIMIT 1",
        (session_id, role, content, now - 5),
    ).fetchone()
    if dup:
        conn.close()
        return
    conn.execute(
        "INSERT INTO messages (session_id, role, content, ts) VALUES (?,?,?,?)",
        (session_id, role, content, now),
    )
    conn.commit()
    conn.close()


def messages_save_batch(session_id, messages):
    conn = get_db()
    for m in messages:
        conn.execute(
            "INSERT INTO messages (session_id, role, content, ts) VALUES (?,?,?,?)",
            (session_id, m["role"], m["content"], time.time()),
        )
    conn.commit()
    conn.close()


def messages_load_recent(session_id, limit=20):
    conn = get_db()
    rows = conn.execute(
        "SELECT role, content FROM messages WHERE session_id=? ORDER BY ts DESC LIMIT ?",
        (session_id, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in reversed(rows)]


def messages_load_history(session_id, since=0, limit=100):
    conn = get_db()
    rows = conn.execute(
        "SELECT id, role, content, ts FROM messages WHERE session_id=? AND ts>? ORDER BY ts ASC LIMIT ?",
        (session_id, since, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def messages_since_id(session_id, after_id=0, limit=100):
    """按消息 id 增量加载（学习系统 Distiller 用）"""
    conn = get_db()
    rows = conn.execute(
        "SELECT id, role, content, ts FROM messages WHERE session_id=? AND id>? ORDER BY id ASC LIMIT ?",
        (session_id, after_id, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ─── 滚动摘要 ──────────────────────────────────────────

_summary_ready = False


def _ensure_summary(conn):
    global _summary_ready
    if _summary_ready:
        return
    conn.execute("""
        CREATE TABLE IF NOT EXISTS session_summary (
            session_id TEXT PRIMARY KEY,
            summary TEXT NOT NULL DEFAULT '',
            covered_msg_id INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL
        )
    """)
    conn.commit()
    _summary_ready = True


def summary_get(session_id):
    """返回 (摘要, 已覆盖到的消息 id)。"""
    conn = get_db()
    try:
        _ensure_summary(conn)
        row = conn.execute(
            "SELECT summary, covered_msg_id FROM session_summary WHERE session_id=?",
            (session_id,),
        ).fetchone()
        return (row["summary"], row["covered_msg_id"]) if row else ("", 0)
    finally:
        conn.close()


def summary_set(session_id, summary, covered_msg_id):
    conn = get_db()
    try:
        _ensure_summary(conn)
        conn.execute(
            "INSERT INTO session_summary (session_id, summary, covered_msg_id, updated_at) VALUES (?,?,?,?) "
            "ON CONFLICT(session_id) DO UPDATE SET summary=excluded.summary, "
            "covered_msg_id=excluded.covered_msg_id, updated_at=excluded.updated_at",
            (session_id, summary, covered_msg_id, time.time()),
        )
        conn.commit()
    finally:
        conn.close()


def messages_pending_summary(session_id, covered_id=0, keep_recent=10, max_batch=60):
    """已摘要位置之后、最近 keep_recent 条之前的对话（用于滚动摘要）。"""
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT id, role, content FROM messages "
            "WHERE session_id=? AND id>? AND role IN ('user','assistant') ORDER BY id ASC LIMIT ?",
            (session_id, covered_id, keep_recent + max_batch),
        ).fetchall()
    finally:
        conn.close()
    rows = [dict(r) for r in rows]
    return rows[:-keep_recent] if len(rows) > keep_recent else []


# ─── User Profile ─────────────────────────────────────

def profile_get(key, default=None):
    conn = get_db()
    row = conn.execute("SELECT value FROM user_profile WHERE key=?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else default


def profile_set(key, value):
    conn = get_db()
    conn.execute(
        "INSERT INTO user_profile (key, value, updated_at) VALUES (?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, value, time.time()),
    )
    conn.commit()
    conn.close()


def profile_get_all():
    conn = get_db()
    rows = conn.execute("SELECT key, value FROM user_profile ORDER BY updated_at DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ─── Memory Facts ─────────────────────────────────────

def _similarity(a, b):
    if not a or not b:
        return 0.0
    a2 = set(a[i:i+2] for i in range(len(a) - 1))
    b2 = set(b[i:i+2] for i in range(len(b) - 1))
    intersection = a2 & b2
    union = a2 | b2
    return len(intersection) / len(union) if union else 0.0


def facts_save(session_id, fact, category="general", importance=0.5, source_msg_id=None,
               source_excerpt=None, event_type=None, event_at=None):
    conn = get_db()
    try:
        # 确保 session 存在（外键约束，approve 落地时 sid 可能无会话）
        conn.execute(
            "INSERT OR IGNORE INTO sessions (id, name, created_at, last_active) VALUES (?, '她', ?, ?)",
            (session_id, time.time(), time.time()),
        )
        existing = conn.execute(
            "SELECT id, fact, source_excerpt FROM memory_facts WHERE session_id=?", (session_id,)
        ).fetchall()
        for row in existing:
            if _similarity(fact, row["fact"]) > 0.7:
                new_text = fact if len(fact) > len(row["fact"]) else row["fact"]
                existing_importance = conn.execute(
                    "SELECT importance FROM memory_facts WHERE id=?", (row["id"],)
                ).fetchone()["importance"]
                new_importance = min(1.0, existing_importance + 0.1)
                conn.execute(
                    "UPDATE memory_facts SET fact=?, importance=?, "
                    "ref_count=ref_count+1, last_referenced=?, "
                    "source_excerpt=COALESCE(source_excerpt, ?), "
                    "event_type=COALESCE(?, event_type), "
                    "event_at=COALESCE(?, event_at) WHERE id=?",
                    (new_text, new_importance, time.time(), source_excerpt,
                     event_type, event_at, row["id"]),
                )
                # 文本变了，旧向量必须失效，下次召回时重建
                conn.execute("DELETE FROM fact_vectors WHERE fact_id=?", (row["id"],))
                conn.commit()
                return
        conn.execute(
            "INSERT INTO memory_facts (session_id, fact, category, importance, ref_count, "
            "last_referenced, source_msg_id, source_excerpt, event_type, event_at, ts) "
            "VALUES (?,?,?,?,1,?,?,?,?,?,?)",
            (session_id, fact, category, importance, time.time(), source_msg_id,
             source_excerpt, event_type or "fact", event_at, time.time()),
        )
        conn.commit()
    finally:
        conn.close()


def facts_save_batch(session_id, facts_data, source_excerpt=None):
    for item in facts_data:
        category = item.get("category", "general")
        event_type = item.get("event_type")
        if not event_type:
            event_type = "event" if category in ("experience", "relationship", "plan") else "fact"
        facts_save(
            session_id,
            item.get("fact", ""),
            category,
            item.get("importance", 0.5),
            source_excerpt=item.get("source_excerpt") or source_excerpt,
            event_type=event_type,
            event_at=item.get("event_at"),
        )


def facts_load(session_id, limit=50):
    conn = get_db()
    rows = conn.execute("""
        SELECT id, fact, category, importance, ref_count, last_referenced, ts
        FROM memory_facts
        WHERE session_id=? AND COALESCE(status,'active')='active'
        ORDER BY
            importance * (1.0 + ref_count * 0.1) *
            1.0 / (1.0 + (strftime('%s','now') - ts) / 86400.0)
        DESC LIMIT ?
    """, (session_id, limit)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def facts_timeline(session_id, limit=100):
    """按时间倒序返回可展示的记忆时间线，置顶优先。"""
    conn = get_db()
    rows = conn.execute("""
        SELECT id, fact, category, importance, ref_count, last_referenced, ts,
               COALESCE(source_excerpt, '') AS source_excerpt,
               COALESCE(pinned, 0) AS pinned,
               COALESCE(event_type, 'fact') AS event_type,
               COALESCE(event_at, '') AS event_at
        FROM memory_facts
        WHERE session_id=? AND COALESCE(status,'active')='active'
        ORDER BY COALESCE(pinned, 0) DESC, ts DESC
        LIMIT ?
    """, (session_id, limit)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def facts_update(session_id, fact_id, fact=None, category=None, importance=None, pinned=None):
    """编辑一条记忆的内容/分类/重要度/置顶状态。"""
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT id FROM memory_facts WHERE id=? AND session_id=?",
            (fact_id, session_id),
        ).fetchone()
        if not row:
            return False

        fields, params = [], []
        if fact is not None:
            text = fact.strip()
            if not text:
                return False
            fields.append("fact=?")
            params.append(text)
            conn.execute("DELETE FROM fact_vectors WHERE fact_id=?", (fact_id,))
        if category is not None:
            fields.append("category=?")
            params.append(category)
        if importance is not None:
            fields.append("importance=?")
            params.append(max(0.0, min(1.0, float(importance))))
        if pinned is not None:
            fields.append("pinned=?")
            params.append(1 if pinned else 0)
        if not fields:
            return False

        params.extend([fact_id, session_id])
        conn.execute(
            f"UPDATE memory_facts SET {', '.join(fields)} WHERE id=? AND session_id=?",
            params,
        )
        conn.commit()
        return True
    finally:
        conn.close()


def facts_forget(session_id, fact_id):
    """让一条记忆淡出：保留数据，但不再进入召回和时间线。"""
    conn = get_db()
    try:
        cur = conn.execute(
            "UPDATE memory_facts SET status='faded', last_decay_at=? "
            "WHERE id=? AND session_id=? AND COALESCE(status,'active')!='faded'",
            (time.time(), fact_id, session_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def facts_search(session_id, query, limit=5):
    conn = get_db()
    keywords = [w for w in query if len(w) >= 2]
    if not keywords:
        return []
    conditions = " OR ".join(["fact LIKE ?" for _ in keywords])
    params = [f"%{kw}%" for kw in keywords] + [session_id, limit]
    rows = conn.execute(f"""
        SELECT id, fact, category, importance, ref_count
        FROM memory_facts
        WHERE session_id=? AND COALESCE(status,'active')='active' AND ({conditions})
        ORDER BY importance * (1.0 + ref_count * 0.1) DESC
        LIMIT ?
    """, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def memory_strength(fact, now=None):
    """记忆印记强度：重要度与被想起次数会显著延长半衰期。

    retention = 0.5 ** (距上次想起的天数 / half_life)
    half_life = 30 天 × (0.5 + 1.5×重要度) × (1 + 0.35×log2(1+次数))
    核心记忆（重要度≥0.8 且被想起≥3 次）半衰期再翻倍。
    """
    import math

    now = now or time.time()
    created = float(fact.get("ts") or now)
    last = float(fact.get("last_referenced") or 0)
    anchor = max(created, last) if last else created
    days = max(0.0, (now - anchor) / 86400.0)
    importance = float(fact.get("importance") or 0.5)
    refs = int(fact.get("ref_count") or 0)

    half_life = FACTS_HALF_LIFE_BASE_DAYS * (0.5 + 1.5 * importance)
    half_life *= 1.0 + 0.35 * math.log2(1 + refs)
    is_core = importance >= 0.8 and refs >= 3
    if is_core:
        half_life *= 2.0

    retention = max(0.0, min(1.0, 0.5 ** (days / half_life))) if half_life > 0 else 0.0
    if is_core:
        tier = "core"
    elif retention >= 0.6:
        tier = "active"
    elif retention >= 0.3:
        tier = "stable"
    elif retention >= FACTS_DORMANT_RETENTION:
        tier = "fading"
    else:
        tier = "dormant"

    return {
        "days": round(days, 1),
        "age_days": round(max(0.0, (now - created) / 86400.0), 1),
        "importance": round(importance, 3),
        "ref_count": refs,
        "half_life_days": round(half_life, 1),
        "retention": round(retention, 3),
        "tier": tier,
    }


def facts_semantic_search(session_id, query, limit=8, min_cos=FACTS_MIN_COS, max_facts=300):
    """语义召回记忆事实。

    返回带 match 解释的 facts 列表；向量后端未就绪时返回 None，
    调用方应降级到字面匹配。副作用：顺手补齐缺失的向量。
    """
    if not query:
        return None
    from . import memory_vectors

    if not memory_vectors.enabled():
        return None

    conn = get_db()
    rows = conn.execute("""
        SELECT id, fact, category, importance, ref_count, last_referenced, ts
        FROM memory_facts
        WHERE session_id=? AND COALESCE(status,'active')='active'
        LIMIT ?
    """, (session_id, max_facts)).fetchall()
    if not rows:
        conn.close()
        return []
    facts = [dict(r) for r in rows]

    model = memory_vectors.MODEL_TAG
    stored = conn.execute(
        "SELECT fact_id, dim, vec FROM fact_vectors WHERE session_id=? AND model=?",
        (session_id, model),
    ).fetchall()
    conn.close()
    vectors = {r["fact_id"]: (r["dim"], r["vec"]) for r in stored}

    missing = [f for f in facts if f["id"] not in vectors]
    if missing:
        import numpy as np

        encoded = memory_vectors.embed_texts([f["fact"] for f in missing])
        if encoded is None:
            return None
        conn = get_db()
        now = time.time()
        for fact, vec in zip(missing, encoded):
            blob = np.asarray(vec, dtype=np.float32).tobytes()
            conn.execute(
                "INSERT OR REPLACE INTO fact_vectors "
                "(fact_id, session_id, model, dim, vec, updated_at) VALUES (?,?,?,?,?,?)",
                (fact["id"], session_id, model, len(vec), blob, now),
            )
            vectors[fact["id"]] = (len(vec), blob)
        conn.commit()
        conn.close()

    query_vec = memory_vectors.embed_query(query)
    if query_vec is None:
        return None

    import numpy as np

    now = time.time()
    scored = []
    for fact in facts:
        entry = vectors.get(fact["id"])
        if not entry:
            continue
        dim, blob = entry
        cos = float(np.dot(np.frombuffer(blob, dtype=np.float32, count=dim), query_vec))
        if cos < min_cos:
            continue

        strength = memory_strength(fact, now)
        # 沉睡记忆不再参与召回，除非它本身很重要
        if strength["tier"] == "dormant" and strength["importance"] < 0.8:
            continue
        retention = strength["retention"]
        importance = strength["importance"]
        breakdown = {
            "semantic": round(FACTS_WEIGHTS["semantic"] * cos, 3),
            "importance": round(FACTS_WEIGHTS["importance"] * importance, 3),
            "recency": round(FACTS_WEIGHTS["recency"] * retention, 3),
        }
        score = sum(breakdown.values())
        item = dict(fact)
        item["score"] = round(score, 4)
        item["match"] = {
            "cosine": round(cos, 4),
            "importance": round(importance, 3),
            "recency": round(retention, 3),
            "days": strength["days"],
            "tier": strength["tier"],
            "half_life_days": strength["half_life_days"],
            "breakdown": breakdown,
            "reason": f"语义相似 {cos:.2f} · 重要度 {importance:.1f} · 印记 {retention * 100:.0f}%",
        }
        scored.append(item)

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:limit]


def facts_strength(session_id, limit=8, horizon_days=90, history_days=90):
    """记忆强度与衰减曲线，供"记忆曲线"区域展示。"""
    now = time.time()
    facts = facts_load(session_id, limit=1000)
    items = []
    for fact in facts:
        strength = memory_strength(fact, now)
        created = float(fact.get("ts") or now)
        last = float(fact.get("last_referenced") or 0)
        anchor = max(created, last) if last else created
        start = max(anchor, now - history_days * 86400.0)
        end = now + horizon_days * 86400.0
        span = max(1.0, end - start)
        half_life = strength["half_life_days"] or 1.0

        curve = []
        for i in range(41):
            at = start + span * i / 40.0
            days = max(0.0, (at - anchor) / 86400.0)
            curve.append(round(0.5 ** (days / half_life), 3))

        now_index = max(0, min(40, int(round((now - start) / span * 40))))
        items.append({
            "id": fact["id"],
            "fact": fact["fact"],
            "category": fact["category"],
            "importance": strength["importance"],
            "ref_count": strength["ref_count"],
            "retention": strength["retention"],
            "tier": strength["tier"],
            "half_life_days": strength["half_life_days"],
            "days": strength["days"],
            "score": round(0.6 * strength["retention"] + 0.4 * strength["importance"], 4),
            "curve": curve,
            "now_index": now_index,
        })

    items.sort(key=lambda x: x["score"], reverse=True)
    return items[:limit]


def facts_touch(session_id, fact_ids):
    if not fact_ids:
        return
    conn = get_db()
    conn.execute(
        f"UPDATE memory_facts SET ref_count=ref_count+1, last_referenced=? "
        f"WHERE session_id=? AND id IN ({','.join('?'*len(fact_ids))})",
        [time.time(), session_id] + fact_ids,
    )
    conn.commit()
    conn.close()


def facts_delete(session_id, fact_id):
    conn = get_db()
    conn.execute("DELETE FROM memory_facts WHERE session_id=? AND id=?", (session_id, fact_id))
    conn.execute("DELETE FROM fact_vectors WHERE fact_id=?", (fact_id,))
    conn.commit()
    conn.close()


def facts_stats(session_id):
    conn = get_db()
    total = conn.execute(
        "SELECT COUNT(*) as c FROM memory_facts "
        "WHERE session_id=? AND COALESCE(status,'active')='active'", (session_id,)
    ).fetchone()["c"]
    cats = conn.execute("""
        SELECT category, COUNT(*) as cnt, AVG(importance) as avg_imp
        FROM memory_facts
        WHERE session_id=? AND COALESCE(status,'active')='active'
        GROUP BY category
    """, (session_id,)).fetchall()
    conn.close()
    return {"total": total, "categories": [dict(r) for r in cats]}


# ─── Persona Profile ──────────────────────────────────

def persona_get(session_id: str) -> dict | None:
    """获取人格档案"""
    conn = get_db()
    row = conn.execute("SELECT * FROM persona_profile WHERE session_id=?", (session_id,)).fetchone()
    conn.close()
    if not row:
        return None
    result = dict(row)
    # 解析 JSON 字段
    for key in ("speaking_style", "emotional_pattern", "decision_pattern", "interpersonal", "tags"):
        try:
            result[key] = json.loads(result[key])
        except (json.JSONDecodeError, TypeError):
            result[key] = [] if key == "tags" else {}
    return result


def persona_upsert(session_id: str, data: dict) -> dict:
    """创建或更新人格档案（version 自增）"""
    conn = get_db()
    now = time.time()
    existing = conn.execute(
        "SELECT version FROM persona_profile WHERE session_id=?", (session_id,)
    ).fetchone()

    # 序列化 JSON 字段
    speaking_style = json.dumps(data.get("speaking_style", {}), ensure_ascii=False)
    emotional_pattern = json.dumps(data.get("emotional_pattern", {}), ensure_ascii=False)
    decision_pattern = json.dumps(data.get("decision_pattern", {}), ensure_ascii=False)
    interpersonal = json.dumps(data.get("interpersonal", {}), ensure_ascii=False)
    tags = json.dumps(data.get("tags", []), ensure_ascii=False)

    if existing:
        new_version = existing["version"] + 1
        conn.execute(
            """UPDATE persona_profile SET
                speaking_style=?, emotional_pattern=?, attachment_type=?,
                decision_pattern=?, interpersonal=?, tags=?,
                nickname_for_user=?, nickname_self=?,
                source_raw=?, version=?, updated_at=?
            WHERE session_id=?""",
            (speaking_style, emotional_pattern, data.get("attachment_type", ""),
             decision_pattern, interpersonal, tags,
             data.get("nickname_for_user", ""), data.get("nickname_self", ""),
             data.get("source_raw", ""), new_version, now, session_id),
        )
    else:
        new_version = 1
        conn.execute(
            """INSERT INTO persona_profile
                (session_id, speaking_style, emotional_pattern, attachment_type,
                 decision_pattern, interpersonal, tags, nickname_for_user, nickname_self,
                 source_raw, version, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (session_id, speaking_style, emotional_pattern, data.get("attachment_type", ""),
             decision_pattern, interpersonal, tags,
             data.get("nickname_for_user", ""), data.get("nickname_self", ""),
             data.get("source_raw", ""), new_version, now, now),
        )
    conn.commit()
    result = persona_get(session_id)
    conn.close()
    return result


def persona_delete(session_id: str):
    conn = get_db()
    conn.execute("DELETE FROM persona_profile WHERE session_id=?", (session_id,))
    conn.commit()
    conn.close()


# ─── Relationship Memory ──────────────────────────────

_REL_CATEGORIES = (
    "timeline",    # 关系时间线
    "daily",       # 日常模式
    "shared",      # 共同经历
    "inside_jokes", # 只有两个人懂的梗
    "diet",        # 饮食偏好
    "hobby",       # 兴趣爱好
    "conflict",    # 争吵模式
    "sweet",       # 甜蜜时刻
    "breakup",     # 分手相关
)


def relmem_save(session_id: str, category: str, content: str,
               importance: float = 0.5, source_raw: str = None):
    """保存一条关系记忆"""
    if category not in _REL_CATEGORIES:
        category = "shared"  # 兜底
    conn = get_db()
    now = time.time()
    conn.execute(
        """INSERT INTO relationship_memory
            (session_id, category, content, importance, ref_count, last_referenced, source_raw, ts)
        VALUES (?,?,?,?,1,?,?,?)""",
        (session_id, category, content, importance, now, source_raw, now),
    )
    conn.commit()
    conn.close()


def relmem_save_batch(session_id: str, items: list[dict]):
    """批量保存关系记忆"""
    conn = get_db()
    now = time.time()
    for item in items:
        cat = item.get("category", "shared")
        if cat not in _REL_CATEGORIES:
            cat = "shared"
        conn.execute(
            """INSERT INTO relationship_memory
                (session_id, category, content, importance, ref_count, last_referenced, source_raw, ts)
            VALUES (?,?,?,?,1,?,?,?)""",
            (session_id, cat, item.get("content", ""),
             item.get("importance", 0.5), now, item.get("source_raw"), now),
        )
    conn.commit()
    conn.close()


def relmem_load(session_id: str, category: str = None, limit: int = 50) -> list[dict]:
    """加载关系记忆"""
    conn = get_db()
    if category:
        rows = conn.execute(
            """SELECT id, category, content, importance, ref_count, ts
            FROM relationship_memory
            WHERE session_id=? AND category=?
            ORDER BY importance * (1.0 + ref_count * 0.1) DESC
            LIMIT ?""",
            (session_id, category, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT id, category, content, importance, ref_count, ts
            FROM relationship_memory
            WHERE session_id=?
            ORDER BY category, importance DESC
            LIMIT ?""",
            (session_id, limit),
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def relmem_search(session_id: str, query: str, limit: int = 10) -> list[dict]:
    """搜索关系记忆"""
    conn = get_db()
    rows = conn.execute(
        """SELECT id, category, content, importance
        FROM relationship_memory
        WHERE session_id=? AND content LIKE ?
        ORDER BY importance DESC LIMIT ?""",
        (session_id, f"%{query}%", limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def relmem_stats(session_id: str) -> dict:
    """关系记忆统计"""
    conn = get_db()
    total = conn.execute(
        "SELECT COUNT(*) as c FROM relationship_memory WHERE session_id=?", (session_id,)
    ).fetchone()["c"]
    cats = conn.execute(
        "SELECT category, COUNT(*) as cnt FROM relationship_memory WHERE session_id=? GROUP BY category",
        (session_id,),
    ).fetchall()
    conn.close()
    return {"total": total, "categories": [dict(r) for r in cats]}


def intimacy_get(session_id: str) -> int:
    """获取亲密度总分"""
    conn = get_db()
    row = conn.execute(
        "SELECT COALESCE(SUM(delta), 0) as total FROM intimacy_log WHERE session_id=?", (session_id,)
    ).fetchone()
    conn.close()
    return int(row["total"])


def intimacy_add(session_id: str, delta: int, reason: str = "") -> int:
    """增加亲密度并返回新总分"""
    import time
    conn = get_db()
    conn.execute(
        "INSERT INTO intimacy_log (session_id, delta, reason, ts) VALUES (?, ?, ?, ?)",
        (session_id, delta, reason, time.time())
    )
    conn.commit()
    total = conn.execute(
        "SELECT COALESCE(SUM(delta), 0) as total FROM intimacy_log WHERE session_id=?", (session_id,)
    ).fetchone()["total"]
    conn.close()
    return int(total)


# ─── Stats ────────────────────────────────────────────

def stats_get(session_id):
    conn = get_db()
    total = conn.execute(
        "SELECT COUNT(*) as c FROM messages WHERE session_id=?", (session_id,)
    ).fetchone()["c"]
    first = conn.execute(
        "SELECT ts FROM messages WHERE session_id=? ORDER BY ts ASC LIMIT 1", (session_id,)
    ).fetchone()
    last = conn.execute(
        "SELECT ts FROM messages WHERE session_id=? ORDER BY ts DESC LIMIT 1", (session_id,)
    ).fetchone()
    conn.close()
    return {
        "total_messages": total,
        "first_message": first["ts"] if first else None,
        "last_message": last["ts"] if last else None,
    }


def messages_total():
    """当前库的消息总数（升级迁移判定用；表不存在时视为 0）。"""
    conn = get_db()
    try:
        row = conn.execute("SELECT COUNT(*) AS c FROM messages").fetchone()
        return int(row["c"] or 0)
    except sqlite3.OperationalError:
        return 0
    finally:
        conn.close()


def user_messages_total():
    """当前库的用户消息数（首启自动问候不算，避免误判"已有数据"）。"""
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM messages WHERE role='user'"
        ).fetchone()
        return int(row["c"] or 0)
    except sqlite3.OperationalError:
        return 0
    finally:
        conn.close()


def import_database(legacy_path):
    """用旧库整库覆盖当前库（覆盖前先把现有库复制备份）。

    使用 SQLite backup API，自动处理 WAL 内容；返回备份路径，无备份时为空串。
    """
    legacy = Path(legacy_path)
    if not legacy.exists():
        raise FileNotFoundError(f"旧数据库不存在: {legacy}")
    target = Path(DB_PATH)
    backup = ""
    if target.exists() and target.stat().st_size > 0:
        backup = f"{target}.bak-{int(time.time())}"
        for suffix in ("", "-wal", "-shm"):
            src = Path(f"{target}{suffix}")
            if src.exists():
                Path(f"{backup}{suffix}").write_bytes(src.read_bytes())
    src_conn = sqlite3.connect(str(legacy))
    dst_conn = sqlite3.connect(str(target))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return backup


# ─── Prompt Metrics（人格蒸馏 Step 0 基线） ────────────

def prompt_metrics_save(session_id: str, endpoint: str, layers: dict, total: int):
    """记录一次 prompt 各层字符数。纯观测，失败静默，绝不影响主流程。"""
    try:
        import json as _json
        conn = get_db()
        conn.execute(
            "INSERT INTO prompt_metrics (sid, endpoint, layers, total, ts) VALUES (?,?,?,?,?)",
            (session_id, endpoint, _json.dumps(layers, ensure_ascii=False), total, time.time()),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass


def prompt_metrics_stats(days: int = 7):
    """按 endpoint+层 聚合最近 N 天的长度统计（avg/max/count/样本总长大趋势）。"""
    import json as _json
    conn = get_db()
    since = time.time() - days * 86400
    rows = conn.execute(
        "SELECT endpoint, layers, total, ts FROM prompt_metrics WHERE ts > ? ORDER BY ts",
        (since,),
    ).fetchall()
    conn.close()
    by_layer = {}
    totals = []
    for r in rows:
        totals.append(r["total"])
        try:
            layers = _json.loads(r["layers"])
        except Exception:
            continue
        for k, v in layers.items():
            key = f'{r["endpoint"]}.{k}'
            by_layer.setdefault(key, []).append(v)
    def _agg(xs):
        return {"n": len(xs), "avg": round(sum(xs) / len(xs)), "max": max(xs)} if xs else None
    return {
        "days": days,
        "samples": len(totals),
        "total_avg": round(sum(totals) / len(totals)) if totals else 0,
        "total_max": max(totals) if totals else 0,
        "layers": {k: _agg(v) for k, v in sorted(by_layer.items())},
    }


# ─── Learning（学习系统 P1） ───────────────────────────

def learning_journal_save(sid, kind, scope, input_range, output_summary, items_produced):
    """写一条学习留痕，返回 journal id"""
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO learning_journal (sid, kind, scope, input_range, output_summary, items_produced, ran_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (sid, kind, scope, input_range, output_summary, items_produced, time.time()),
    )
    conn.commit()
    jid = cur.lastrowid
    conn.close()
    return jid


# ─── 思考留痕（P1） ──────────────────────────────────

def thought_trace_add(sid, turn_id, step, kind, content="", ref="", score=None,
                      latency_ms=None, snapshot=None):
    """写一条思考留痕；调用方负责异常兜底（观测不能拖倒主链路）"""
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO thought_trace "
            "(turn_id, sid, step, kind, ref, content, score, latency_ms, snapshot, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (turn_id, sid, step, kind, ref, (content or "")[:4000], score,
             latency_ms, snapshot, time.time()),
        )
        conn.commit()
    finally:
        conn.close()


def thought_trace_turn(turn_id, sid=None):
    """取一轮的完整轨迹（按 step 升序）"""
    conn = get_db()
    try:
        sql = "SELECT * FROM thought_trace WHERE turn_id=?"
        args = [turn_id]
        if sid:
            sql += " AND sid=?"
            args.append(sid)
        sql += " ORDER BY step"
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def thought_trace_recent(sid=None, limit=20):
    """最近的轮次概览（turn_id / 步骤数 / 时间）"""
    conn = get_db()
    try:
        if sid:
            rows = conn.execute(
                "SELECT turn_id, sid, MIN(created_at) AS ts, COUNT(*) AS steps "
                "FROM thought_trace WHERE sid=? GROUP BY turn_id "
                "ORDER BY ts DESC LIMIT ?", (sid, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT turn_id, sid, MIN(created_at) AS ts, COUNT(*) AS steps "
                "FROM thought_trace GROUP BY turn_id ORDER BY ts DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def thought_trace_stats(days=7, sid=None):
    """P1.5 基线：按轮次统计路由覆盖、判分质量和各技能表现。"""
    since = time.time() - days * 86400
    where = "created_at >= ?"
    args = [since]
    if sid:
        where += " AND sid=?"
        args.append(sid)

    conn = get_db()
    try:
        turn_row = conn.execute(
            "SELECT COUNT(DISTINCT turn_id) AS turns, "
            "COUNT(DISTINCT CASE WHEN ref <> '' THEN turn_id END) AS routed_turns "
            f"FROM thought_trace WHERE kind='act' AND {where}",
            args,
        ).fetchone()
        rows = conn.execute(
            "SELECT id, turn_id, ref, content, score, latency_ms "
            f"FROM thought_trace WHERE kind='check' AND {where} ORDER BY id",
            args,
        ).fetchall()
    finally:
        conn.close()

    # 同一 turn 若意外写入多次 check，只采用最新一条，避免重复样本放大比率。
    latest = {row["turn_id"]: row for row in rows}
    overall = []
    by_skill = {}
    for row in latest.values():
        try:
            payload = json.loads(row["content"] or "{}")
        except (json.JSONDecodeError, TypeError):
            payload = {}
        status = payload.get("status") if isinstance(payload, dict) else None
        invalid = status not in ("pass", "low", "unavailable")
        if invalid:
            # 留痕损坏也无法提供有效判分，单列 invalid 便于区分遥测问题。
            status = "unavailable"
        item = (status, row["score"], row["latency_ms"], invalid)
        overall.append(item)
        by_skill.setdefault(row["ref"] or "unknown", []).append(item)

    def _aggregate(items):
        checks = len(items)
        low = sum(item[0] == "low" for item in items)
        unavailable = sum(item[0] == "unavailable" for item in items)
        invalid = sum(item[3] for item in items)
        judged = checks - unavailable
        scores = [item[1] for item in items
                  if item[0] in ("pass", "low") and isinstance(item[1], (int, float))]
        latencies = [item[2] for item in items if isinstance(item[2], (int, float))]
        return {
            "checks": checks,
            "judged": judged,
            "passed": checks - unavailable - low,
            "low": low,
            "unavailable": unavailable,
            "invalid": invalid,
            "low_rate": round(low / judged, 4) if judged else None,
            "unavailable_rate": round(unavailable / checks, 4) if checks else None,
            "avg_score": round(sum(scores) / len(scores), 4) if scores else None,
            "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else None,
        }

    turns = turn_row["turns"] or 0
    routed_turns = turn_row["routed_turns"] or 0
    return {
        "days": days,
        "since": since,
        "turns": turns,
        "routed_turns": routed_turns,
        "route_rate": round(routed_turns / turns, 4) if turns else None,
        "check_coverage": round(len(latest) / routed_turns, 4) if routed_turns else None,
        "overall": _aggregate(overall),
        "skills": {name: _aggregate(items) for name, items in sorted(by_skill.items())},
    }


def thought_trace_prune(days=30):
    """清理过期轨迹，返回删除条数"""
    conn = get_db()
    try:
        cur = conn.execute(
            "DELETE FROM thought_trace WHERE created_at < ?",
            (time.time() - days * 86400,),
        )
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


def learning_journal_last(sid, kind):
    """某 session 某类学习的最近一条记录（Distiller 取增量水位用）"""
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM learning_journal WHERE sid=? AND kind=? ORDER BY id DESC LIMIT 1",
        (sid, kind),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def learning_journal_list(sid=None, limit=50):
    conn = get_db()
    if sid:
        rows = conn.execute(
            "SELECT * FROM learning_journal WHERE sid=? ORDER BY id DESC LIMIT ?",
            (sid, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM learning_journal ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def review_queue_add(sid, kind, payload):
    """暂存一条待确认产出（payload 为可 JSON 序列化对象），返回 id"""
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO review_queue (sid, kind, payload, status, created_at) VALUES (?,?,?,'pending',?)",
        (sid, kind, json.dumps(payload, ensure_ascii=False), time.time()),
    )
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def review_queue_list(status=None, limit=50):
    conn = get_db()
    if status:
        rows = conn.execute(
            "SELECT * FROM review_queue WHERE status=? ORDER BY id DESC LIMIT ?",
            (status, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM review_queue ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def facts_list_active(session_id, limit=500):
    """全部 active 记忆（Consolidator 去重用）"""
    conn = get_db()
    rows = conn.execute(
        "SELECT id, fact, importance, ref_count FROM memory_facts "
        "WHERE session_id=? AND COALESCE(status,'active')='active' ORDER BY id LIMIT ?",
        (session_id, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def facts_mark_merged(session_id, keep_id, drop_id, new_fact, new_importance):
    """合并两条记忆：keep 更新文本/重要度，drop 置 merged 并挂 supersedes 链（可撤销）"""
    conn = get_db()
    now = time.time()
    conn.execute(
        "UPDATE memory_facts SET fact=?, importance=?, ref_count=ref_count+1, last_referenced=? "
        "WHERE id=? AND session_id=?",
        (new_fact, new_importance, now, keep_id, session_id),
    )
    conn.execute(
        "UPDATE memory_facts SET status='merged', supersedes_id=? WHERE id=? AND session_id=?",
        (keep_id, drop_id, session_id),
    )
    conn.commit()
    conn.close()


def facts_sessions():
    """有记忆的所有 session id（Consolidator 遍历用）"""
    conn = get_db()
    rows = conn.execute("SELECT DISTINCT session_id FROM memory_facts").fetchall()
    conn.close()
    return [r["session_id"] for r in rows]


# ─── Skill Tips（学习系统 P2） ─────────────────────────

MAX_TIP_INJECTIONS_PER_SKILL = 3


def skill_tips_save(skill, situation, tip, confidence=0.5, source_execution_id=None,
                    status="draft"):
    """保存一条技能技巧，返回 id。同技能同tip（相似度≥0.8）则叠加 evidence_count。"""
    conn = get_db()
    rows = conn.execute(
        "SELECT id, tip, evidence_count, confidence FROM skill_tips "
        "WHERE skill=? AND status!='retired'", (skill,)
    ).fetchall()
    for row in rows:
        if _similarity(tip, row["tip"]) >= 0.8:
            new_conf = min(1.0, (row["confidence"] or 0.5) + 0.1)
            conn.execute(
                "UPDATE skill_tips SET evidence_count=evidence_count+1, confidence=? WHERE id=?",
                (new_conf, row["id"]),
            )
            conn.commit()
            tid = row["id"]
            conn.close()
            return tid
    cur = conn.execute(
        "INSERT INTO skill_tips (skill, situation, tip, confidence, source_execution_id, status, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (skill, situation, tip, confidence, source_execution_id, status, time.time()),
    )
    conn.commit()
    tid = cur.lastrowid
    conn.close()
    return tid


def skill_tips_load_active(skill, limit=None):
    """读取注入用 active tips；单技能最多 3 条，按置信度×证据数排序。"""
    limit = MAX_TIP_INJECTIONS_PER_SKILL if limit is None else min(
        int(limit), MAX_TIP_INJECTIONS_PER_SKILL,
    )
    conn = get_db()
    rows = conn.execute(
        "SELECT id, situation, tip, confidence, evidence_count FROM skill_tips "
        "WHERE skill=? AND status='active' "
        "ORDER BY confidence * (1.0 + evidence_count * 0.2) DESC LIMIT ?",
        (skill, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def skill_tips_merge(keep_id, drop_id, tip, situation=None):
    """把同技能 active drop 合并进 keep，保留历史事件并退休 drop。"""
    if keep_id == drop_id:
        raise ValueError("keep_id 与 drop_id 不能相同")
    if not (tip or "").strip():
        raise ValueError("合并后的 tip 不能为空")
    conn = get_db()
    try:
        keep = conn.execute("SELECT * FROM skill_tips WHERE id=?", (keep_id,)).fetchone()
        drop = conn.execute("SELECT * FROM skill_tips WHERE id=?", (drop_id,)).fetchone()
        if not keep or keep["status"] != "active":
            raise ValueError(f"tip #{keep_id} 不存在或不是 active")
        if not drop or drop["status"] != "active":
            raise ValueError(f"tip #{drop_id} 不存在或不是 active")
        if keep["skill"] != drop["skill"]:
            raise ValueError("只能合并同技能 tip")
        conn.execute(
            "UPDATE skill_tips SET situation=?, tip=?, confidence=?, evidence_count=? WHERE id=?",
            (
                keep["situation"] if situation is None else situation,
                tip.strip(),
                max(keep["confidence"] or 0.5, drop["confidence"] or 0.5),
                (keep["evidence_count"] or 1) + (drop["evidence_count"] or 1),
                keep_id,
            ),
        )
        conn.execute("UPDATE skill_tips SET status='retired' WHERE id=?", (drop_id,))
        conn.commit()
        row = conn.execute("SELECT * FROM skill_tips WHERE id=?", (keep_id,)).fetchone()
        return dict(row)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def skill_tips_list(skill=None, status=None, limit=100):
    conn = get_db()
    sql = "SELECT * FROM skill_tips"
    conds, params = [], []
    if skill:
        conds.append("skill=?")
        params.append(skill)
    if status:
        conds.append("status=?")
        params.append(status)
    if conds:
        sql += " WHERE " + " AND ".join(conds)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def skill_tips_set_status(tip_id, status):
    """draft/active/retired 状态流转"""
    conn = get_db()
    conn.execute("UPDATE skill_tips SET status=? WHERE id=?", (status, tip_id))
    conn.commit()
    conn.close()


def skill_tips_demote(tip_id, confidence):
    """自动降级：回到 draft 并下调置信度（不删除、可人工恢复 active）。"""
    conn = get_db()
    conn.execute(
        "UPDATE skill_tips SET status='draft', confidence=? WHERE id=?",
        (confidence, tip_id),
    )
    conn.commit()
    conn.close()


def skill_tips_get(tip_id):
    conn = get_db()
    row = conn.execute("SELECT * FROM skill_tips WHERE id=?", (tip_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


# ─── Tip 注入事件（学习系统 P2） ──────────────────────

def tip_events_save_injected(turn_id, sid, skill, tip_ids):
    """记录某轮注入的 tip；同轮同 tip 幂等，返回实际写入条数。"""
    if not turn_id or not tip_ids:
        return 0
    conn = get_db()
    now = time.time()
    inserted = 0
    for tip_id in dict.fromkeys(tip_ids):
        cur = conn.execute(
            "INSERT OR IGNORE INTO tip_events "
            "(turn_id, sid, skill, tip_id, event, created_at) VALUES (?,?,?,?,?,?)",
            (turn_id, sid or "", skill, int(tip_id), "injected", now),
        )
        inserted += 1 if cur.rowcount > 0 else 0
    conn.commit()
    conn.close()
    return inserted


def tip_events_save_outcome(turn_id, score, detail=""):
    """为某轮已注入的 tip 补写结果事件；同轮同 tip 幂等，返回实际写入条数。"""
    if not turn_id:
        return 0
    conn = get_db()
    rows = conn.execute(
        "SELECT sid, skill, tip_id FROM tip_events "
        "WHERE turn_id=? AND event='injected'",
        (turn_id,),
    ).fetchall()
    now = time.time()
    inserted = 0
    for row in rows:
        cur = conn.execute(
            "INSERT OR IGNORE INTO tip_events "
            "(turn_id, sid, skill, tip_id, event, score, detail, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (turn_id, row["sid"], row["skill"], row["tip_id"],
             "outcome", score, detail, now),
        )
        inserted += 1 if cur.rowcount > 0 else 0
    conn.commit()
    conn.close()
    return inserted


def tip_events_turn(turn_id):
    """某轮的全部 tip 事件（injected 在前，outcome 在后）。"""
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM tip_events WHERE turn_id=? ORDER BY id", (turn_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def tip_events_latest_injected_turn(sid, skill, within=1800):
    """同 sid+skill 最近一次注入的 turn_id（把否定/重问归因到具体轮次）。"""
    conn = get_db()
    row = conn.execute(
        "SELECT turn_id FROM tip_events WHERE sid=? AND skill=? AND event='injected' "
        "AND created_at>=? ORDER BY created_at DESC, id DESC LIMIT 1",
        (sid or "", skill, time.time() - within),
    ).fetchone()
    conn.close()
    return row["turn_id"] if row else None


def tip_health_stats(production_only=True):
    """按 tip 聚合真实使用证据：注入次数、结果事件次数、失败次数、平均分。

    production_only=True 时排除 replay-/m2-/m2b-/p2-live- 等测试会话，
    避免小样本 A/B 重放的分数被当成真实使用证据。
    """
    from .skills.skill_reflector import is_production_session  # 延迟导入避免循环依赖

    conn = get_db()
    rows = conn.execute("SELECT sid, tip_id, event, score FROM tip_events").fetchall()
    conn.close()
    stats = {}
    for r in rows:
        if production_only and not is_production_session(r["sid"] or ""):
            continue
        s = stats.setdefault(
            r["tip_id"], {"injected": 0, "outcomes": 0, "failures": 0, "score_sum": 0.0},
        )
        if r["event"] == "injected":
            s["injected"] += 1
        elif r["event"] == "outcome":
            s["outcomes"] += 1
            score = r["score"] if r["score"] is not None else 0.0
            s["score_sum"] += score
            if score <= 0.2:
                s["failures"] += 1
    for s in stats.values():
        s["avg_score"] = s["score_sum"] / s["outcomes"] if s["outcomes"] else None
        del s["score_sum"]
    return stats


# ─── Autonomy Grants（学习系统 P2） ────────────────────

def grants_get(scope):
    """取某 scope 的授权级别；未授权或已过期一律视为 L2"""
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM autonomy_grants WHERE scope=?", (scope,)
    ).fetchone()
    conn.close()
    if not row:
        return "L2"
    if row["expires_at"] and row["expires_at"] < time.time():
        return "L2"
    return row["level"]


def grants_list():
    conn = get_db()
    rows = conn.execute("SELECT * FROM autonomy_grants ORDER BY scope").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def grants_upsert(scope, level, expires_at=None):
    """设置某 scope 的授权级别（L0/L1/L2），返回该行"""
    if level not in ("L0", "L1", "L2"):
        raise ValueError(f"非法授权级别: {level}")
    conn = get_db()
    now = time.time()
    conn.execute(
        "INSERT INTO autonomy_grants (scope, level, granted_at, expires_at) VALUES (?,?,?,?) "
        "ON CONFLICT(scope) DO UPDATE SET level=excluded.level, "
        "granted_at=excluded.granted_at, expires_at=excluded.expires_at",
        (scope, level, now, expires_at),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM autonomy_grants WHERE scope=?", (scope,)).fetchone()
    conn.close()
    return dict(row)


# ─── Review Queue 补充（学习系统 P2） ──────────────────

def review_queue_get(rid):
    conn = get_db()
    row = conn.execute("SELECT * FROM review_queue WHERE id=?", (rid,)).fetchone()
    conn.close()
    return dict(row) if row else None


def review_queue_resolve(rid, status):
    """approve/reject 后更新状态；返回更新后的行（payload 已解析为 dict）"""
    if status not in ("approved", "rejected"):
        raise ValueError(f"非法状态: {status}")
    conn = get_db()
    conn.execute(
        "UPDATE review_queue SET status=?, resolved_at=? WHERE id=?",
        (status, time.time(), rid),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM review_queue WHERE id=?", (rid,)).fetchone()
    conn.close()
    if not row:
        return None
    result = dict(row)
    try:
        result["payload"] = json.loads(result["payload"])
    except (json.JSONDecodeError, TypeError):
        pass
    return result


# ─── 能力清单（D：能力声明与获取授权） ───────────────

CAPABILITY_FIELDS = (
    "display_name", "category", "description", "provides", "limits",
    "data_source", "risk", "status", "grant_scope", "manifest", "builtin",
)


def capability_upsert(sid, name, **fields):
    """写入/更新一条能力状态；sid='' 表示内置能力。"""
    sid = sid or ""
    now = time.time()
    vals = {k: v for k, v in fields.items() if k in CAPABILITY_FIELDS}
    if isinstance(vals.get("manifest"), (dict, list)):
        vals["manifest"] = json.dumps(vals["manifest"], ensure_ascii=False)
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT id FROM capabilities WHERE sid=? AND name=?", (sid, name)
        ).fetchone()
        if row:
            if vals:
                sets = ", ".join(f"{k}=?" for k in vals)
                conn.execute(
                    f"UPDATE capabilities SET {sets}, updated_at=? WHERE id=?",
                    (*vals.values(), now, row["id"]),
                )
        else:
            cols = ["sid", "name"] + list(vals)
            ph = ",".join("?" for _ in cols)
            conn.execute(
                f"INSERT INTO capabilities ({','.join(cols)}) VALUES ({ph})",
                (sid, name, *vals.values()),
            )
        conn.commit()
        out = conn.execute(
            "SELECT * FROM capabilities WHERE sid=? AND name=?", (sid, name)
        ).fetchone()
        return dict(out) if out else None
    finally:
        conn.close()


def capability_rows(sid=""):
    """内置行（sid=''）+ 该会话个人行；同名由个人行覆盖，合并逻辑在 capability.py。"""
    conn = get_db()
    try:
        if sid:
            rows = conn.execute(
                "SELECT * FROM capabilities WHERE sid IN ('', ?)", (sid,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM capabilities WHERE sid=''").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def capability_get(sid, name):
    """优先取个人行，没有则退回内置行。"""
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT * FROM capabilities WHERE sid=? AND name=?", (sid or "", name)
        ).fetchone()
        if not row and sid:
            row = conn.execute(
                "SELECT * FROM capabilities WHERE sid='' AND name=?", (name,)
            ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


# ─── 工具调用审计（统一工具层） ─────────────────────

def tool_invocation_add(sid, tool, source="", ok=False, error_kind="", error="",
                        elapsed_ms=0, params=""):
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO tool_invocations "
            "(sid, tool, source, ok, error_kind, error, elapsed_ms, params, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (sid or "", tool, source or "", 1 if ok else 0, error_kind or "",
             (error or "")[:300], int(elapsed_ms or 0), (params or "")[:500], time.time()),
        )
        conn.commit()
    finally:
        conn.close()


def tool_invocations_recent(tool=None, limit=20):
    conn = get_db()
    try:
        if tool:
            rows = conn.execute(
                "SELECT * FROM tool_invocations WHERE tool=? ORDER BY id DESC LIMIT ?",
                (tool, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM tool_invocations ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ─── MCP 服务器配置 ────────────────────────────────────

def _mcp_row(row) -> dict:
    data = dict(row)
    for key, default in (("args", []), ("env", {}), ("tools", [])):
        try:
            data[key] = json.loads(data.get(key) or "")
        except Exception:
            data[key] = default
    data["enabled"] = bool(data.get("enabled"))
    return data


def mcp_server_upsert(name, command, args, env=None, tools=None, enabled=True,
                      last_error=""):
    """新增或更新一个 MCP 服务器配置，返回该行。"""
    conn = get_db()
    now = time.time()
    args_json = json.dumps(list(args or []), ensure_ascii=False)
    env_json = json.dumps(dict(env or {}), ensure_ascii=False)
    tools_json = json.dumps(list(tools or []), ensure_ascii=False)
    try:
        conn.execute(
            "INSERT INTO mcp_servers "
            "(name, command, args, env, tools, enabled, last_error, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET command=excluded.command, "
            "args=excluded.args, env=excluded.env, tools=excluded.tools, "
            "enabled=excluded.enabled, last_error=excluded.last_error, "
            "updated_at=excluded.updated_at",
            (name, command, args_json, env_json, tools_json,
             1 if enabled else 0, last_error or "", now, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM mcp_servers WHERE name=?", (name,)).fetchone()
    finally:
        conn.close()
    return _mcp_row(row)


def mcp_servers_list():
    conn = get_db()
    try:
        rows = conn.execute("SELECT * FROM mcp_servers ORDER BY name").fetchall()
        return [_mcp_row(r) for r in rows]
    finally:
        conn.close()


def mcp_server_get(name):
    conn = get_db()
    try:
        row = conn.execute("SELECT * FROM mcp_servers WHERE name=?", (name,)).fetchone()
    finally:
        conn.close()
    return _mcp_row(row) if row else None


def mcp_server_set_enabled(name, enabled):
    conn = get_db()
    try:
        cur = conn.execute(
            "UPDATE mcp_servers SET enabled=?, updated_at=? WHERE name=?",
            (1 if enabled else 0, time.time(), name),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def mcp_server_set_tools(name, tools, last_error=""):
    conn = get_db()
    try:
        conn.execute(
            "UPDATE mcp_servers SET tools=?, last_error=?, updated_at=? WHERE name=?",
            (json.dumps(list(tools or []), ensure_ascii=False), last_error or "",
             time.time(), name),
        )
        conn.commit()
    finally:
        conn.close()


def mcp_server_set_error(name, last_error):
    conn = get_db()
    try:
        conn.execute(
            "UPDATE mcp_servers SET last_error=?, updated_at=? WHERE name=?",
            ((last_error or "")[:300], time.time(), name),
        )
        conn.commit()
    finally:
        conn.close()


def mcp_server_delete(name):
    conn = get_db()
    try:
        cur = conn.execute("DELETE FROM mcp_servers WHERE name=?", (name,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


# ─── MCP 工具别名 ──────────────────────────────────────

def mcp_alias_upsert(tool, aliases, base_dir=""):
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO mcp_tool_aliases (tool, aliases, base_dir, updated_at) "
            "VALUES (?,?,?,?) ON CONFLICT(tool) DO UPDATE SET "
            "aliases=excluded.aliases, base_dir=excluded.base_dir, "
            "updated_at=excluded.updated_at",
            (tool, json.dumps(list(aliases or []), ensure_ascii=False),
             base_dir or "", time.time()),
        )
        conn.commit()
    finally:
        conn.close()


def mcp_alias_delete(tool):
    conn = get_db()
    try:
        cur = conn.execute("DELETE FROM mcp_tool_aliases WHERE tool=?", (tool,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def mcp_aliases_map():
    conn = get_db()
    try:
        rows = conn.execute("SELECT * FROM mcp_tool_aliases").fetchall()
    finally:
        conn.close()
    out = {}
    for row in rows:
        data = dict(row)
        try:
            aliases = json.loads(data.get("aliases") or "[]")
        except Exception:
            aliases = []
        out[data["tool"]] = {
            "aliases": [a for a in aliases if isinstance(a, str) and a.strip()],
            "base_dir": data.get("base_dir") or "",
        }
    return out


def tool_invocation_stats(days=7):
    """按工具汇总调用量、成功率、平均耗时；供 /api/tools 和周报使用。"""
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT tool, ok, elapsed_ms FROM tool_invocations WHERE created_at>=?",
            (time.time() - days * 86400,),
        ).fetchall()
    finally:
        conn.close()
    stats = {}
    for r in rows:
        s = stats.setdefault(r["tool"], {"calls": 0, "ok": 0, "elapsed_ms": 0})
        s["calls"] += 1
        s["ok"] += 1 if r["ok"] else 0
        s["elapsed_ms"] += r["elapsed_ms"] or 0
    for s in stats.values():
        s["success_rate"] = round(s["ok"] / s["calls"], 3) if s["calls"] else None
        s["avg_ms"] = int(s["elapsed_ms"] / s["calls"]) if s["calls"] else 0
        del s["elapsed_ms"]
    return stats


# ─── M4 需求预测（开口前预测 / 下一句对照） ─────────────

def need_prediction_add(sid, turn_id, predicted, confidence, basis, production=1,
                        label_version=2):
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO need_predictions "
        "(sid, turn_id, predicted, confidence, basis, production, label_version, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (sid, turn_id, predicted, confidence, basis, 1 if production else 0,
         label_version, time.time()),
    )
    conn.commit()
    pid = cur.lastrowid
    conn.close()
    return pid


def need_prediction_pending(sid):
    """本会话最近一条尚未等到下一句的预测。"""
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM need_predictions WHERE sid=? AND actual IS NULL "
        "ORDER BY id DESC LIMIT 1",
        (sid,),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def need_prediction_resolve(pid, actual, actual_turn_id=None):
    """写入实际需求；unknown 时 matched 为 NULL，不计入准确率。"""
    conn = get_db()
    row = conn.execute(
        "SELECT predicted FROM need_predictions WHERE id=?", (pid,)
    ).fetchone()
    if not row:
        conn.close()
        return None
    matched = None if actual == "unknown" else (1 if row["predicted"] == actual else 0)
    conn.execute(
        "UPDATE need_predictions SET actual=?, actual_turn_id=?, matched=?, resolved_at=? "
        "WHERE id=?",
        (actual, actual_turn_id, matched, time.time(), pid),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM need_predictions WHERE id=?", (pid,)).fetchone()
    conn.close()
    return dict(row) if row else None


def need_prediction_list(sid=None, limit=200, production_only=False):
    conn = get_db()
    sql = "SELECT * FROM need_predictions"
    cond, params = [], []
    if sid:
        cond.append("sid=?")
        params.append(sid)
    if production_only:
        cond.append("production=1")
    if cond:
        sql += " WHERE " + " AND ".join(cond)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def need_prediction_rows_since(start_ts, production_only=True, label_version=2):
    conn = get_db()
    sql = ("SELECT predicted, confidence, actual, matched FROM need_predictions "
           "WHERE created_at>=? AND label_version>=?")
    if production_only:
        sql += " AND production=1"
    rows = conn.execute(sql, (start_ts, label_version)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ─── 知识空白（学习系统 P4） ─────────────────────────

# 匹配同类话题时忽略的虚词/泛化二元组（避免"用户想了解的X"被判成同一话题）
_GAP_STOP_CHARS = set("的了是我你他她它在就都也很吗呢吧啊这那个么")
_GAP_STOP_BIGRAMS = {
    "用户", "想了", "了解", "知道", "不懂", "这个", "那个", "什么",
    "怎么", "可以", "就是", "一个", "喜欢", "想要", "关于", "她",
}


def _gap_topic_match(a, b):
    """判断两个知识空白话题是否为同一件事。
    先走字面相似度；不达标时退回"有意义的共享二元组≥2"（容忍换说法）。"""
    if _similarity(a, b) >= 0.6:
        return True

    def _meaningful(s):
        bgs = {s[i:i + 2] for i in range(len(s) - 1)}
        return {
            g for g in bgs
            if g not in _GAP_STOP_BIGRAMS
            and not any(c in _GAP_STOP_CHARS for c in g)
        }

    return len(_meaningful(a) & _meaningful(b)) >= 2


def knowledge_gaps_add(sid, topic, question="", occurrences=1):
    """记录一个知识空白话题；同类话题已存在则按 occurrences 累加计数。返回该 gap 行。"""
    occurrences = max(1, int(occurrences or 1))
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT id, topic FROM knowledge_gaps "
            "WHERE sid=? AND status IN ('open','pending_review','armed')",
            (sid,),
        ).fetchall()
        for r in rows:
            if _gap_topic_match(r["topic"], topic):
                conn.execute(
                    "UPDATE knowledge_gaps SET count=count+?, last_seen=? WHERE id=?",
                    (occurrences, time.time(), r["id"]),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM knowledge_gaps WHERE id=?", (r["id"],)).fetchone()
                return dict(row)
        cur = conn.execute(
            "INSERT INTO knowledge_gaps (sid, topic, question, count, status, last_seen, created_at) "
            "VALUES (?,?,?,?, 'open', ?,?)",
            (sid, topic, question, occurrences, time.time(), time.time()),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM knowledge_gaps WHERE id=?", (cur.lastrowid,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def knowledge_gaps_set_status(gap_id, status, question=None):
    conn = get_db()
    try:
        if question is not None:
            conn.execute(
                "UPDATE knowledge_gaps SET status=?, question=? WHERE id=?",
                (status, question, gap_id),
            )
        else:
            conn.execute("UPDATE knowledge_gaps SET status=? WHERE id=?", (status, gap_id))
        conn.commit()
    finally:
        conn.close()


def knowledge_gaps_pop_armed(sid, cooldown_hours=6):
    """取一个已 armed 的提问，标记为 asked。冷却期内（刚问过）返回 None。"""
    conn = get_db()
    try:
        cutoff = time.time() - cooldown_hours * 3600
        recent = conn.execute(
            "SELECT COUNT(*) AS c FROM knowledge_gaps WHERE sid=? AND status='asked' AND asked_at>?",
            (sid, cutoff),
        ).fetchone()["c"]
        if recent:
            return None
        row = conn.execute(
            "SELECT * FROM knowledge_gaps WHERE sid=? AND status='armed' ORDER BY count DESC, id LIMIT 1",
            (sid,),
        ).fetchone()
        if not row:
            return None
        conn.execute(
            "UPDATE knowledge_gaps SET status='asked', asked_at=? WHERE id=?",
            (time.time(), row["id"]),
        )
        conn.commit()
        return dict(row)
    finally:
        conn.close()


def knowledge_gaps_list(sid=None, status=None, limit=50):
    conds, params = [], []
    if sid:
        conds.append("sid=?"); params.append(sid)
    if status:
        conds.append("status=?"); params.append(status)
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    conn = get_db()
    try:
        rows = conn.execute(
            f"SELECT * FROM knowledge_gaps {where} ORDER BY id DESC LIMIT ?",
            params + [limit],
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ─── 遗忘曲线（学习系统 P4） ─────────────────────────

def facts_apply_decay(decay_base=0.9, period_days=30.0, fade_threshold=0.25, min_age_days=1.0):
    """遗忘曲线：importance *= 0.9^(距上次衰减的天数/30)；低于阈值进 faded（不删除，仅不再注入）。
    幂等：以 last_decay_at 记录上次衰减时间，重复运行不会重复扣减同一时间段。"""
    now = time.time()
    stats = {"decayed": 0, "faded": 0}
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT id, importance, last_referenced, COALESCE(last_decay_at, 0) AS last_decay_at "
            "FROM memory_facts WHERE COALESCE(status,'active')='active'"
        ).fetchall()
        for r in rows:
            base = r["last_decay_at"] or r["last_referenced"] or now
            days = (now - base) / 86400.0
            if days < min_age_days:
                continue
            new_imp = r["importance"] * (decay_base ** (days / period_days))
            if new_imp < fade_threshold:
                conn.execute(
                    "UPDATE memory_facts SET importance=?, status='faded', last_decay_at=? WHERE id=?",
                    (round(new_imp, 4), now, r["id"]),
                )
                stats["faded"] += 1
            else:
                conn.execute(
                    "UPDATE memory_facts SET importance=?, last_decay_at=? WHERE id=?",
                    (round(new_imp, 4), now, r["id"]),
                )
                stats["decayed"] += 1
        conn.commit()
    finally:
        conn.close()
    return stats
