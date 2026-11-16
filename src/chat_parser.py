"""
Echo of Her — 聊天记录解析器
从 ex-skill/wechat_parser 移植 & 改造，适配本地模块化调用

支持的输入格式：
  - txt   (WeChatMsg 导出 / 纯文本)
  - csv   (WeChatMsg 导出)
  - html  (WeChatMsg 导出)
  - json  (留痕导出)
  - db/sqlite (PyWxDump 导出)
"""

import csv
import json
import os
import re
import sqlite3
from html.parser import HTMLParser
from pathlib import Path
from typing import Optional


# ═══════════════════════════════════════════════════════
# 格式检测
# ═══════════════════════════════════════════════════════

_FORMAT_PATTERNS = {
    "wechatmsg_txt": re.compile(r"\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}"),
    "wechatmsg_html": re.compile(r"class=\"(msg|chat|message|timeline)\""),
}


def detect_format(file_path: str) -> str:
    """自动检测聊天记录文件格式"""
    ext = Path(file_path).suffix.lower()
    ext_map = {
        ".json": "liuhen",
        ".csv": "wechatmsg_csv",
        ".html": "wechatmsg_html",
        ".htm": "wechatmsg_html",
        ".db": "pywxdump",
        ".sqlite": "pywxdump",
        ".txt": "txt_auto",
    }
    if ext in ext_map:
        if ext_map[ext] == "txt_auto":
            # 需要进一步检测
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                head = f.read(3000)
            if _FORMAT_PATTERNS["wechatmsg_txt"].search(head):
                return "wechatmsg_txt"
            return "plaintext"
        return ext_map[ext]
    return "plaintext"


# ═══════════════════════════════════════════════════════
# 解析器
# ═══════════════════════════════════════════════════════

def parse_file(file_path: str, target_name: str, fmt: str = "auto") -> dict:
    """
    解析聊天记录文件，返回结构化结果。

    Returns:
        {
            "target_name": str,
            "format": str,
            "total_messages": int,
            "target_messages": int,
            "messages": [{"timestamp", "sender", "content"}, ...],
            "style_analysis": {...},
            "sample_messages": [str, ...],
        }
    """
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"文件不存在: {file_path}")

    if fmt == "auto":
        fmt = detect_format(file_path)

    parsers = {
        "wechatmsg_txt": _parse_wechatmsg_txt,
        "wechatmsg_csv": _parse_wechatmsg_csv,
        "wechatmsg_html": _parse_wechatmsg_html,
        "liuhen": _parse_liuhen_json,
        "pywxdump": _parse_pywxdump,
        "plaintext": _parse_plaintext,
    }

    func = parsers.get(fmt, _parse_plaintext)
    return func(file_path, target_name)


# ─── WeChatMsg TXT ────────────────────────────────────

_MSG_PATTERN = re.compile(r"^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\s+(.+)$")


def _parse_wechatmsg_txt(file_path: str, target_name: str) -> dict:
    messages = []
    current = None

    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.rstrip("\n")
            m = _MSG_PATTERN.match(line)
            if m:
                if current:
                    messages.append(current)
                ts, sender = m.groups()
                current = {"timestamp": ts, "sender": sender.strip(), "content": ""}
            elif current and line.strip():
                if current["content"]:
                    current["content"] += "\n"
                current["content"] += line
    if current:
        messages.append(current)

    return _analyze(messages, target_name, "wechatmsg_txt")


# ─── WeChatMsg CSV ────────────────────────────────────

def _parse_wechatmsg_csv(file_path: str, target_name: str) -> dict:
    messages = []
    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        reader = csv.DictReader(f)
        for row in reader:
            # 常见列名：type, talker, content, timestamp / time / date
            content = row.get("content", row.get("msg", row.get("消息内容", "")))
            sender = row.get("talker", row.get("sender", row.get("发送者", row.get("昵称", ""))))
            ts = row.get("timestamp", row.get("time", row.get("时间", "")))
            if content:
                messages.append({
                    "timestamp": ts,
                    "sender": sender.strip(),
                    "content": content.strip(),
                })
    return _analyze(messages, target_name, "wechatmsg_csv")


# ─── WeChatMsg HTML ───────────────────────────────────

class _WeChatHTMLParser(HTMLParser):
    """提取微信聊天记录 HTML 中的消息"""

    def __init__(self):
        super().__init__()
        self.messages = []
        self._in_msg = False
        self._current = None
        self._capture = None

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        cls = attrs_dict.get("class", "")
        if "msg" in cls or "message" in cls:
            self._in_msg = True
            self._current = {"timestamp": "", "sender": "", "content": ""}
        if self._in_msg:
            if "time" in cls or "timestamp" in cls:
                self._capture = "timestamp"
            elif "nickname" in cls or "sender" in cls or "name" in cls:
                self._capture = "sender"
            elif "content" in cls or "text" in cls or "body" in cls:
                self._capture = "content"

    def handle_endtag(self, tag):
        if self._in_msg and tag in ("p", "div", "span"):
            self._capture = None
        if self._in_msg and tag == "div":
            if self._current and self._current["content"]:
                self.messages.append(self._current)
            self._in_msg = False
            self._current = None

    def handle_data(self, data):
        if self._capture and self._current:
            if self._capture == "timestamp":
                self._current["timestamp"] = data.strip()
            elif self._capture == "sender":
                self._current["sender"] = data.strip()
            elif self._capture == "content":
                self._current["content"] = data.strip()


def _parse_wechatmsg_html(file_path: str, target_name: str) -> dict:
    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        html = f.read()
    parser = _WeChatHTMLParser()
    parser.feed(html)
    return _analyze(parser.messages, target_name, "wechatmsg_html")


# ─── 留痕 JSON ────────────────────────────────────────

def _parse_liuhen_json(file_path: str, target_name: str) -> dict:
    with open(file_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    msg_list = data if isinstance(data, list) else data.get(
        "messages", data.get("data", data.get("list", []))
    )
    messages = []
    for msg in msg_list:
        messages.append({
            "timestamp": msg.get("time", msg.get("timestamp", msg.get("createTime", ""))),
            "sender": msg.get("sender", msg.get("nickname", msg.get("from", msg.get("talker", "")))),
            "content": msg.get("content", msg.get("message", msg.get("text", msg.get("msg", "")))),
        })
    return _analyze(messages, target_name, "liuhen")


# ─── PyWxDump SQLite ─────────────────────────────────

def _parse_pywxdump(file_path: str, target_name: str) -> dict:
    messages = []
    try:
        conn = sqlite3.connect(file_path)
        conn.row_factory = sqlite3.Row
        # PyWxDump 常见表名：MSG / message / messages
        for table in ("MSG", "message", "messages"):
            try:
                rows = conn.execute(
                    f"SELECT * FROM {table} ORDER BY CreateTime ASC LIMIT 50000"
                ).fetchall()
                break
            except sqlite3.OperationalError:
                continue
        else:
            conn.close()
            return _analyze([], target_name, "pywxdump")

        cols = rows[0].keys() if rows else []
        for row in rows:
            r = dict(row)
            ts = r.get("CreateTime", r.get("timestamp", r.get("time", "")))
            if isinstance(ts, (int, float)) and ts > 0:
                from datetime import datetime
                ts = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
            sender = r.get("StrTalker", r.get("sender", r.get("talker", "")))
            content = r.get("StrContent", r.get("content", r.get("msg", "")))
            if content:
                messages.append({"timestamp": str(ts), "sender": sender.strip(), "content": content.strip()})
        conn.close()
    except Exception:
        pass
    return _analyze(messages, target_name, "pywxdump")


# ─── 纯文本 ───────────────────────────────────────────

def _parse_plaintext(file_path: str, target_name: str) -> dict:
    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        content = f.read()
    return {
        "target_name": target_name,
        "format": "plaintext",
        "total_messages": 0,
        "target_messages": 0,
        "messages": [],
        "style_analysis": {"note": "纯文本格式，需 LLM 辅助分析"},
        "sample_messages": [content[:5000]] if content else [],
        "raw_text": content,
    }


# ═══════════════════════════════════════════════════════
# 风格分析
# ═══════════════════════════════════════════════════════

_PARTICLE_RE = re.compile(r"[哈嗯哦噢嘿唉呜啊呀吧嘛呢吗么]+")
_EMOJI_RE = re.compile(
    r"[\U0001F600-\U0001F64F\U0001F300-\U0001F5FF"
    r"\U0001F680-\U0001F6FF\U0001F1E0-\U0001F1FF"
    r"\U00002702-\U000027B0\U0000FE00-\U0000FE0F"
    r"\U0001F900-\U0001F9FF]+",
    re.UNICODE,
)
_STICKER_RE = re.compile(r"\[.{1,10}\]")  # [表情包] [图片] [语音] 等


def _analyze(messages: list, target_name: str, fmt: str) -> dict:
    """分析消息列表，提取说话风格特征"""
    target_msgs = [m for m in messages if target_name in m.get("sender", "")]
    user_msgs = [m for m in messages if target_name not in m.get("sender", "")]

    # 合并目标人物所有文本
    all_text = " ".join(m["content"] for m in target_msgs if m.get("content"))

    # 语气词频率
    particles = _PARTICLE_RE.findall(all_text)
    particle_freq = {}
    for p in particles:
        particle_freq[p] = particle_freq.get(p, 0) + 1
    top_particles = sorted(particle_freq.items(), key=lambda x: -x[1])[:15]

    # Emoji 频率
    emojis = _EMOJI_RE.findall(all_text)
    emoji_freq = {}
    for e in emojis:
        emoji_freq[e] = emoji_freq.get(e, 0) + 1
    top_emojis = sorted(emoji_freq.items(), key=lambda x: -x[1])[:15]

    # [表情包] 类微信自带表情
    stickers = _STICKER_RE.findall(all_text)
    sticker_freq = {}
    for s in stickers:
        sticker_freq[s] = sticker_freq.get(s, 0) + 1
    top_stickers = sorted(sticker_freq.items(), key=lambda x: -x[1])[:10]

    # 消息长度统计
    lengths = [len(m["content"]) for m in target_msgs if m.get("content")]
    avg_length = sum(lengths) / len(lengths) if lengths else 0
    median_length = sorted(lengths)[len(lengths) // 2] if lengths else 0

    # 标点习惯
    punct_counts = {
        "句号": all_text.count("。"),
        "感叹号": all_text.count("！") + all_text.count("!"),
        "问号": all_text.count("？") + all_text.count("?"),
        "省略号": all_text.count("...") + all_text.count("…") + all_text.count("。。。"),
        "波浪号": all_text.count("～") + all_text.count("~"),
        "顿号": all_text.count("、"),
        "破折号": all_text.count("——"),
    }

    # 时间段分布（深夜活跃度）
    hour_dist = [0] * 24
    for m in target_msgs:
        ts = m.get("timestamp", "")
        hm = re.search(r"(\d{2}):(\d{2})", ts)
        if hm:
            hour_dist[int(hm.group(1))] += 1
    night_active = sum(hour_dist[22:]) + sum(hour_dist[:6])
    total_active = sum(hour_dist) or 1
    night_ratio = round(night_active / total_active, 2)

    # 回复速度估算（从时间戳推算）
    reply_speeds = []
    sorted_msgs = sorted(messages, key=lambda m: m.get("timestamp", ""))
    prev_sender = None
    prev_ts = None
    for m in sorted_msgs:
        ts_str = m.get("timestamp", "")
        ts_match = re.match(r"(\d{4})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2}):(\d{2})", ts_str)
        if ts_match and prev_ts:
            from datetime import datetime
            try:
                cur_dt = datetime(*[int(x) for x in ts_match.groups()])
                diff = (cur_dt - prev_ts).total_seconds()
                if 0 < diff < 3600:  # 合理范围
                    reply_speeds.append(diff)
            except (ValueError, OSError):
                pass
        if ts_match:
            prev_sender = m.get("sender", "")
            prev_ts = datetime(*[int(x) for x in ts_match.groups()])

    avg_reply_seconds = round(sum(reply_speeds) / len(reply_speeds)) if reply_speeds else 0

    # 判断消息风格
    if avg_length < 15:
        style = "ultra_short"  # 嗯 哦 哈哈
    elif avg_length < 30:
        style = "short_burst"  # 短句连发
    elif avg_length < 80:
        style = "medium"       # 正常聊天
    else:
        style = "long_form"    # 长段落

    # 消息样本（分场景取样：更有代表性）
    def _pick_samples(msgs, count=80):
        samples = []
        for m in msgs:
            c = m["content"].strip()
            if c and len(c) > 2 and not c.startswith("[") and "http" not in c:
                samples.append(c)
            if len(samples) >= count:
                break
        return samples

    samples = _pick_samples(target_msgs)

    # 聊天记录时间跨度
    dates = []
    for m in messages:
        d = re.match(r"(\d{4}-\d{2}-\d{2})", m.get("timestamp", ""))
        if d:
            dates.append(d.group(1))
    date_span = f"{dates[0]} ~ {dates[-1]}" if len(dates) >= 2 else ""

    return {
        "target_name": target_name,
        "format": fmt,
        "total_messages": len(messages),
        "target_messages": len(target_msgs),
        "user_messages": len(user_msgs),
        "date_span": date_span,
        "messages": messages[:10000],  # 最多保留 1w 条给 LLM 分析
        "style_analysis": {
            "top_particles": top_particles,
            "top_emojis": top_emojis,
            "top_stickers": top_stickers,
            "avg_message_length": round(avg_length, 1),
            "median_message_length": median_length,
            "message_style": style,
            "punctuation_habits": punct_counts,
            "hour_distribution": hour_dist,
            "night_active_ratio": night_ratio,
            "avg_reply_seconds": avg_reply_seconds,
        },
        "sample_messages": samples,
    }
