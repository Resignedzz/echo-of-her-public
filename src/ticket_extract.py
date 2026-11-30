"""票务公开资料的结构化整理：解析车次/时刻/历时/票价，并在多次检索间合并去重。

只做只读整理：数据全部来自公开检索结果，不登录、不查询实时余票、不代下单。
解析失败时保留原始条目，绝不编造字段。
"""
from __future__ import annotations

import re
import time

TRAIN_RE = re.compile(r"(?<![A-Za-z0-9])([GDCKZT]\d{1,4})(?![0-9])")
# 判断摘要里是否只有一趟车（含暂不展示的前缀，如 V1178），决定能否用全文取字段
TRAIN_ANY_RE = re.compile(r"(?<![A-Za-z0-9])([GDCKZTVLSY]\d{1,4})(?![0-9])")
TIME_RE = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")
DUR_RE = re.compile(r"(\d{1,2})\s*(?:小时|时|h)\s*(?:(\d{1,2})\s*(?:分|分钟|m))?")
SEAT_NAMES = ("商务座", "一等座", "二等座", "一等卧", "二等卧", "硬卧", "软卧", "硬座", "无座")
PRICE_RE = re.compile(
    r"(" + "|".join(SEAT_NAMES) + r")[^0-9]{0,8}"
    r"(\d{1,4}(?:\.\d+)?)\s*(?:[-–~至]\s*(\d{1,4}(?:\.\d+)?))?"
)
# 「06:18当日到达」这种把历时写成时刻的格式
DUR_ALT_RE = re.compile(r"(?<!\d)(\d{1,2}):([0-5]\d)\s*(?:当日|次日)?到达")
# 摘要里的最低价，如「¥ 485.5起」
FARE_RE = re.compile(r"[¥￥]\s*(\d{1,4}(?:\.\d+)?)")

# 多车次摘要里取字段的就近范围：车次前找发时/历时，车次后找到时/票价
CTX_BEFORE = 36
CTX_AFTER = 48
# 摘要里不同车次/条目的分隔符，就近取字段时不跨过它们
ROW_SEPS = (";", "；", "|", "｜", "。", "\n", "·", "・")

_CACHE: dict[str, dict] = {}
CACHE_TTL = 600.0
MAX_CACHE_ITEMS = 30

# 首轮结果少于这个车次数，或关键字段填充率低于阈值时，补一次定向检索
MIN_TRAINS = 3
MIN_COVERAGE = 0.6
FIELD_KEYS = ("dep", "arr", "duration", "prices")


def _norm_query(query: str) -> str:
    text = re.sub(r"[\s，。！？,.!?~～、；;：:\"'“”‘’（）()\[\]【】]", "", query or "")
    return text.lower()


def _result_text(item: dict) -> str:
    return f"{item.get('title') or ''} {item.get('snippet') or ''}".strip()


def _fmt_time(h: str, m: str) -> str:
    return f"{h.zfill(2)}:{m}"


def _duration(text: str) -> str:
    """「19 小时 11 分」这类写法。"""
    dur = DUR_RE.search(text or "")
    if not dur:
        return ""
    return f"{int(dur.group(1))}小时" + (
        f"{int(dur.group(2))}分" if dur.group(2) else "")


def _prices(text: str) -> list[str]:
    """席别 + 价格；同一段里没有席别时退回「¥ xxx 起」的最低价。"""
    out = []
    for seat, low, high in PRICE_RE.findall(text or ""):
        span = f"{low}-{high}" if high else low
        out.append(f"{seat} {span} 元")
    if out:
        return out
    return [f"最低 {v} 元起" for v in FARE_RE.findall(text or "")]


def _cut_at(chunk: str, seps: tuple[str, ...], take_after: bool) -> str:
    """把片段截到最近的分隔符之后/之前，避免跨到相邻车次。"""
    pos = -1
    for sep in seps:
        idx = chunk.rfind(sep) if take_after else chunk.find(sep)
        if idx < 0:
            continue
        if take_after:
            pos = max(pos, idx)
        else:
            pos = idx if pos < 0 else min(pos, idx)
    if pos < 0:
        return chunk
    return chunk[pos + 1:] if take_after else chunk[:pos]


def _local_fields(text: str, start: int, end: int) -> tuple[str, str, str, list[str]]:
    """多车次摘要里，只取车次附近的时间和票价，避免张冠李戴。

    常见排布：「01:03. 银川. 18时20分. K42. 19:23+0」
    即 发时 … 历时 … 车次 … 到时，所以发时往前找、到时往后找。
    """
    before = _cut_at(text[max(0, start - CTX_BEFORE):start], ROW_SEPS, True)
    after = _cut_at(text[end:end + CTX_AFTER], ROW_SEPS, False)
    tb = TIME_RE.findall(before)
    ta = TIME_RE.findall(after)

    dep = arr = ""
    if ta and tb:
        dep, arr = _fmt_time(*tb[-1]), _fmt_time(*ta[0])
    elif ta:
        dep = _fmt_time(*ta[0])
        if len(ta) > 1:
            arr = _fmt_time(*ta[1])
    elif tb:
        dep = _fmt_time(*tb[-1])

    duration = _duration(before) or _duration(after)
    if not duration:
        alt = DUR_ALT_RE.search(after)
        if alt:
            duration = f"{int(alt.group(1))}小时{int(alt.group(2))}分"

    prices = _prices(after) or _prices(before)
    return dep, arr, duration, prices


def extract_trains(results: list[dict]) -> list[dict]:
    """从检索结果里抽取车次信息；抽不到的字段留空。"""
    trains: dict[str, dict] = {}
    for item in results or []:
        if not isinstance(item, dict):
            continue
        text = _result_text(item)
        url = (item.get("url") or "").strip()
        matches = list(TRAIN_RE.finditer(text))
        if not matches:
            continue
        # 按「车次种类」判断，而不是出现次数：标题和摘要各出现一次仍是单车次
        single = len(set(TRAIN_ANY_RE.findall(text))) == 1
        whole_duration = _duration(text) if single else ""
        whole_prices = _prices(text) if single else []

        for m in matches:
            code = m.group(1)
            entry = trains.setdefault(code, {
                "code": code, "dep": "", "arr": "", "duration": "",
                "prices": [], "url": url, "source": (item.get("title") or "")[:40],
            })
            dep, arr, duration, prices = _local_fields(text, m.start(), m.end())
            if single:
                # 单条摘要可以放心用全文；全文的席别价更准
                duration = whole_duration or duration
                prices = whole_prices or prices
            if not entry["dep"] and dep:
                entry["dep"] = dep
            if not entry["arr"] and arr:
                entry["arr"] = arr
            if not entry["duration"] and duration:
                entry["duration"] = duration
            for price in prices:
                if price not in entry["prices"]:
                    entry["prices"].append(price)
    return list(trains.values())[:20]


def merge_results(query: str, results: list[dict], ttl: float = CACHE_TTL) -> list[dict]:
    """同一查询的多次检索结果合并：按 URL 去重，保留已有条目顺序。"""
    key = _norm_query(query) or (query or "").strip()
    now = time.time()
    bucket = _CACHE.get(key)
    if not bucket or now - bucket["ts"] > ttl:
        bucket = {"ts": now, "items": {}}
        _CACHE[key] = bucket
    for item in results or []:
        if not isinstance(item, dict):
            continue
        url = (item.get("url") or "").strip()
        dedupe = url or (item.get("title") or "").strip()
        if not dedupe:
            continue
        bucket["items"].setdefault(dedupe, item)
    bucket["ts"] = now
    merged = list(bucket["items"].values())[:MAX_CACHE_ITEMS]
    return merged


def field_coverage(trains: list[dict]) -> float:
    """已填关键字段的比例（0~1），用来判断要不要再检索一次。"""
    if not trains:
        return 0.0
    filled = sum(1 for t in trains for k in FIELD_KEYS if t.get(k))
    return filled / (len(trains) * len(FIELD_KEYS))


def needs_more(trains: list[dict]) -> bool:
    """车次太少或字段缺得太多时，值得补一次针对性检索。"""
    return len(trains) < MIN_TRAINS or field_coverage(trains) < MIN_COVERAGE


def targeted_query(query: str) -> str:
    """在原查询上补检索词，专门找时刻表和票价。"""
    return f"{(query or '').strip()} 车次 时刻表 票价"


def clear_cache() -> None:
    _CACHE.clear()


def format_markdown(trains: list[dict], limit: int = 12) -> str:
    """把车次整理成 Markdown 表格；缺少的字段用「—」占位。"""
    if not trains:
        return ""
    lines = [
        "| 车次 | 发时 | 到时 | 历时 | 票价参考 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for t in trains[:limit]:
        prices = "；".join(t.get("prices") or []) or "—"
        lines.append(
            f"| {t.get('code') or '—'} | {t.get('dep') or '—'} | {t.get('arr') or '—'} "
            f"| {t.get('duration') or '—'} | {prices} |")
    return "\n".join(lines)
