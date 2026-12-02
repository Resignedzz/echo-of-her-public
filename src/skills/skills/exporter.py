"""归档导出技能 — 把整理好的内容保存成本地文件

任务闭环的最后一环：前面的技能只产出文字，这里把文字落成磁盘上的真实文件，
并把路径回传给前端，让她可以直接「打开文件」或「打开所在文件夹」。
只写导出目录，不接受任意路径，避免误写用户文件。
"""
from __future__ import annotations

import datetime as _dt
import logging
import os
import re
import time
import uuid
from pathlib import Path

from ..base_skill import Skill, SkillContext, SkillResult

log = logging.getLogger(__name__)

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_HEADING_PREFIX = re.compile(r"^#{1,6}\s*")
_SUFFIXES = ("文章", "报告", "科普文", "介绍文", "总结", "文档", "方案", "规划", "行程")

_DATE_ONLY = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}$")
_DATE_CN = re.compile(
    r"(?:(今天|明天|后天|大后天)|(\d{4}-\d{1,2}-\d{1,2})|(\d{1,2})月(\d{1,2})[日号])"
)
_TIME_CN = re.compile(r"(上午|下午|晚上|早上|中午)?\s*(\d{1,2})\s*(?:[:：点]\s*(\d{1,2}))?\s*(?:点|时)?")
_CALENDAR_HINT = re.compile(r"日程|日历|提醒|行程表")


def _ics_escape(text: str) -> str:
    return (
        str(text or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _ics_stamp(value: str) -> tuple[str, bool]:
    """把 2026-12-02 / 2026-12-02 09:00 转成 ICS 时间；返回 (值, 是否全天)。"""
    raw = str(value or "").strip().replace("/", "-")
    if not raw:
        raise ValueError("缺少时间")
    if _DATE_ONLY.match(raw):
        return _dt.date.fromisoformat(raw).strftime("%Y%m%d"), True
    parsed = _dt.datetime.fromisoformat(raw.replace(" ", "T"))
    return parsed.strftime("%Y%m%dT%H%M%S"), False


def _normalize_events(raw) -> list[dict]:
    """校验规划器给的 events；非法项直接丢弃，避免生成坏日历。"""
    if not isinstance(raw, list):
        return []
    events: list[dict] = []
    for item in raw[:10]:
        if isinstance(item, str):
            item = {"title": item}
        if not isinstance(item, dict):
            continue
        start = str(item.get("start") or "").strip()
        if not start:
            continue
        try:
            _ics_stamp(start)
        except ValueError:
            continue
        events.append({
            "title": str(item.get("title") or "日程").strip(),
            "start": start,
            "end": str(item.get("end") or "").strip(),
            "location": str(item.get("location") or "").strip(),
            "description": str(item.get("description") or "").strip(),
        })
    return events


def _events_from_text(text: str) -> list[dict]:
    """从「明天上午 9 点」这类简单表达抽取一个事件；复杂表达交给规划器。"""
    raw = (text or "").strip()
    if not raw or not _CALENDAR_HINT.search(raw):
        return []

    m = _DATE_CN.search(raw)
    if not m:
        return []

    today = _dt.date.today()
    if m.group(1):
        offset = {"今天": 0, "明天": 1, "后天": 2, "大后天": 3}[m.group(1)]
        day = today + _dt.timedelta(days=offset)
    elif m.group(2):
        day = _dt.date.fromisoformat(m.group(2))
    else:
        month, date_num = int(m.group(3)), int(m.group(4))
        day = _dt.date(today.year, month, date_num)
        if day < today:
            day = _dt.date(today.year + 1, month, date_num)

    rest = f"{raw[:m.start()]} {raw[m.end():]}"
    t = _TIME_CN.search(rest)
    hour = minute = 0
    if t and t.group(2):
        hour, minute = int(t.group(2)), int(t.group(3) or 0)
        if t.group(1) in ("下午", "晚上") and hour < 12:
            hour += 12
        if hour > 23 or minute > 59:
            hour = minute = 0
        rest = f"{rest[:t.start()]} {rest[t.end():]}"

    start = f"{day.isoformat()} {hour:02d}:{minute:02d}" if (hour or minute) else day.isoformat()
    title = re.sub(
        r"^(?:(?:帮我|请|麻烦|查一下|查一查|搜一下|搜索一下|查询|检索|提醒我|提醒一下|记得)\s*)+",
        "", rest,
    )
    title = re.sub(
        r"(?:[，,；;]?\s*)?(?:并|然后|再)?\s*(?:生成|创建|做|导出|保存)"
        r"(?:一份|一个)?\s*(?:日程|日历|提醒|文件)[^。]*$",
        "", title,
    )
    title = re.sub(r"[，,]\s*(?:然后)?\s*(?:出发|开始|动身)\s*$", "", title)
    title = re.sub(r"\s+", " ", title).strip(" ，,。；;")
    return [{"title": title[:40] or "日程", "start": start}]


def _build_ics(events: list[dict]) -> str:
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Echo of Her//Schedule Export//CN",
        "CALSCALE:GREGORIAN",
    ]
    stamp = _dt.datetime.now().strftime("%Y%m%dT%H%M%S")
    for ev in events:
        value, all_day = _ics_stamp(ev["start"])
        lines.append("BEGIN:VEVENT")
        lines.append(f"UID:{uuid.uuid4().hex}@echo-of-her")
        lines.append(f"DTSTAMP:{stamp}")
        lines.append(f"DTSTART{';VALUE=DATE' if all_day else ''}:{value}")
        if ev.get("end"):
            try:
                end_value, end_all_day = _ics_stamp(ev["end"])
                lines.append(f"DTEND{';VALUE=DATE' if end_all_day else ''}:{end_value}")
            except ValueError:
                pass
        lines.append(f"SUMMARY:{_ics_escape(ev.get('title') or '日程')}")
        if ev.get("location"):
            lines.append(f"LOCATION:{_ics_escape(ev['location'])}")
        if ev.get("description"):
            lines.append(f"DESCRIPTION:{_ics_escape(ev['description'][:1500])}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")

    folded: list[str] = []
    for line in lines:
        while len(line) > 74:
            folded.append(line[:74])
            line = " " + line[74:]
        folded.append(line)
    return "\r\n".join(folded) + "\r\n"


def export_dir() -> Path:
    """导出目录：测试可用 ECHO_EXPORT_DIR 覆盖，默认落在数据目录下的 exports。"""
    override = os.getenv("ECHO_EXPORT_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    from ...config import DATA_DIR

    return Path(DATA_DIR) / "exports"


def _safe_name(text: str, fallback: str = "整理结果", limit: int = 40) -> str:
    """清洗成可用文件名：去掉非法字符、首尾空格与点。"""
    name = _INVALID_CHARS.sub("", (text or "").strip())
    name = re.sub(r"\s+", " ", name).strip(" .")
    return (name or fallback)[:limit]


def _pick_content(params: dict, ctx: SkillContext) -> str:
    """优先用显式 content；否则取前置节点里最长的一段产出。"""
    content = (params.get("content") or "").strip()
    if content:
        return content

    outputs: list[str] = []
    for result in (ctx.extra.get("prev_results") or {}).values():
        if isinstance(result, dict):
            output = result.get("output") or ""
        else:
            output = getattr(result, "output", "") or ""
        if isinstance(output, str) and output.strip():
            outputs.append(output.strip())
    return max(outputs, key=len) if outputs else ""


def _clean_title(text: str) -> str:
    """去掉口语前缀与"生成日程"尾巴，避免标题像一整句请求。"""
    text = re.sub(
        r"^(?:(?:帮我|请|麻烦|查一下|查一查|搜一下|搜索一下|查询|检索|提醒我|记得)\s*)+",
        "", (text or "").strip(),
    )
    text = re.sub(
        r"(?:[，,；;]?\s*)?(?:并|然后|再)?\s*(?:生成|创建|做|导出|保存)"
        r"(?:一份|一个)?\s*(?:日程|日历|提醒|文件)[^。]*$",
        "", text,
    )
    text = re.sub(r"[，,]\s*(?:然后)?\s*(?:出发|开始|动身)\s*$", "", text)
    return text.strip(" ，,。；;")


def _pick_title(params: dict, ctx: SkillContext, content: str) -> str:
    """标题优先级：显式 title > 正文第一行标题 > 用户原话。"""
    explicit = _clean_title(params.get("title") or "")
    if len(explicit) >= 2:
        return _safe_name(explicit)

    for line in content.splitlines():
        text = _clean_title(_HEADING_PREFIX.sub("", line.strip()))
        if len(text) >= 2:
            return _safe_name(text)
    return _safe_name(_clean_title(ctx.user_input))


class ExportSkill(Skill):
    """归档导出：把内容保存为本地 Markdown 文件。"""

    name = "exporter"
    display_name = "归档导出"
    description = "把整理好的内容保存成本地文件或日历（Markdown / .ics），并打开文件或所在文件夹"
    icon = "📁"
    category = "action"
    version = "1.1.0"

    tags = [
        "保存文件", "存成文件", "导出", "归档", "保存到", "存到", "写到",
        "生成文件", "落盘", "发我文件", "markdown",
        "日历", "日程", "提醒", "加到日历", "生成日程",
    ]

    params_schema = {
        "title": {"type": "string", "description": "文件名/标题", "required": False},
        "content": {
            "type": "string",
            "description": "要保存的内容；不传则自动取上一步技能的结果",
            "default": "",
        },
        "format": {
            "type": "string",
            "description": "文件格式：markdown / calendar（.ics 日历）",
            "default": "markdown",
        },
        "events": {
            "type": "array",
            "description": "日历事件；每项含 title、start（如 2026-12-02 09:00）、可选 end/location/description",
            "default": [],
        },
    }

    max_iterations = 1
    need_verification = False

    async def _execute(self, ctx: SkillContext, **params) -> SkillResult:
        fmt = (params.get("format") or "markdown").strip().lower()
        content = _pick_content(params, ctx)
        calendar = fmt in ("calendar", "ics")

        if calendar:
            # 相对日期（明天/后天）以用户原话为准，避免规划器编造日期
            parsed = _events_from_text(ctx.user_input)
            events = parsed or _normalize_events(params.get("events"))
            if not events:
                return SkillResult(
                    success=False,
                    error="生成日程需要明确的日期和时间，例如「明天上午 9 点」",
                    confidence=0.0,
                )
            if content:
                for ev in events:
                    ev.setdefault("description", "")
                    if not ev["description"]:
                        ev["description"] = content
            title = _pick_title(params, ctx, content or ctx.user_input)
            payload = _build_ics(events)
            suffix, kind = ".ics", "calendar"
            done_prefix = "已生成日历文件："
        elif fmt in ("markdown", "md", "text", "txt"):
            if not content:
                return SkillResult(
                    success=False,
                    error="没有可保存的内容：需要先检索或整理出结果",
                    confidence=0.0,
                )
            title = _pick_title(params, ctx, content)
            suffix = ".txt" if fmt in ("text", "txt") else ".md"
            kind = "markdown" if suffix == ".md" else "text"
            heading = "" if content.lstrip().startswith("#") else f"# {title}\n\n"
            meta = f"> 由 Echo of Her 整理 · {time.strftime('%Y-%m-%d %H:%M')}\n\n"
            payload = f"{heading}{meta}{content.strip()}\n"
            done_prefix = "已把内容保存到文件："
        else:
            return SkillResult(
                success=False,
                error=f"暂不支持的文件格式：{fmt}",
                confidence=0.0,
            )

        try:
            directory = export_dir().resolve()
            directory.mkdir(parents=True, exist_ok=True)

            stamp = time.strftime("%Y%m%d-%H%M%S")
            path = (directory / f"{stamp}-{_safe_name(title)}{suffix}").resolve()
            # 双重校验：任何清洗漏网都不允许写出导出目录
            if path.parent != directory:
                raise ValueError("导出路径越界")

            path.write_text(payload, encoding="utf-8", newline="")
        except Exception as e:
            log.exception("[exporter] 保存文件失败")
            return SkillResult(success=False, error=f"保存文件失败：{e}", confidence=0.0)

        size = path.stat().st_size
        artifact = {
            "path": str(path),
            "title": title,
            "kind": kind,
            "size": size,
        }
        return SkillResult(
            success=True,
            output=(
                f"{done_prefix}{path}（{size} 字节）。"
                "用户可以直接打开文件或所在文件夹。"
            ),
            data={"artifact": artifact},
            confidence=1.0,
        )


# 技能实例
skill = ExportSkill()
