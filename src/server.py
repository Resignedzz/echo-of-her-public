"""
Echo of Her — FastAPI 路由 + 启动入口
"""
import asyncio
import json
import logging
import mimetypes
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import BASE_DIR, DB_PATH, EMOTION_CHECK_INTERVAL, VOICES
from . import config as app_config
from . import db
from . import memory_vectors
from . import tts
from . import emotion
from . import emotion_fusion

# 对话温度：压低采样方差（同一问题不该给出互相矛盾的事实）。
# 默认 0；想要更活泼的语气可设 CHAT_TEMPERATURE=0.3
CHAT_TEMPERATURE = float(os.environ.get("CHAT_TEMPERATURE", "0"))

# 最近一次对话时间：给后台重任务（STT 预加载等）让路，避免抢带宽造成尾延迟
# 初值取启动时刻，保证 STT 预加载至少等 60s 再开始
_last_chat_ts = time.time()

# .mjs 必须按 JS 模块 MIME 返回，否则浏览器 import() 会报"Failed to fetch dynamically imported module"
mimetypes.add_type("text/javascript", ".mjs")
from . import llm
from . import chat_parser
from . import persona_extractor
from . import stt
from .reply_repair import repair_final_reply
from .source_guard import build_source_guard
from .refusal import build_stance_block, capture_refusal
from .need_predict import predict_next_need, resolve_pending as resolve_need_prediction
from .skills import skill_manager
from .skills.task_planner import TaskPlanner
from .skills.skill_executor import SkillExecutor
from .skills.base_skill import SkillContext
from .skills.skill_router import mark_reask, mark_rejection, route_and_run
from .preference_learner import get_preference_learner
from .persona_growth import get_persona_growth_engine
from .learning_scheduler import get_learning_scheduler
from . import action_specs
from . import action_learner
from . import snapshots

# ─── Pydantic Models ──────────────────────────────────

class MessageReq(BaseModel):
    sid: str
    role: str
    content: str

class MessagesReq(BaseModel):
    sid: str
    messages: list[dict]

class ProfileReq(BaseModel):
    key: str
    value: str = ""

class FactsReq(BaseModel):
    sid: str
    facts: list

class FactDeleteReq(BaseModel):
    sid: str
    id: int

class FactUpdateReq(BaseModel):
    sid: str
    id: int
    fact: Optional[str] = None
    category: Optional[str] = None
    importance: Optional[float] = None
    pinned: Optional[bool] = None

class FactForgetReq(BaseModel):
    sid: str
    id: int

class FactSearchReq(BaseModel):
    sid: str
    query: str

class EmotionFuseReq(BaseModel):
    camera_mood: Optional[str] = None
    camera_confidence: Optional[float] = None
    voice_mood: Optional[str] = None
    voice_confidence: Optional[float] = None
    text_mood: Optional[str] = None
    text_confidence: Optional[float] = None

class ChatReq(BaseModel):
    sid: str
    message: str
    voice: str = "xiaoxiao"
    mood: str = "neutral"
    system_prompt: str = ""  # 前端传入完整 system prompt
    internal: bool = False  # 主动消息/事件提醒等内部调用：不写入用户历史、不触发学习
    emotion: Optional[EmotionFuseReq] = None  # 三路情绪（文本/语音/摄像头），用于后端融合

class ImportChatReq(BaseModel):
    sid: str
    file_path: str
    target_name: str
    fmt: str = "auto"

# ─── WebSocket Manager ────────────────────────────────

class WSManager:
    def __init__(self):
        self.connections: dict[str, list[WebSocket]] = {}  # sid → [ws, ...]

    async def connect(self, sid: str, ws: WebSocket):
        await ws.accept()
        self.connections.setdefault(sid, []).append(ws)

    def disconnect(self, sid: str, ws: WebSocket):
        if sid in self.connections:
            self.connections[sid] = [w for w in self.connections[sid] if w is not ws]
            if not self.connections[sid]:
                del self.connections[sid]

    async def broadcast(self, sid: str, data: dict):
        for ws in self.connections.get(sid, []):
            try:
                await ws.send_json(data)
            except Exception:
                pass


ws_manager = WSManager()

# ─── App Lifecycle ────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    # 加载技能系统
    from pathlib import Path
    skills_dir = Path(__file__).parent / "skills" / "skills"
    skill_count = await skill_manager.load_skills_from_dir(skills_dir)
    # 初始化任务规划器和执行器
    app.state.task_planner = TaskPlanner(skill_manager)
    app.state.skill_executor = SkillExecutor(skill_manager)
    # whisper 模型首次使用自动下载（~150MB），不阻塞启动
    # 定时情绪检测已停用：该循环每 60 秒用 cv2 打开摄像头拍照，
    # 会与浏览器 WebRTC 抢设备（Windows 下摄像头常被独占，导致前端 getUserMedia 挂起）。
    # 需要恢复时改为 asyncio.create_task(_emotion_loop()) 即可。
    emotion_task = None
    # 启动自主学习调度器（学习系统 P1：静默提炼 + 周期巩固）
    learning_scheduler = get_learning_scheduler()
    await learning_scheduler.start()
    # 预加载 STT 模型：首次加载约 10~20s（首次还要下载 ~150MB），提前跑掉，
    # 避免用户第一句话卡在"识别中"。但不能压着用户的首轮对话跑：
    # 下载会挤占带宽，实测会把并发的检索请求从 3s 拖到 27s。
    async def _preload_stt():
        try:
            # 等到最近一轮对话静默 60s 再加载，避免和在线对话抢带宽/CPU
            while time.time() - _last_chat_ts < 60:
                await asyncio.sleep(10)
            await stt.warmup()
        except Exception as e:
            print(f"[STT] 预加载失败（首次识别时会重试）: {e}", flush=True)
    app.state.stt_preload = asyncio.create_task(_preload_stt())

    # 语义向量模型（约 25MB）后台加载；失败自动降级字面召回，不阻塞聊天
    async def _preload_embed():
        try:
            while time.time() - _last_chat_ts < 15:
                await asyncio.sleep(5)
            ok = await asyncio.to_thread(memory_vectors.ensure_loaded, True)
            if not ok:
                print("[memory] 语义向量不可用，记忆召回将降级为字面匹配", flush=True)
        except Exception as e:
            print(f"[memory] 语义向量预加载失败（降级字面召回）: {e}", flush=True)
    app.state.embed_preload = asyncio.create_task(_preload_embed())
    print(f"\n  Echo of Her Server (FastAPI)")
    print(f"  {'─'*30}")
    print(f"  API Docs: http://localhost:{port}/docs")
    print(f"  Memory DB: {DB_PATH}")
    print(f"  Skills loaded: {skill_count}")
    print(f"  {'─'*30}\n")
    yield
    from . import mcp_client
    await mcp_client.close_all()
    await learning_scheduler.stop()
    if emotion_task is not None:
        emotion_task.cancel()
        try:
            await emotion_task
        except asyncio.CancelledError:
            pass


async def _emotion_loop():
    """后台定时：拍照 → 分析情绪 → 通过 WebSocket 推送"""
    import time
    while True:
        await asyncio.sleep(EMOTION_CHECK_INTERVAL)
        try:
            result = emotion.capture_and_analyze()
            if "error" not in result and result.get("mood", "unknown") != "unknown":
                # 推送给所有活跃 session
                for sid in list(ws_manager.connections.keys()):
                    await ws_manager.broadcast(sid, {
                        "type": "emotion",
                        **result,
                    })
        except Exception:
            pass  # 静默失败，下次继续

# ─── FastAPI App ──────────────────────────────────────

def _parse_port():
    # uvicorn src.server:app 时 argv[1] 是 app 路径不是端口
    for arg in sys.argv[1:]:
        try:
            return int(arg)
        except (ValueError, TypeError):
            continue
    return 8080

port = _parse_port()

app = FastAPI(
    title="Echo of Her",
    description="桌面 AI 伴侣 API",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# 静态文件挂载(禁缓存: 前端文件常更新, Electron/Chromium启发式缓存会加载旧JS导致改动不生效)
class NoCacheStaticFiles(StaticFiles):
    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


app.mount("/assets", NoCacheStaticFiles(directory=str(BASE_DIR / "assets")), name="assets")
app.mount("/web", NoCacheStaticFiles(directory=str(BASE_DIR / "web")), name="web")

# ─── Page ─────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def index():
    return FileResponse(str(BASE_DIR / "index.html"), headers={"Cache-Control": "no-cache"})

@app.get("/index.html", response_class=HTMLResponse, include_in_schema=False)
async def index_html():
    return FileResponse(str(BASE_DIR / "index.html"), headers={"Cache-Control": "no-cache"})

# ─── LLM 配置（设置页） ────────────────────────────────

def _mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return key[:2] + "****"
    return f"{key[:4]}****{key[-4:]}"


def _persist_env(updates: dict):
    """把配置写回数据目录的 .env，保留其它行与注释。"""
    env_path = app_config.DATA_DIR / ".env"
    try:
        env_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    remaining = dict(updates)
    out = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                out.append(f"{key}={remaining.pop(key)}")
                continue
        out.append(line)
    for key, value in remaining.items():
        out.append(f"{key}={value}")
    env_path.write_text("\n".join(out) + "\n", encoding="utf-8")


class LLMSettingsRequest(BaseModel):
    backend: Optional[str] = None
    api_key: Optional[str] = None
    ollama_url: Optional[str] = None
    model: Optional[str] = None


@app.get("/api/llm", summary="读取 LLM 配置（Key 脱敏返回）")
async def get_llm_settings():
    return {
        "backend": app_config.LLM_BACKEND,
        "api_key": _mask_key(app_config.DEEPSEEK_API_KEY),
        "ollama_url": app_config.OLLAMA_HOST,
        "model": app_config.OLLAMA_MODEL,
    }


@app.post("/api/llm", summary="保存 LLM 配置并热生效")
async def save_llm_settings(req: LLMSettingsRequest):
    backend = (req.backend or app_config.LLM_BACKEND).strip()
    if backend not in ("deepseek", "ollama"):
        raise HTTPException(400, "backend 仅支持 deepseek / ollama")

    updates = {"LLM_BACKEND": backend}
    if req.api_key is not None:
        key = req.api_key.strip()
        # 脱敏占位符原样提交时视为未修改
        if key and "****" not in key:
            updates["DEEPSEEK_API_KEY"] = key
    if req.ollama_url:
        updates["OLLAMA_HOST"] = req.ollama_url.strip()
    if req.model:
        updates["OLLAMA_MODEL"] = req.model.strip()

    _persist_env(updates)
    for key, value in updates.items():
        os.environ[key] = value
        setattr(app_config, key, value)
    llm.reload_config()
    await llm.reset_session()
    return {"ok": True, "backend": backend}


# ─── 数据迁移（升级用户首次启动询问是否导入旧库） ──────

@app.get("/api/migration/status", summary="检查是否存在可导入的旧数据库")
async def migration_status():
    legacy = app_config.LEGACY_DB_PATH
    if not legacy or not Path(legacy).exists():
        return {"pending": False}
    if db.profile_get("migration_declined") == "1":
        return {"pending": False}
    if db.user_messages_total() > 0:
        return {"pending": False}
    return {
        "pending": True,
        "legacy_path": str(legacy),
        "target_path": str(app_config.DB_PATH),
        "size": Path(legacy).stat().st_size,
    }


@app.post("/api/migration/import", summary="导入旧数据库到当前数据目录")
async def migration_import():
    legacy = app_config.LEGACY_DB_PATH
    if not legacy or not Path(legacy).exists():
        raise HTTPException(404, "没有可导入的旧数据库")
    backup = db.import_database(legacy)
    db.init_db()  # 旧库可能缺少新版本新增的表
    _cleanup_staged_legacy(legacy)
    return {"ok": True, "backup": backup}


def _cleanup_staged_legacy(legacy):
    """导入成功后删除安装器暂存的副本；安装目录里的原始文件不动。"""
    try:
        legacy_path = Path(legacy).resolve()
        staged_dir = (Path(app_config.DATA_DIR) / "legacy").resolve()
        if legacy_path.parent != staged_dir:
            return
        for suffix in ("", "-wal", "-shm"):
            Path(f"{legacy_path}{suffix}").unlink(missing_ok=True)
    except OSError:
        pass


@app.post("/api/migration/decline", summary="不再询问导入旧数据库")
async def migration_decline():
    db.profile_set("migration_declined", "1")
    return {"ok": True}


# ─── TTS ──────────────────────────────────────────────


class TTSStreamRequest(BaseModel):
    text: str
    voice: str = "xiaoxiao"
    mood: str = "neutral"


@app.post("/api/tts", summary="合成语音（在线 mp3 / 离线 wav）")
async def api_tts(req: TTSStreamRequest):
    voice_name = tts.resolve_voice(req.voice)
    try:
        audio, mime = await tts.synthesize_with_format(req.text, voice_name, mood=req.mood)
    except Exception as e:
        logging.warning(f"TTS 合成失败: {e}")
        return Response(content=b"", status_code=503, media_type="text/plain")
    return Response(content=audio, media_type=mime)


@app.post("/api/tts/stream", summary="流式合成语音（SSE）")
async def api_tts_stream(req: TTSStreamRequest):
    voice_name = tts.resolve_voice(req.voice)
    logging.info(f"TTS stream: text=[{req.text[:200]}] voice={req.voice} mood={req.mood}")

    async def generate():
        async for chunk in tts.tts_stream_sentences(req.text, voice_name, mood=req.mood):
            data = json.dumps(chunk, ensure_ascii=False)
            yield f"data: {data}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream; charset=utf-8",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@app.get("/api/voices", summary="获取可用音色列表")
async def api_voices():
    return VOICES

# ─── STT WebSocket ─────────────────────────────────────

# ─── STT (HTTP POST) ──────────
@app.get("/api/stt/hotwords", summary="获取语音识别热词")
async def api_get_hotwords():
    return {"ok": True, "hotwords": stt.load_hotwords(), "default": stt.HOTWORDS}


@app.post("/api/stt/hotwords", summary="更新热词（下次识别立即生效）")
async def api_set_hotwords(req: dict):
    value = stt.save_hotwords((req or {}).get("hotwords", ""))
    return {"ok": True, "hotwords": value}


@app.post("/api/stt")
async def api_stt(request: Request):
    """Receive WAV audio, return transcribed text."""
    try:
        wav_bytes = await request.body()
        if not wav_bytes:
            return JSONResponse({"text": "", "error": "empty body"}, status_code=400)
        text = await stt.transcribe_wav_bytes(wav_bytes)
        if not text:
            # 识别为空时带上音频诊断（时长/峰值/是否关 VAD 重试过），
            # 用来区分"说话太轻被 VAD 丢掉"和"只是底噪"
            return JSONResponse({"text": "", "debug": stt.last_debug()})
        return JSONResponse({"text": text})
    except Exception as e:
        logging.error(f"STT endpoint error: {e}")
        return JSONResponse({"text": "", "error": str(e)}, status_code=500)

# 保留 WebSocket 端点（向后兼容）
@app.websocket("/ws/stt")
async def ws_stt(websocket: WebSocket):
    await websocket.accept()
    logging.info("STT WebSocket connected")
    if stt._loading:
        await websocket.send_text("[MODEL_LOADING]")
    try:
        while True:
            data = await asyncio.wait_for(websocket.receive_bytes(), timeout=300)
            text = await stt.transcribe_pcm_float(data, sample_rate=44100)
            await websocket.send_text(text or "")
    except WebSocketDisconnect:
        logging.info("STT WebSocket disconnected")
    except Exception as e:
        logging.error(f"STT WebSocket error: {e}")

# ─── Session ──────────────────────────────────────────

@app.get("/api/session", summary="获取或创建 session")
async def api_get_session(
    sid: str = Query(...),
    name: str = Query(""),
    avatar: str = Query(""),
):
    session = db.session_get_or_create(sid, name, avatar)
    session["stats"] = db.stats_get(sid)
    return session

# ─── Messages ─────────────────────────────────────────

@app.post("/api/message", summary="保存一条消息")
async def api_post_message(req: MessageReq):
    db.messages_save(req.sid, req.role, req.content)
    # 通知 WebSocket 客户端
    await ws_manager.broadcast(req.sid, {
        "type": "message",
        "role": req.role,
        "content": req.content,
    })
    return {"ok": True}


@app.post("/api/messages", summary="批量保存消息")
async def api_post_messages(req: MessagesReq):
    db.messages_save_batch(req.sid, req.messages)
    return {"ok": True, "count": len(req.messages)}


@app.get("/api/history", summary="加载历史消息")
async def api_get_history(
    sid: str = Query(...),
    since: float = Query(0),
    limit: int = Query(100),
):
    return db.messages_load_history(sid, since, limit)


@app.get("/api/context", summary="获取最近对话上下文")
async def api_get_context(
    sid: str = Query(...),
    limit: int = Query(20),
):
    return db.messages_load_recent(sid, limit)

# ─── Profile ──────────────────────────────────────────

@app.get("/api/profile", summary="读取用户画像")
async def api_get_profile(key: Optional[str] = Query(None)):
    if key:
        return {"key": key, "value": db.profile_get(key)}
    return db.profile_get_all()


@app.post("/api/profile", summary="更新用户画像")
async def api_post_profile(req: ProfileReq):
    db.profile_set(req.key, req.value)
    return {"ok": True}

# ─── Facts ────────────────────────────────────────────

@app.get("/api/facts", summary="加载记忆事实")
async def api_get_facts(
    sid: str = Query(...),
    limit: int = Query(50),
):
    return db.facts_load(sid, limit)


@app.post("/api/facts", summary="保存记忆事实")
async def api_post_facts(req: FactsReq):
    if isinstance(req.facts[0], dict):
        db.facts_save_batch(req.sid, req.facts)
    else:
        for f in req.facts:
            db.facts_save(req.sid, f)
    return {"ok": True, "count": len(req.facts)}


@app.post("/api/facts/delete", summary="删除一条记忆")
async def api_delete_fact(req: FactDeleteReq):
    snapshots.create("before-fact-delete")
    db.facts_delete(req.sid, req.id)
    return {"ok": True}


@app.get("/api/timeline", summary="获取记忆时间线")
async def api_timeline(sid: str = Query(...), limit: int = Query(100)):
    return {"ok": True, "items": db.facts_timeline(sid, limit)}


@app.post("/api/facts/update", summary="编辑一条记忆")
async def api_update_fact(req: FactUpdateReq):
    ok = db.facts_update(
        req.sid, req.id,
        fact=req.fact,
        category=req.category,
        importance=req.importance,
        pinned=req.pinned,
    )
    if not ok:
        raise HTTPException(404, "记忆不存在或没有修改")
    return {"ok": True}


@app.post("/api/facts/forget", summary="让一条记忆淡出")
async def api_forget_fact(req: FactForgetReq):
    ok = db.facts_forget(req.sid, req.id)
    if not ok:
        raise HTTPException(404, "记忆不存在")
    return {"ok": True}


@app.get("/api/facts/stats", summary="记忆统计")
async def api_get_facts_stats(sid: str = Query(...)):
    return db.facts_stats(sid)


@app.get("/api/facts/search", summary="搜索记忆（GET）")
async def api_get_facts_search(
    sid: str = Query(...),
    q: str = Query(...),
):
    return db.facts_search(sid, q)


@app.post("/api/facts/search", summary="搜索记忆（POST）")
async def api_post_facts_search(req: FactSearchReq):
    return db.facts_search(req.sid, req.query)


@app.get("/api/facts/recall", summary="语义召回记忆（带匹配解释）")
async def api_facts_recall(
    sid: str = Query(...),
    q: str = Query(...),
    k: int = Query(8, ge=1, le=30),
):
    items = await asyncio.to_thread(db.facts_semantic_search, sid, q, k)
    considered = await asyncio.to_thread(lambda: len(db.facts_load(sid, limit=1000)))

    # 没有达到门槛时，回一条"最接近"的，解释为什么这次没想起来
    nearest = None
    if items is not None and not items:
        below = await asyncio.to_thread(
            lambda: db.facts_semantic_search(sid, q, 1, -1.0)
        )
        if below:
            nearest = {
                "id": below[0]["id"],
                "fact": below[0]["fact"],
                "cosine": below[0]["match"]["cosine"],
            }

    return {
        "ok": True,
        "semantic": memory_vectors.is_ready(),
        "degraded": items is None,
        "threshold": db.FACTS_MIN_COS,
        "weights": db.FACTS_WEIGHTS,
        "considered": considered,
        "nearest": nearest,
        "items": items or [],
    }


@app.get("/api/facts/strength", summary="记忆强度与衰减曲线")
async def api_facts_strength(
    sid: str = Query(...),
    limit: int = Query(8, ge=1, le=30),
    horizon_days: int = Query(90, ge=7, le=365),
):
    items = await asyncio.to_thread(db.facts_strength, sid, limit, horizon_days)
    return {"ok": True, "items": items}

# ─── 上下文：滚动摘要 + 记忆事实相关性 ─────────────────

def _bigrams(text: str) -> set:
    """中文轻量相关度用二元字组，避免引入分词依赖。"""
    s = re.sub(r"\s+", "", text or "")
    if len(s) > 1:
        return {s[i:i + 2] for i in range(len(s) - 1)}
    return {s} if s else set()


def _facts_for_query(sid: str, query: str, k: int = 8) -> list:
    """语义召回优先；向量后端未就绪时降级为字面匹配。"""
    try:
        from . import memory_vectors
        if memory_vectors.enabled():
            ranked = db.facts_semantic_search(sid, query, limit=k)
            if ranked:
                return ranked
    except Exception as e:
        logging.getLogger(__name__).warning(f"语义召回失败，降级字面匹配: {e}")

    facts = db.facts_load(sid, limit=60)
    if not facts:
        return []
    q = _bigrams(query)
    def score(f):
        overlap = len(_bigrams(f["fact"]) & q) if q else 0
        return overlap * 1.0 + float(f["importance"] or 0.5)
    return sorted(facts, key=score, reverse=True)[:k]


_summary_inflight = set()


async def _roll_summary(sid: str, keep_recent: int = 10, trigger: int = 20):
    """把较早的对话压成摘要（后台执行，不阻塞本轮回复）。"""
    if sid in _summary_inflight:
        return
    _summary_inflight.add(sid)
    try:
        prev, covered = db.summary_get(sid)
        pending = db.messages_pending_summary(sid, covered, keep_recent=keep_recent)
        if len(pending) < trigger:
            return
        pending = pending[-60:]
        lines = [
            ("用户：" if m["role"] == "user" else "她：") + (m["content"] or "")[:200]
            for m in pending
        ]
        msgs = [
            {"role": "system", "content": (
                "你是对话摘要器。把下面的聊天记录压缩成不超过120字的中文摘要，"
                "保留人物、事件、情绪和未完成的话题。只输出摘要正文。"
            )},
            {"role": "user", "content": "\n".join(lines)},
        ]
        text = await llm.run_background(llm.chat_once, msgs, None, 0.3, 220)
        text = (text or "").strip()
        if not text:
            return
        merged = ((prev + " ").strip() + text).strip() if prev else text
        merged = merged[-600:]   # 摘要自身也有上限，避免无限增长
        db.summary_set(sid, merged, pending[-1]["id"])
        logging.info(f"[summary] {sid} 已摘要到 msg {pending[-1]['id']}（{len(pending)} 条）")
    except Exception as e:
        logging.warning(f"[summary] 滚动摘要失败: {e}")
    finally:
        _summary_inflight.discard(sid)


# ─── LLM Chat ────────────────────────────────────────

def _visible_user_text(text: str) -> str:
    """前端把技能结果拼成 [参考资料]…[用户问题]… 发来；入库和展示只保留用户原话。"""
    if not text.startswith("[参考资料]") or "[用户问题]" not in text[:8000]:
        return text
    tail = text.split("[用户问题]", 1)[1]
    for stop in ("\n\n请用你自己的话", "\n\n请结合上面的", "\n\n不要直接复制"):
        if stop in tail:
            tail = tail.split(stop, 1)[0]
            break
    return tail.strip() or text


@app.post("/api/chat", summary="LLM 对话（SSE 流式 + 自动记忆提取）")
async def api_chat(req: ChatReq):
    """
    接收用户消息 → 构建上下文 → 流式返回 LLM 回复 → 后台提取记忆
    前端通过 SSE 接收流式文本。
    """
    # 保存用户消息（确保 session 存在）；内部调用（主动消息/事件提醒）不写入历史
    db.session_get_or_create(req.sid)
    if not req.internal:
        db.messages_save(req.sid, "user", _visible_user_text(req.message))

    turn_id = uuid.uuid4().hex[:12]
    _t0 = time.monotonic()
    global _last_chat_ts
    _last_chat_ts = time.time()
    print(f"[T] {turn_id} start", flush=True)

    # M4：用户开口了，先把上一轮"他要建议还是陪伴"的预测与实际对照落库
    if not req.internal:
        resolve_need_prediction(req.sid, req.message, turn_id)

    # 构建系统提示
    system_prompt = req.system_prompt or (
        "你是一个温柔但有自己的想法的女孩，说话像微信聊天不像写作文。"
        "用语气词自然（'嘛''呀''呢'），不是每句都加。回复长度跟着对方走。"
        "难过的时候陪着就好不用说大道理，开心的时候一起开心就好。"
        "用中文回复。"
    )

    # 补充记忆事实（按与本句的相关度挑选，而不是固定取最重要的 8 条）
    _m_facts = ""
    facts = []
    if "你记得" not in system_prompt:
        facts = await asyncio.to_thread(_facts_for_query, req.sid, req.message, 8)
        if facts:
            fact_text = "；".join(f["fact"] for f in facts)
            _m_facts = f"\n\n你记得：{fact_text}。"
            system_prompt += _m_facts

    # 注入更早对话的滚动摘要（长程连贯，替代被截断的历史）
    _m_summary = ""
    try:
        _sum_text, _ = db.summary_get(req.sid)
        if _sum_text:
            _m_summary = f"\n\n### 更早的对话（摘要）\n{_sum_text}"
            system_prompt += _m_summary
    except Exception as e:
        logging.warning(f"读取会话摘要失败: {e}")

    # 注入用户偏好（让她的回答风格越来越贴合用户）
    pref_learner = get_preference_learner()
    pref_prompt = pref_learner.get_preference_prompt()
    _m_pref = ""
    if pref_prompt:
        _m_pref = f"\n\n{pref_prompt}"
        system_prompt += _m_pref

    # 注入人格成长描述（让她随相处慢慢变化）
    intimacy = db.intimacy_get(req.sid)
    persona_engine = get_persona_growth_engine()
    persona_prompt = persona_engine.get_persona_prompt(intimacy)
    _m_growth = ""
    if persona_prompt:
        _m_growth = f"\n\n{persona_prompt}"
        system_prompt += _m_growth

    # M5：把记忆/人格/能力边界作为可追溯依据注入，让她在该拒绝时有据可说
    _m_stance = ""
    _stance_evidence = []
    try:
        _stance, _stance_evidence = build_stance_block(req.sid, req.message)
        if _stance:
            _m_stance = f"\n\n{_stance}"
            system_prompt += _m_stance
    except Exception as e:
        logging.warning(f"拒答依据注入失败（已忽略）: {e}")

    # D：注入能力清单，让她先说自己能帮到哪一步，而不是一句「帮不上」结束
    try:
        from .capability import build_capability_block
        _cap_block = build_capability_block(req.sid)
        if _cap_block:
            system_prompt += f"\n\n{_cap_block}"
    except Exception as e:
        logging.warning(f"能力清单注入失败（已忽略）: {e}")

    # 技能路由：判断这轮要不要真的动手（默认不动；不确信、失败、超时都静默降级）
    _m_skill = ""
    _routed = None
    if not req.internal:
        try:
            # 上一轮技能结果若被用户否定或重问，先记失败，再处理本轮
            mark_rejection(req.sid, req.message)
            mark_reask(req.sid, req.message)
            # P4.3 复合任务聊天入口：明确的"查资料+整理成文"优先生成编排草案（L2 待审），
            # 而不是只跑单技能 researcher；批准≠执行，草案需用户在学习设置页确认
            from .skills.skill_orchestrator import create_draft, suggest_for_message
            _spec = suggest_for_message(req.message)
            _draft = create_draft(req.sid, _spec) if _spec else {"ok": False}
            if _draft.get("ok"):
                system_prompt += (
                    f"\n\n系统提示：用户这条消息是「查资料并整理成文」的复合任务。"
                    f"已生成两步方案（researcher 查资料 → writer 整理成文）并放入待审队列"
                    f"（编号 {_draft['id']}），需用户在学习设置页批准后才会执行。"
                    f"请用一两句话告诉他方案已备好、等他批准，不要假装已经完成。"
                )
            else:
                _routed = await route_and_run(req.sid, req.message, turn_id=turn_id)
                if _routed:
                    _m_skill = _routed["injection"]
                    system_prompt += _m_skill
        except Exception as e:
            logging.warning(f"技能路由失败（已忽略）: {e}")

    print(f"[T] {turn_id} router_done {time.monotonic() - _t0:.2f}s", flush=True)

    # 三路情绪融合 → tone_hint 注入（让她的回复贴合他此刻的情绪背景）
    _m_emotion = ""
    try:
        if req.emotion is not None:
            _fused = emotion_fusion.fuse(**req.emotion.model_dump())
            _hint = _fused.get("tone_hint") or ""
        else:
            _hint = emotion_fusion.get_tone_hint(max_age=600)
        if _hint:
            _m_emotion = f"\n\n### 此刻的情绪氛围\n{_hint}"
            system_prompt += _m_emotion
    except Exception as e:
        logging.debug(f"[emotion] 融合失败（已忽略）: {e}")

    # 思考留痕与 prompt 指标：内部调用不算一轮对话，避免污染观测数据
    if not req.internal:
        try:
            if _routed:
                meta = _routed.get("meta") or {}
                db.thought_trace_add(
                    req.sid, turn_id, 2, "act",
                    content=f"调用 {meta.get('skill')}（置信度 {meta.get('confidence')}）",
                    ref=meta.get("skill", ""),
                )
                db.thought_trace_add(
                    req.sid, turn_id, 3, "observe",
                    content=f"素材 {meta.get('result_len', 0)} 字",
                    latency_ms=meta.get("elapsed_ms"),
                )
            else:
                db.thought_trace_add(req.sid, turn_id, 2, "act", content="不动手（直接对话）")
        except Exception as e:
            logging.debug(f"[trace] act 留痕失败: {e}")

        # Step 0 基线：记录 chat 层 prompt 分层长度（纯观测）
        db.prompt_metrics_save(req.sid, "chat", {
            "frontend": len(req.system_prompt or "") or (
                len(system_prompt) - len(_m_facts) - len(_m_summary) - len(_m_pref)
                - len(_m_growth) - len(_m_stance) - len(_m_skill) - len(_m_emotion)
            ),
            "facts": len(_m_facts),
            "summary": len(_m_summary),
            "preference": len(_m_pref),
            "growth": len(_m_growth),
            "stance": len(_m_stance),
            "skill": len(_m_skill),
            "emotion": len(_m_emotion),
        }, len(system_prompt))

    # 后台滚动摘要（积攒够一批才真正调用 LLM）
    asyncio.create_task(_roll_summary(req.sid))

    history = db.messages_load_recent(req.sid, limit=10)
    messages = [{"role": "system", "content": system_prompt}]
    for msg in history:
        if msg["role"] in ("user", "assistant"):
            content = msg["content"].strip()
            # 跳过空内容、错误信息、以及被误存的格式化对话摘要
            if not content:
                continue
            if content.startswith("[DeepSeek 错误]") or content.startswith("[Ollama 错误]"):
                continue
            # 跳过前端拼接的技能参考资料（[参考资料]...[用户问题]...）——这类是运行时提示，不是用户说的话
            if content.startswith("[参考资料]") and "[用户问题]" in content[:500]:
                continue
            # 检测 "用户: xxx\n她: xxx" 格式的对话摘要（至少包含两种角色标签）
            role_labels = re.findall(r'^(?:用户|她|对方|你|我|他)\s*[:：]', content, re.MULTILINE)
            if role_labels and len(set(role_labels)) >= 2 and '\n' in content:
                continue
            messages.append({"role": msg["role"], "content": content})

    # 内部调用不落库用户消息，这里临时补进上下文后再发给模型
    if req.internal:
        messages.append({"role": "user", "content": req.message})

    # 能力路由成功时，把资料追加到本轮用户消息末尾：模型对最后一条用户消息最敏感，
    # 只放在 system 里容易被前几轮的"查不了"惯性带偏
    if _routed and (_routed.get("skill") or "").startswith("capability:"):
        from .reply_repair import inject_capability_reference
        inject_capability_reference(messages, _routed.get("output") or "")

    # 思考留痕：think（存上下文快照，供重放干预；内部调用跳过）
    if not req.internal:
        try:
            db.thought_trace_add(
                req.sid, turn_id, 1, "think",
                content=(
                    f"事实 {len(facts)} 条 / 摘要 {'有' if _m_summary else '无'} / "
                    f"偏好 {'有' if _m_pref else '无'} / 人格 {'有' if _m_growth else '无'}"
                ),
                ref=",".join(str(f.get("id")) for f in facts[:8]),
                snapshot=json.dumps(messages, ensure_ascii=False),
            )
        except Exception as e:
            logging.debug(f"[trace] think 留痕失败: {e}")

    print(f"[T] {turn_id} stream_start {time.monotonic() - _t0:.2f}s", flush=True)

    # 普通闲聊保持默认输出预算；任务型回复放宽，避免代码/来源说明被截断。
    reply_max_tokens = 1024 if _routed else 512

    async def generate():
        full_reply = ""
        # researcher 回复只允许引用本轮真实检索到的来源，伪造链接在流式阶段就被拦下
        guard = None
        if _routed and _routed.get("skill") == "researcher":
            # 用户自己贴过的链接也允许复述，不能当成伪造来源
            guard = build_source_guard(
                _routed.get("data"), f"{_routed.get('output', '')}\n{req.message}",
            )

        async for chunk in llm.chat_stream(
            messages, temperature=CHAT_TEMPERATURE, max_tokens=reply_max_tokens
        ):
            if guard:
                chunk = guard.feed(chunk)
            if not chunk:
                continue
            if not full_reply:
                print(f"[T] {turn_id} first_chunk {time.monotonic() - _t0:.2f}s", flush=True)
            full_reply += chunk
            data = json.dumps({"type": "text", "content": chunk}, ensure_ascii=False)
            yield f"data: {data}\n\n"

        if guard:
            tail = guard.flush()
            if tail:
                full_reply += tail
                data = json.dumps({"type": "text", "content": tail}, ensure_ascii=False)
                yield f"data: {data}\n\n"

        # 保存 assistant 回复（过滤错误信息、空内容、尾部空 JSON 数组）
        clean_reply = re.sub(r'\n\n\[\s*\]', '', full_reply).strip()
        clean_reply = re.sub(r'\[DeepSeek\s*错误\][^\n]*', '', clean_reply).strip()
        clean_reply = re.sub(r'\[Ollama\s*错误\][^\n]*', '', clean_reply).strip()

        # 必要交付物补救：模型转述时若把代码/来源删掉，从技能结果里补回
        repair = ""
        if _routed:
            try:
                repair = repair_final_reply(
                    _routed["skill"], req.message, _routed["output"], clean_reply,
                    _routed.get("data", {}),
                )
            except Exception as e:
                logging.debug(f"[reply-repair] 补救失败（已忽略）: {e}")
        if repair:
            clean_reply = f"{clean_reply}\n\n{repair}".strip()
            data = json.dumps({"type": "text", "content": f"\n\n{repair}"}, ensure_ascii=False)
            yield f"data: {data}\n\n"

        # 如果清理后为空或太短，不保存
        if clean_reply and len(clean_reply) > 1:
            db.messages_save(req.sid, "assistant", clean_reply)
            if not req.internal:
                try:
                    db.thought_trace_add(req.sid, turn_id, 4, "reply", content=clean_reply)
                except Exception as e:
                    logging.debug(f"[trace] reply 留痕失败: {e}")
                # M5：拒绝用户请求时留样本（依据已随 prompt 注入），供人工评审
                capture_refusal(
                    req.sid, req.message, clean_reply,
                    _routed["skill"] if _routed else "", _stance_evidence,
                    [f.get("fact", "") for f in facts],
                )
                # D：能力型拒绝 → 生成一条能力申请，等用户批准后再补知识/接数据源
                try:
                    from .capability import capture_request
                    capture_request(
                        req.sid, req.message, clean_reply,
                        _routed["skill"] if _routed else "",
                    )
                except Exception as e:
                    logging.debug(f"[capability] 申请识别失败（已忽略）: {e}")
                # M4：这一轮结束，预测他下一句更需要建议还是陪伴（纯观测）
                predict_next_need(req.sid, turn_id)

        # 通知学习调度器：一轮对话完成（静默 5 分钟后触发增量提炼）
        if not req.internal:
            get_learning_scheduler().notify_turn(req.sid)
        print(f"[T] {turn_id} done {time.monotonic() - _t0:.2f}s", flush=True)

        if not req.internal:
            # 后台提取记忆（非阻塞，fire-and-forget）
            asyncio.create_task(_extract_and_save_facts(req.sid, req.message, full_reply))

            # 技能结果在回复完成后异步判分；不增加前台首字延迟
            if _routed:
                asyncio.create_task(_check_and_trace(
                    req.sid, turn_id, req.message,
                    _routed["skill"], _routed["output"], clean_reply,
                ))

            # 后台学习用户偏好（非阻塞）
            asyncio.create_task(_learn_preferences(req.sid, req.message, full_reply))

            # P4：她若有备好的主动提问（知识空白），顺势在回复后发问
            try:
                proactive_q = get_learning_scheduler().pop_proactive_question(req.sid)
            except Exception:
                proactive_q = None
            if proactive_q:
                ask_chunk = f"\n\n{proactive_q}"
                yield f"data: {json.dumps({'type': 'text', 'content': ask_chunk}, ensure_ascii=False)}\n\n"
                db.messages_save(req.sid, "assistant", proactive_q)

        yield "data: [DONE]\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream; charset=utf-8",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


# ═══════════════════════════════════════════════════════
#  技能系统 API
# ═══════════════════════════════════════════════════════

class SkillExecuteReq(BaseModel):
    sid: str
    skill_name: str
    params: dict = {}


class SkillPlanReq(BaseModel):
    sid: str
    user_input: str


class SkillRunReq(BaseModel):
    sid: str
    user_input: str


@app.get("/api/skills", summary="获取所有可用技能列表")
async def api_list_skills():
    """获取她目前掌握的所有技能"""
    skills = skill_manager.list_skills()
    # 为每个技能附加进化信息
    for s in skills:
        try:
            skill_obj = skill_manager.get_skill(s["name"])
            if skill_obj:
                stage = skill_obj.get_current_stage()
                s["current_stage"] = stage.to_dict() if stage else None
                s["evolution_path"] = [st.to_dict() for st in skill_obj.get_evolution_path()]
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(f"技能进化信息获取失败 {s.get('name')}: {e}")
    return {
        "ok": True,
        "count": len(skills),
        "skills": skills,
    }


@app.post("/api/skills/reload", summary="重新扫描技能目录")
async def api_reload_skills():
    """重新扫描技能目录：新增或覆盖同名技能，单个文件失败不影响其他文件。"""
    result = await skill_manager.reload_skills()
    return {"ok": True, **result, "count": len(skill_manager.list_skills())}


@app.post("/api/skills/execute", summary="执行指定技能（统一工具层入口）")
async def api_execute_skill(req: SkillExecuteReq):
    """直接调用指定技能；校验、超时、权限与审计统一由 tool_registry 负责。"""
    from .tool_registry import invoke
    out = await invoke(req.skill_name, req.params, sid=req.sid, source="api")
    result = out.get("_result")
    return {
        "ok": out.get("ok", False),
        "skill": req.skill_name,
        "result": result.to_dict() if result is not None else {
            "success": False,
            "output": "",
            "data": {},
            "confidence": 0.0,
            "error": out.get("error", ""),
            "duration": out.get("elapsed_ms", 0) / 1000,
        },
        "error_kind": out.get("error_kind", ""),
    }


@app.post("/api/skills/plan", summary="生成任务执行计划")
async def api_plan_task(req: SkillPlanReq):
    """分析用户需求，生成技能调用计划（不执行）"""
    planner: TaskPlanner = app.state.task_planner
    ctx = SkillContext(
        user_input=req.user_input,
        session_id=req.sid,
    )
    plan = await planner.plan(req.user_input, ctx)
    return {
        "ok": True,
        "plan": plan.to_dict(),
    }


@app.post("/api/skills/run", summary="完整执行：规划 + 执行 + 返回结果")
async def api_run_skill_task(req: SkillRunReq):
    """
    完整的技能任务执行流程：
    1. 分析用户需求
    2. 生成执行计划
    3. 按计划执行所有技能
    4. 返回最终结果
    """
    planner: TaskPlanner = app.state.task_planner
    executor: SkillExecutor = app.state.skill_executor

    ctx = SkillContext(
        user_input=req.user_input,
        session_id=req.sid,
    )

    # 第一步：规划
    plan = await planner.plan(req.user_input, ctx)

    if not plan.nodes:
        # 不需要技能，直接返回
        return {
            "ok": True,
            "need_skill": False,
            "plan": plan.to_dict(),
            "message": "这个问题我可以直接回答～",
        }

    # 第二步：执行
    state = await executor.execute(plan, ctx)

    # 第三步：整理结果
    final_result = None
    if state.completed_nodes:
        # 取最后一个完成的节点的结果作为最终结果
        last_node_id = list(state.completed_nodes)[-1]
        final_result = state.results.get(last_node_id)

    # 收集所有技能的成长信息
    growth_info = {}
    for node_id, result in state.results.items():
        if hasattr(result, 'growth') and result.growth:
            growth_info[node_id] = result.growth

    return {
        "ok": state.status == "completed",
        "need_skill": True,
        "plan": plan.to_dict(),
        "execution": state.to_dict(),
        "final_result": final_result.to_dict() if final_result else None,
        "growth": growth_info,
    }


# ═══ 统一工具层（注册 / 健康度 / 单一调用入口） ═══

@app.get("/api/tools", summary="工具清单：参数 schema、超时、风险、健康度")
async def api_tools():
    from .tool_registry import list_tools
    return {"ok": True, "tools": list_tools()}


class ToolInvokeReq(BaseModel):
    params: dict = {}
    sid: str = "default"


@app.post("/api/tools/{name}/invoke", summary="统一工具调用（校验→权限→超时→审计）")
async def api_tool_invoke(name: str, req: ToolInvokeReq):
    from .tool_registry import invoke
    return await invoke(name, req.params, sid=req.sid, source="api")


class ToolToggleReq(BaseModel):
    enabled: bool


@app.post("/api/tools/{name}/enabled", summary="启用/停用工具")
async def api_tool_enabled(name: str, req: ToolToggleReq):
    from .tool_registry import get_tool, set_enabled
    if not set_enabled(name, req.enabled):
        raise HTTPException(status_code=404, detail="tool not found")
    return {"ok": True, "tool": get_tool(name)}


# ═══ 导出文件（任务闭环的落盘产物） ═══

class OpenFileReq(BaseModel):
    path: str
    mode: str = "file"  # file: 打开文件；folder: 打开所在文件夹


@app.post("/api/files/open", summary="打开导出的文件或所在文件夹（仅限导出目录）")
async def api_open_file(req: OpenFileReq):
    """只允许操作导出目录内的文件，避免借本地接口打开任意路径。"""
    from .skills.skills.exporter import export_dir

    root = export_dir().resolve()
    try:
        target = Path(req.path).expanduser().resolve()
    except OSError:
        raise HTTPException(status_code=400, detail="路径无效")

    if target != root and root not in target.parents:
        raise HTTPException(status_code=403, detail="只允许打开导出目录内的文件")
    if not target.exists():
        raise HTTPException(status_code=404, detail="文件不存在")

    try:
        if req.mode == "folder":
            folder = target if target.is_dir() else target.parent
            if sys.platform.startswith("win"):
                subprocess.Popen(["explorer", str(folder)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(folder)])
            else:
                subprocess.Popen(["xdg-open", str(folder)])
        else:
            if target.is_dir():
                raise HTTPException(status_code=400, detail="目标不是文件")
            if sys.platform.startswith("win"):
                os.startfile(str(target))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(target)])
            else:
                subprocess.Popen(["xdg-open", str(target)])
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"打开失败：{e}")

    return {"ok": True, "path": str(target)}


# ═══ MCP 外部工具服务器（stdio） ═══

class McpServerReq(BaseModel):
    name: str
    command: str
    args: list[str] = []
    env: dict[str, str] = {}


@app.get("/api/mcp/servers", summary="已安装的 MCP 服务器与发现到的工具")
async def api_mcp_servers():
    from . import mcp_client
    return {"ok": True, "servers": mcp_client.list_servers()}


@app.post("/api/mcp/servers", summary="安装 MCP 服务器（先连接成功再落库）")
async def api_mcp_add(req: McpServerReq):
    from . import mcp_client
    try:
        row = await mcp_client.add_server(req.name, req.command, req.args, req.env)
    except mcp_client.McpError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "server": row}


@app.post("/api/mcp/servers/{name}/enabled", summary="启用/停用 MCP 服务器")
async def api_mcp_enabled(name: str, req: ToolToggleReq):
    from . import mcp_client
    if not await mcp_client.set_enabled(name, req.enabled):
        raise HTTPException(status_code=404, detail="server not found")
    return {"ok": True, "enabled": req.enabled}


@app.post("/api/mcp/servers/{name}/refresh", summary="重新连接并刷新工具清单")
async def api_mcp_refresh(name: str):
    from . import mcp_client
    try:
        row = await mcp_client.refresh(name)
    except mcp_client.McpError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "server": row}


@app.delete("/api/mcp/servers/{name}", summary="卸载 MCP 服务器")
async def api_mcp_delete(name: str):
    from . import mcp_client
    if not await mcp_client.remove_server(name):
        raise HTTPException(status_code=404, detail="server not found")
    return {"ok": True}


class McpAliasReq(BaseModel):
    aliases: list[str] = []
    base_dir: str = ""


@app.get("/api/mcp/aliases", summary="MCP 工具别名")
async def api_mcp_aliases():
    from . import mcp_client
    return {"ok": True, "aliases": mcp_client.tool_aliases()}


@app.post("/api/mcp/tools/{name}/alias", summary="设置工具别名与路径基准目录")
async def api_mcp_tool_alias(name: str, req: McpAliasReq):
    from pathlib import Path
    from . import db, mcp_client
    from .tool_registry import get_tool
    if not get_tool(name):
        raise HTTPException(status_code=404, detail="tool not found")
    aliases = [a.strip()[:20] for a in req.aliases if a.strip()][:10]
    base = (req.base_dir or "").strip()
    if base:
        path = Path(base)
        if not path.is_dir():
            raise HTTPException(status_code=400, detail="base_dir 不存在或不是目录")
        base = str(path.resolve())
    db.mcp_alias_upsert(name, aliases, base)
    return {"ok": True, "tool": name, "aliases": aliases, "base_dir": base}


@app.delete("/api/mcp/tools/{name}/alias", summary="删除工具别名")
async def api_mcp_tool_alias_delete(name: str):
    from . import db
    return {"ok": True, "deleted": db.mcp_alias_delete(name)}


# ═══ 技能成长 API ═══

@app.get("/api/skills/growth", summary="获取所有技能的成长概况")
async def api_skill_growth_overview():
    """获取技能成长系统总览"""
    from .skills.skill_growth import get_growth_engine
    engine = get_growth_engine()
    await engine.load()

    # 每个技能的等级信息
    levels = {}
    for s in skill_manager.list_skills():
        name = s.get("name", "")
        if name:
            level = engine.get_level(name)
            levels[name] = level.to_dict()

    return {
        "ok": True,
        "summary": engine.get_summary(),
        "levels": levels,
    }


@app.get("/api/skills/growth/{skill_name}", summary="获取指定技能的成长详情")
async def api_skill_growth_detail(skill_name: str, limit: int = 20):
    """获取单个技能的成长详情，包括等级、历史记录"""
    from .skills.skill_growth import get_growth_engine
    engine = get_growth_engine()
    await engine.load()

    skill = skill_manager.get_skill(skill_name)
    if not skill:
        return {"ok": False, "error": f"技能不存在: {skill_name}"}

    level = engine.get_level(skill_name)
    history = engine.get_history(skill_name, limit=limit)

    return {
        "ok": True,
        "skill": {
            "name": skill.name,
            "display_name": skill.display_name,
            "icon": skill.icon,
        },
        "level": level.to_dict(),
        "history": [r.to_dict() for r in history],
    }


# ═══════════════════════════════════════════════════════
#  用户偏好 API
# ═══════════════════════════════════════════════════════

@app.get("/api/preferences", summary="获取用户偏好画像")
async def api_get_preferences():
    """获取用户的5维偏好画像和学习历史"""
    pref_learner = get_preference_learner()
    return {
        "ok": True,
        "preferences": pref_learner.get_summary(),
        "history": pref_learner.get_history(limit=20),
    }


@app.post("/api/preferences/reset", summary="重置用户偏好")
async def api_reset_preferences():
    """重置所有偏好为默认值"""
    from .preference_learner import PREFERENCE_DIMENSIONS
    pref_learner = get_preference_learner()
    for dim, info in PREFERENCE_DIMENSIONS.items():
        pref_learner._preferences[dim] = info["default"]
    pref_learner._save()
    pref_learner._history = []
    pref_learner._save_history()
    return {"ok": True, "preferences": pref_learner.get_summary()}


# ═══════════════════════════════════════════════════════
#  人格成长 API
# ═══════════════════════════════════════════════════════

@app.get("/api/persona-growth", summary="获取她的人格成长状态")
async def api_persona_growth(sid: str = ""):
    """获取她的人格成长状态，包括关系阶段和6个成长维度"""
    intimacy = db.intimacy_get(sid) if sid else 0
    engine = get_persona_growth_engine()
    return {
        "ok": True,
        "intimacy": intimacy,
        **engine.get_summary(intimacy),
    }


async def _extract_and_save_facts(sid: str, user_msg: str, assistant_msg: str):
    """后台任务：从对话中提取记忆并保存"""
    try:
        # extract_facts 是 urllib 同步调用，必须丢到后台单线程队列：
        # 既不能阻塞事件循环，也不能和前台合成并发抢 DeepSeek
        facts = await llm.run_background(llm.extract_facts, user_msg, assistant_msg)
        if facts:
            db.facts_save_batch(sid, facts, source_excerpt=user_msg[:300])
    except Exception:
        pass  # 提取失败不影响对话


async def _check_and_trace(sid: str, turn_id: str, user_msg: str,
                           skill_name: str, reference: str, reply: str):
    """后台 Check：LLM 判分 + 硬校验；低分轨迹进入失败样本池。"""
    started = time.monotonic()
    hard_issues = []
    if not reply.strip():
        hard_issues.append("最终回复为空")
    if re.search(r"\[(?:DeepSeek|Ollama)\s*错误\]|所有后端都暂时不可用", reply):
        hard_issues.append("最终回复包含后端错误")
    reference_citations = set(re.findall(r"\[(\d+)\]", reference))
    reply_citations = set(re.findall(r"\[(\d+)\]", reply))
    unknown_citations = sorted(reply_citations - reference_citations, key=int)
    if unknown_citations:
        hard_issues.append("引用编号无来源：" + ",".join(unknown_citations))

    try:
        verdict = await llm.run_background(
            llm.judge_reply, user_msg, skill_name, reference, reply
        )
    except Exception as e:
        # 判分不可用不等于结果低分；保留硬校验和错误类型，等待下次重放。
        try:
            db.thought_trace_add(
                sid, turn_id, 5, "check",
                content=json.dumps({
                    "status": "unavailable",
                    "error": e.__class__.__name__,
                    "hard_issues": hard_issues,
                }, ensure_ascii=False),
                ref=skill_name,
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        except Exception as trace_error:
            logging.debug(f"[trace] check 异常留痕失败: {trace_error}")
        logging.info(f"[check] {turn_id} 判分不可用（{e.__class__.__name__}）")
        return

    score = verdict["score"]
    issues = hard_issues + [i for i in verdict["issues"] if i not in hard_issues]
    passed = not hard_issues and verdict["passed"] and score >= 0.6
    latency_ms = int((time.monotonic() - started) * 1000)
    content = json.dumps({
        "status": "pass" if passed else "low",
        "passed": passed,
        "issues": issues,
        "feedback": verdict["feedback"],
    }, ensure_ascii=False)
    try:
        db.thought_trace_add(
            sid, turn_id, 5, "check", content=content,
            ref=skill_name, score=score, latency_ms=latency_ms,
        )
    except Exception as e:
        logging.debug(f"[trace] check 留痕失败: {e}")

    # P2 采纳追踪：给本轮注入过的 tip 补写结果事件（同轮幂等）
    try:
        db.tip_events_save_outcome(turn_id, score, "pass" if passed else "low")
    except Exception as e:
        logging.debug(f"[tip] 结果事件写入失败: {e}")

    if not passed:
        try:
            db.review_queue_add(sid, "low_score_trace", {
                "turn_id": turn_id,
                "skill": skill_name,
                "score": score,
                "issues": issues,
                "feedback": verdict["feedback"],
                "user_msg": user_msg[:1000],
                "reference": reference[:2000],
                "reply": reply[:4000],
            })
        except Exception as e:
            logging.warning(f"[check] 低分样本入库失败: {e}")
    logging.info(
        f"[check] {turn_id} {skill_name} score={score:.2f} "
        f"passed={passed} latency={latency_ms}ms"
    )


async def _learn_preferences(sid: str, user_msg: str, assistant_msg: str):
    """后台任务：从用户消息中学习偏好 + 人格成长"""
    try:
        pref_learner = get_preference_learner()
        # 1. 从明确的反馈词学习（信号强，调整大）
        pref_learner.adjust_from_message(user_msg, assistant_msg)
        # 2. 从说话风格推断（信号弱，微调）
        pref_learner.adjust_from_style_match(user_msg)
        # 3. 人格成长微调
        intimacy = db.intimacy_get(sid)
        persona_engine = get_persona_growth_engine()
        persona_engine.adjust_from_message(user_msg, intimacy)
    except Exception:
        pass  # 学习失败不影响对话

class ExtractFactsReq(BaseModel):
    sid: str
    user_msg: str
    ai_reply: str


@app.post("/api/extract-facts", summary="从对话中提取记忆（不保存对话记录）")
async def api_extract_facts(req: ExtractFactsReq):
    """专用记忆提取接口，不会污染 messages 表"""
    facts = await llm.run_background(llm.extract_facts, req.user_msg, req.ai_reply)
    if facts:
        db.facts_save_batch(req.sid, facts)
    return {"ok": True, "facts": facts}


# ─── Emotion ──────────────────────────────────────────

@app.get("/api/emotion", summary="获取最新情绪状态")
async def api_get_emotion():
    return emotion.get_latest_emotion()


@app.post("/api/emotion/fuse", summary="三路情绪融合（文本/语音/摄像头）")
async def api_emotion_fuse(req: EmotionFuseReq):
    return emotion_fusion.fuse(**req.model_dump())


@app.get("/api/emotion/fused", summary="读取最近一次融合结果")
async def api_emotion_fused():
    return emotion_fusion.get_fused()


@app.get("/api/capture", summary="拍照并分析情绪")
async def api_capture(prompt: Optional[str] = Query(None)):
    return emotion.capture_and_analyze(prompt)

# ─── LLM Backend Info ─────────────────────────────────

@app.get("/api/llm", summary="获取当前 LLM 后端信息")
async def api_llm_info():
    return llm.get_backend_info()

# ─── WebSocket ────────────────────────────────────────

@app.websocket("/ws/{sid}")
async def websocket_endpoint(sid: str, ws: WebSocket):
    """实时双向通信：消息推送 + 事件通知"""
    await ws_manager.connect(sid, ws)
    try:
        while True:
            data = await ws.receive_json()
            msg_type = data.get("type", "")

            if msg_type == "ping":
                await ws.send_json({"type": "pong"})
            elif msg_type == "message":
                db.messages_save(sid, data["role"], data["content"])
                await ws_manager.broadcast(sid, {
                    "type": "message",
                    "role": data["role"],
                    "content": data["content"],
                })
    except WebSocketDisconnect:
        ws_manager.disconnect(sid, ws)

# ─── Chat Record Import & Persona Extraction ─────────

@app.post("/api/import/parse", summary="解析聊天记录文件（不提取）")
async def api_import_parse(req: ImportChatReq):
    """第一步：解析聊天记录文件，返回风格统计和消息样本"""
    try:
        result = chat_parser.parse_file(req.file_path, req.target_name, req.fmt)
        # 存一份到临时缓存（前端确认后再提取）
        return {"ok": True, "data": {
            "target_name": result.get("target_name"),
            "format": result.get("format"),
            "total_messages": result.get("total_messages"),
            "target_messages": result.get("target_messages"),
            "date_span": result.get("date_span", ""),
            "style_analysis": result.get("style_analysis"),
            "sample_count": len(result.get("sample_messages", [])),
        }}
    except FileNotFoundError as e:
        return JSONResponse(status_code=404, content={"ok": False, "error": str(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"ok": False, "error": str(e)})


@app.post("/api/import/extract", summary="解析 + LLM 提取关系记忆和人格")
async def api_import_extract(req: ImportChatReq):
    """完整流程：解析文件 → 提取关系记忆 → 提取人格 → 保存到数据库"""
    try:
        # 1. 解析聊天记录
        parse_result = chat_parser.parse_file(req.file_path, req.target_name, req.fmt)

        if parse_result.get("total_messages", 0) == 0:
            return JSONResponse(status_code=400, content={
                "ok": False, "error": "聊天记录为空或格式无法识别"
            })

        # 2. 提取关系记忆
        memories = persona_extractor.extract_relationship_memory(parse_result)
        if memories:
            db.relmem_save_batch(req.sid, memories)

        # 3. 提取人格
        persona = persona_extractor.extract_persona(parse_result)
        if persona:
            db.persona_upsert(req.sid, persona)

        # 4. 返回结果
        return {"ok": True, "data": {
            "persona": db.persona_get(req.sid),
            "memories_count": len(memories),
            "memories_preview": memories[:10],
            "style_analysis": parse_result.get("style_analysis"),
            "total_messages": parse_result.get("total_messages"),
            "target_messages": parse_result.get("target_messages"),
        }}
    except FileNotFoundError as e:
        return JSONResponse(status_code=404, content={"ok": False, "error": str(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"ok": False, "error": str(e)})


@app.get("/api/persona", summary="获取人格档案")
async def api_get_persona(sid: str = Query(...)):
    persona = db.persona_get(sid)
    if not persona:
        return {"ok": True, "persona": None}
    return {"ok": True, "persona": persona}


@app.post("/api/persona", summary="更新人格档案")
async def api_update_persona(req: dict):
    # 预期: {"sid": str, "persona": {...}}
    sid = req.get("sid", "")
    persona_data = req.get("persona", {})
    if not sid:
        return JSONResponse(status_code=400, content={"ok": False, "error": "缺少 sid"})
    snapshots.create("before-persona-update")
    result = db.persona_upsert(sid, persona_data)
    return {"ok": True, "persona": result}


@app.delete("/api/persona", summary="删除人格档案")
async def api_delete_persona(sid: str = Query(...)):
    snapshots.create("before-persona-delete")
    db.persona_delete(sid)
    return {"ok": True}


@app.get("/api/relationship", summary="获取关系记忆")
async def api_get_relationship(
    sid: str = Query(...),
    category: str = Query(None),
    limit: int = Query(50),
):
    memories = db.relmem_load(sid, category, limit)
    stats = db.relmem_stats(sid)
    msg_stats = db.stats_get(sid)
    msg_count = msg_stats.get("total_messages", 0)

    # 亲密度: 从数据库读取（与 pet.html 的 localStorage 系统同步）
    intimacy = db.intimacy_get(sid)

    # 关系阶段: 与 pet.html INTIMACY_LEVELS 对齐
    levels = [
        (0, "初识"), (20, "熟悉"), (60, "朋友"), (120, "好友"),
        (200, "亲密"), (320, "知心"), (480, "默契"), (700, "羁绊"),
        (1000, "守护"), (1500, "永恒"),
    ]
    stage = "初识"
    for threshold, name in levels:
        if intimacy >= threshold:
            stage = name

    return {
        "ok": True,
        "memories": memories,
        "stats": stats,
        "stage": stage,
        "intimacy": intimacy,
        "message_count": msg_count,
    }


@app.post("/api/intimacy", summary="增加亲密度")
async def api_add_intimacy(req: dict):
    sid = req.get("sid", "")
    delta = int(req.get("delta", 1))
    reason = req.get("reason", "")
    new_total = db.intimacy_add(sid, delta, reason)
    return {"ok": True, "intimacy": new_total}


# ─── 天气接口 ──────────────────────────────────────────
# 三档降级: 手动城市 > IP 定位 > wttr.in 空请求(IP自动)
_weather_cache: dict = {}
_WEATHER_TTL = 30 * 60  # 30 分钟缓存

async def _get_client_ip(request: Request) -> str:
    """从 FastAPI request 里拿真实客户端 IP（考虑代理）"""
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    real = request.headers.get("x-real-ip")
    if real:
        return real.strip()
    return request.client.host if request.client else "127.0.0.1"

async def _ip_to_city(ip: str) -> str:
    """IP → 城市名（调用 ip-api.com，免费无需 key）"""
    def _sync():
        try:
            import urllib.request as ur
            url = f"http://ip-api.com/json/{ip}?lang=zh-CN"
            with ur.urlopen(url, timeout=5) as r:
                d = json.loads(r.read())
                if d.get("status") == "success":
                    return d.get("city") or d.get("regionName") or ""
        except Exception:
            pass
        return ""
    return await asyncio.to_thread(_sync)

async def _fetch_wttr(query: str) -> Optional[dict]:
    """调 wttr.in 拿当前天气（用标准库 urllib，不依赖 httpx）"""
    fetched_at = asyncio.get_event_loop().time() * 1000
    def _sync():
        try:
            import urllib.request as ur
            url = f"https://wttr.in/{query}?format=j1&lang=zh"
            req = ur.Request(url, headers={"User-Agent": "curl/8.0"})
            with ur.urlopen(req, timeout=10) as r:
                data = json.loads(r.read())
            cur = data.get("current_condition", [{}])[0]
            today = data.get("weather", [{}])[0]
            if not cur or not today:
                return None
            return {
                "tempC": int(cur.get("temp_C", 0)),
                "feelsLikeC": int(cur.get("FeelsLikeC", 0)),
                "humidity": int(cur.get("humidity", 0)),
                "windspeedKmph": int(cur.get("windspeedKmph", 0)),
                "desc": (cur.get("lang_zh") or [{}])[0].get("value")
                        or cur.get("weatherDesc", [{}])[0].get("value", ""),
                "code": int(cur.get("weatherCode", 0)),
                "maxtempC": int(today.get("maxtempC", 0)),
                "mintempC": int(today.get("mintempC", 0)),
                "fetchedAt": int(fetched_at),
            }
        except Exception as e:
            logging.warning(f"[_fetch_wttr] {e}")
            return None
    return await asyncio.to_thread(_sync)


@app.get("/api/weather", summary="获取天气（后端 IP 定位）")
async def api_weather(
    request: Request,
    city: Optional[str] = Query(None, description="手动城市名，中文/英文皆可"),
):
    """
    三档降级:
      1. ?city=北京 → 直接用
      2. 不传 city → 从 request IP 自动解析城市
      3. IP 解析失败 → wttr.in 空请求（IP 自动定位）
    """
    # 确定 query
    query = ""
    source = "ip-fallback"
    if city and city.strip():
        query = city.strip()
        source = f"manual:{query}"
    else:
        client_ip = await _get_client_ip(request)
        logging.info(f"[weather] client_ip={client_ip}")
        city_from_ip = await _ip_to_city(client_ip)
        if city_from_ip:
            query = city_from_ip
            source = f"ip:{city_from_ip}"
            logging.info(f"[weather] IP resolved → {city_from_ip}")

    # 缓存 key
    cache_key = query or "__ip_auto__"
    cached = _weather_cache.get(cache_key)
    if cached and (asyncio.get_event_loop().time() * 1000 - cached.get("fetchedAt", 0)) < _WEATHER_TTL * 1000:
        cached["_source"] = source + "(cached)"
        return cached

    result = await _fetch_wttr(query)
    if result:
        result["_source"] = source
        _weather_cache[cache_key] = result
        # 限制缓存大小
        if len(_weather_cache) > 10:
            oldest = min(_weather_cache, key=lambda k: _weather_cache[k].get("fetchedAt", 0))
            _weather_cache.pop(oldest, None)
        return result
    raise HTTPException(status_code=502, detail="天气获取失败")


@app.get("/api/relationship/search", summary="搜索关系记忆")
async def api_search_relationship(
    sid: str = Query(...),
    q: str = Query(...),
    limit: int = Query(10),
):
    return {"ok": True, "memories": db.relmem_search(sid, q, limit)}


@app.get("/api/persona/prompt", summary="从人格档案生成系统提示词")
async def api_persona_prompt(sid: str = Query(...)):
    """获取基于人格档案生成的 system prompt，供前端聊天使用"""
    persona = db.persona_get(sid)
    memories = db.relmem_load(sid, limit=30)
    name = db.profile_get("her_name", "她")
    user_profile = db.profile_get_all()
    _metrics = {}
    prompt = persona_extractor.build_system_prompt(name, persona, memories, user_profile, metrics_out=_metrics)
    # Step 0 基线：记录 persona_prompt 分层长度（纯观测）
    db.prompt_metrics_save(sid, "persona_prompt", _metrics, len(prompt))
    return {"ok": True, "prompt": prompt, "has_persona": persona is not None}


@app.get("/api/prompt-metrics", summary="Prompt 分层长度基线统计（人格蒸馏 Step 0）")
async def api_prompt_metrics(days: int = Query(7, ge=1, le=90)):
    return {"ok": True, **db.prompt_metrics_stats(days)}


@app.get("/api/thought-metrics", summary="思考与判分指标基线（P1.5）")
async def api_thought_metrics(
    days: int = Query(7, ge=1, le=90),
    sid: str = Query(""),
):
    return {"ok": True, **db.thought_trace_stats(days, sid or None)}

# ─── Learning（学习系统 P1） ──────────────────────────

@app.get("/api/learning/journal", summary="学习日志：她每次学了什么、依据是什么")
async def api_learning_journal(
    sid: str = Query(""),
    limit: int = Query(50, ge=1, le=200),
):
    return {"ok": True, "journal": db.learning_journal_list(sid or None, limit)}


@app.get("/api/learning/review", summary="待确认的学习产出（L2 队列）")
async def api_learning_review(
    status: str = Query("pending"),
    limit: int = Query(50, ge=1, le=200),
):
    return {"ok": True, "items": db.review_queue_list(status, limit)}


# ─── Learning P2：权限与确认闭环 ──────────────────────

@app.get("/api/learning/grants", summary="自主权授权列表")
async def api_learning_grants():
    return {"ok": True, "grants": db.grants_list()}


class GrantUpdate(BaseModel):
    scope: str
    level: str  # L0 / L1 / L2


@app.post("/api/learning/grants", summary="设置某 scope 的授权级别")
async def api_learning_grants_update(req: GrantUpdate):
    try:
        row = db.grants_upsert(req.scope, req.level.upper())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "grant": row}


def _apply_review_payload(item: dict) -> str:
    """approve 后按 kind 落地产出，返回说明文字"""
    kind = item.get("kind")
    payload = item.get("payload") or {}
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            payload = {}
    sid = item.get("sid") or "default"
    if kind == "preference":
        dim = payload.get("dimension")
        if not dim:
            return "偏好缺少维度，仅留痕"
        from .preference_learner import get_preference_learner
        adj = get_preference_learner().apply_adjustment(
            dim, payload.get("direction", 1) * 5, payload.get("preference", ""))
        if adj:
            return f"偏好已生效: {dim} {adj['old']}→{adj['new']}"
        return "偏好变化过小，未生效"
    if kind == "memory_fact":
        db.facts_save(sid, payload.get("fact", ""), payload.get("category", "general"), 0.6,
                      (payload.get("evidence_msg_ids") or [None])[0])
        return f"记忆已生效: {payload.get('fact', '')[:50]}"
    if kind == "skill_tip":
        tip_id = payload.get("tip_id")
        if tip_id and db.skill_tips_get(tip_id):
            db.skill_tips_set_status(tip_id, "active")
            return f"技巧已生效: {payload.get('tip', '')[:50]}"
        return "技巧不存在"
    if kind == "persona_shift":
        dim = payload.get("dim")
        if not dim:
            return "人格调整缺少维度，仅留痕"
        from .persona_growth import get_persona_growth_engine
        engine = get_persona_growth_engine()
        engine._ensure_loaded()
        engine._offset_dim(dim, float(payload.get("delta", 0.5)))
        engine._save()
        return f"人格调整已生效: {dim} +{payload.get('delta')}"
    if kind == "proactive_question":
        gap_id = payload.get("gap_id")
        if gap_id:
            db.knowledge_gaps_set_status(gap_id, "armed")
            return f"已备好主动提问: {payload.get('question', '')[:50]}"
        return "缺少 gap_id，仅留痕"
    if kind == "capability_request":
        from .capability import apply_approved
        result = apply_approved(item)
        topic = (result.get("learn_topic") or "").strip()
        if topic and db.grants_get("learning.autonomous") in ("L0", "L1"):
            get_learning_scheduler().queue_learn_now(sid, topic, "能力申请已批准")
        return result.get("note") or "已记录能力申请"
    if kind == "refusal":
        return "拒答理由成立，已留痕"
    return f"未知类型 {kind}，仅标记通过"


class ReviewResolve(BaseModel):
    id: int


@app.post("/api/learning/review/approve", summary="确认一条待审产出并落地")
async def api_learning_review_approve(req: ReviewResolve):
    item = db.review_queue_resolve(req.id, "approved")
    if not item:
        raise HTTPException(status_code=404, detail="not found")
    note = _apply_review_payload(item)
    db.learning_journal_save(
        item.get("sid"), "review", item.get("kind") or "", "",
        f"用户确认了 {item.get('kind')}：{note}", 1,
    )
    return {"ok": True, "note": note}


@app.post("/api/learning/review/reject", summary="拒绝一条待审产出")
async def api_learning_review_reject(req: ReviewResolve):
    item = db.review_queue_resolve(req.id, "rejected")
    if not item:
        raise HTTPException(status_code=404, detail="not found")
    # 被拒绝的技巧草稿直接退休，避免堆积
    if item.get("kind") == "skill_tip":
        payload = item.get("payload")
        if isinstance(payload, dict) and payload.get("tip_id"):
            db.skill_tips_set_status(payload["tip_id"], "retired")
    # 被拒绝的主动提问：该话题不再主动问
    if item.get("kind") == "proactive_question":
        payload = item.get("payload")
        if isinstance(payload, dict) and payload.get("gap_id"):
            db.knowledge_gaps_set_status(payload["gap_id"], "asked")
    # 被拒绝的能力申请：退回 missing，允许以后重新申请
    if item.get("kind") == "capability_request":
        payload = item.get("payload")
        if isinstance(payload, dict) and payload.get("capability"):
            from .capability import mark_rejected
            mark_rejected(item.get("sid") or "default", payload["capability"])
    db.learning_journal_save(
        item.get("sid"), "review", item.get("kind") or "", "",
        f"用户拒绝了 {item.get('kind')}", 0,
    )
    return {"ok": True}


class OrchestrationDraft(BaseModel):
    spec: dict
    query: str = ""
    sid: str = "default"


@app.post("/api/orchestrations", summary="提交技能编排草案（L2 待审，绝不直接执行）")
async def api_orchestration_create(req: OrchestrationDraft):
    from .skills import skill_orchestrator
    spec = dict(req.spec or {})
    if req.query:
        spec["query"] = req.query
    return skill_orchestrator.create_draft(req.sid, spec)


@app.post("/api/orchestrations/{review_id}/run", summary="执行已批准的编排（仅 approved，批准≠执行）")
async def api_orchestration_run(review_id: int):
    from .skills import skill_orchestrator
    result = await skill_orchestrator.run_approved(review_id)
    if not result.get("ok"):
        raise HTTPException(status_code=409, detail=result.get("error"))
    return result


@app.get("/api/learning/tips", summary="技能技巧列表（复盘产出）")
async def api_learning_tips(
    skill: str = Query(""),
    status: str = Query(""),
    limit: int = Query(100, ge=1, le=500),
):
    return {"ok": True, "tips": db.skill_tips_list(skill or None, status or None, limit)}


@app.get("/api/learning/gaps", summary="知识空白列表（P4 主动学习）")
async def api_learning_gaps(
    sid: str = Query(""),
    status: str = Query(""),
    limit: int = Query(50, ge=1, le=200),
):
    return {"ok": True, "gaps": db.knowledge_gaps_list(sid or None, status or None, limit)}


@app.get("/api/capabilities", summary="她的能力清单（能做/缺失/待批）")
async def api_capabilities(sid: str = Query("")):
    from .capability import list_capabilities
    caps = list_capabilities(sid)
    counts = {}
    for c in caps:
        counts[c.get("status", "")] = counts.get(c.get("status", ""), 0) + 1
    return {"ok": True, "capabilities": caps, "counts": counts}


class CapabilityRequestReq(BaseModel):
    sid: str = ""


@app.post("/api/capabilities/{name}/request", summary="主动授权获取某项能力")
async def api_capability_request(name: str, req: CapabilityRequestReq):
    """用户在能力页点击「授权获取」：低/中风险直接授权并排自学，高风险只记录。"""
    from .capability import request_capability
    sid = req.sid or "default"
    result = request_capability(sid, name)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "无法获取"))
    topic = (result.get("learn_topic") or "").strip()
    if topic and db.grants_get("learning.autonomous") in ("L0", "L1"):
        get_learning_scheduler().queue_learn_now(sid, topic, "能力页主动授权")
    return result


@app.post("/api/capabilities/{name}/approve", summary="批准某项能力的待批申请")
async def api_capability_approve(name: str, req: CapabilityRequestReq):
    """能力清单里直接批准：找到该会话下同名的待批申请并落地。"""
    sid = req.sid or "default"
    target = None
    for row in db.review_queue_list("pending", 200):
        if row.get("kind") != "capability_request" or (row.get("sid") or "default") != sid:
            continue
        payload = row.get("payload")
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except Exception:
                payload = {}
        if isinstance(payload, dict) and payload.get("capability") == name:
            target = row
            break
    if not target:
        raise HTTPException(status_code=404, detail="没有待确认的申请")
    item = db.review_queue_resolve(target["id"], "approved")
    if not item:
        raise HTTPException(status_code=404, detail="没有待确认的申请")
    note = _apply_review_payload(item)
    db.learning_journal_save(
        item.get("sid"), "review", "capability_request", "",
        f"用户确认了 capability_request：{note}", 1,
    )
    from .capability import get_capability
    latest = get_capability(name, item.get("sid") or sid) or {}
    return {"ok": True, "note": note, "status": latest.get("status", "")}


class CapabilityInvokeReq(BaseModel):
    params: dict = {}
    sid: str = "default"


@app.post("/api/capabilities/{name}/invoke", summary="按 manifest 调用能力适配器")
async def api_capability_invoke(name: str, req: CapabilityInvokeReq):
    """只读取数：按 manifest 选择适配器，校验授权/密钥/限流/超时并写审计。"""
    from .capability_adapters import invoke
    return await invoke(name, req.params, sid=req.sid)

# ═══════════════════════════════════════════════════════
#  动作库 API（echo-action/v1）
#  规范见 docs/action-format-spec.md
# ═══════════════════════════════════════════════════════

class ActionSaveReq(BaseModel):
    spec: dict
    override: bool = False


class ActionLearnReq(BaseModel):
    description: str
    name: Optional[str] = None
    search: bool = True          # 是否先联网检索动作资料
    override: bool = False       # 同时用于覆盖同名动作 / 跳过 L2 确认
    preview: bool = False        # 只生成规格不落盘（前端先试播，确认后再保存）
    sid: str = "default"


@app.post("/api/actions/learn", summary="学习新动作（检索 → LLM 生成 → 校验 → 落盘）")
async def api_actions_learn(req: ActionLearnReq):
    # 变更前留档：学习可能写入新动作（试播模式不落盘，不留档）
    if not req.preview:
        snapshots.create("before-action-learn")
    result = await action_learner.learn_action(
        description=req.description,
        name=req.name,
        search=req.search,
        override=req.override,
        preview=req.preview,
        sid=req.sid,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("errors", []))
    return result


@app.get("/api/actions", summary="动作库列表（磁盘规格 + 校验结果）")
async def api_actions_list():
    items = action_specs.list_actions()
    return {"ok": True, "count": len(items), "actions": items}


@app.get("/api/actions/{name}", summary="读取单个动作规格")
async def api_actions_get(name: str):
    spec = action_specs.get_action(name)
    if spec is None:
        raise HTTPException(status_code=404, detail="action not found")
    return {"ok": True, "spec": spec}


@app.post("/api/actions/validate", summary="仅校验动作规格，不落盘")
async def api_actions_validate(req: ActionSaveReq):
    errors = action_specs.validate_spec(req.spec)
    return {"ok": not errors, "errors": errors}


@app.post("/api/actions", summary="校验并保存动作规格（前端可热加载）")
async def api_actions_save(req: ActionSaveReq):
    # 变更前留档：可回滚到覆盖/新增之前
    snapshots.create("before-action-save")
    result = action_specs.save_action(req.spec, override=req.override)
    if not result["ok"]:
        # 已存在返回 409，格式错误返回 400
        exists = any("已存在" in e for e in result["errors"])
        raise HTTPException(status_code=409 if exists else 400, detail=result["errors"])
    return {"ok": True, "action": result["action"]}


@app.delete("/api/actions/{name}", summary="删除动作规格")
async def api_actions_delete(name: str):
    snapshots.create("before-action-delete")
    if not action_specs.delete_action(name):
        raise HTTPException(status_code=404, detail="action not found")
    return {"ok": True, "deleted": name}


# ─── 变更前快照 / 回滚 ────────────────────────────────
@app.get("/api/snapshots", summary="快照列表（最近 20 个）")
async def api_snapshots_list(limit: int = Query(20)):
    items = snapshots.list_snapshots(limit)
    return {"ok": True, "count": len(items), "snapshots": items}


@app.post("/api/snapshots", summary="手动创建快照")
async def api_snapshots_create(req: dict = None):
    reason = (req or {}).get("reason") or "manual"
    return {"ok": True, "snapshot": snapshots.create(reason)}


@app.post("/api/snapshots/{sid}/restore", summary="回滚到指定快照")
async def api_snapshots_restore(sid: str):
    result = snapshots.restore(sid)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("error") or "restore failed")
    return result


# ─── Root Static Files (model.glb etc.) ────────────
# Catch-all static mount for root-level files (.glb, icons, etc.)
app.mount("/", StaticFiles(directory=str(BASE_DIR), html=False, check_dir=False), name="root")

# ─── Main ─────────────────────────────────────────────

def main():
    import uvicorn
    uvicorn.run(
        "src.server:app",
        host="0.0.0.0",
        port=port,
        lifespan="on",
        log_level="warning",
    )
