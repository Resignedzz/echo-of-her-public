"""最终回复补救：必要交付物被模型删掉时，从技能结果里补回。

只做确定性、失败安全的补救：
- coder 用户明确要代码，但回复没代码块，而技能结果有时，补完整代码；
- researcher 用户明确要来源/链接/引用，但回复不可定位，而技能结果有时，补引用或链接；
- writer 用户明确给出多条目要求整理，但回复没有清单时，按原文补清单。

返回空字符串表示无需补救。这里不做语义改写，也不编造内容。
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

CODE_KEYWORDS = (
    "写代码", "写个代码", "写个函数", "写函数", "写个脚本",
    "脚本", "算法", "调试", "代码实现", "写一段代码",
)
SOURCE_KEYWORDS = (
    "官方来源", "官方文档", "官方链接", "来源", "链接", "引用", "出处", "网址",
)

CODE_FENCE_RE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~")
URL_RE = re.compile(r"https?://[^\s)\]]+")
CITATION_RE = re.compile(r"\[(\d+)\]")
OFFICIAL_DOMAIN_HINTS = (
    "docs.python.org", "python.org", "developer.mozilla.org", "mdn",
    "who.int", "w3.org", "react.dev", "nodejs.org",
)
OFFICIAL_SOURCE_SIGNALS = ("官方", "official", "documentation", "developer docs")
OFFICIAL_REQUIRE_WORDS = ("官方来源", "官方文档", "官方链接", "官方出处")
# 能力已取到公开资料，回复仍否认"查得到"时触发补救
CAP_DENIAL_CUES = ("查不了", "查不到", "数据源没通", "没接上", "没接通",
                   "拿不到", "帮不了", "帮不上")


def _extract_first_code_block(text: str) -> str:
    match = CODE_FENCE_RE.search(text or "")
    return match.group(0) if match else ""


def _extract_locateable_sources(text: str) -> tuple[list[str], list[str]]:
    citations = sorted(set(CITATION_RE.findall(text or "")), key=lambda x: int(x))
    urls = list(dict.fromkeys(URL_RE.findall(text or "")))
    return citations, urls


def _is_official_source(source: dict) -> bool:
    url = str((source or {}).get("url") or "").lower()
    host = urlparse(url).netloc.lower()
    # 只认官方域名/URL，避免第三方页面标题写“官方文档”却冒充官方来源。
    return any(hint in host or hint in url for hint in OFFICIAL_DOMAIN_HINTS)


def _user_requires_official_source(user_msg: str) -> bool:
    return any(word in (user_msg or "") for word in OFFICIAL_REQUIRE_WORDS)


def repair_official_sources(user_msg: str, skill_data: dict, reply: str) -> str:
    sources = (skill_data or {}).get("sources")
    if not isinstance(sources, list):
        return ""

    parts = []
    for index, source in enumerate(sources[:8], start=1):
        if not isinstance(source, dict) or not _is_official_source(source):
            continue
        citation = f"[{index}]"
        url = str(source.get("url") or "").strip()
        has_citation = citation in (reply or "")
        has_url = bool(url) and url in (reply or "")
        if has_citation and has_url:
            continue
        piece = citation if not has_citation else ""
        if url and not has_url:
            piece = f"{piece} {url}".strip()
        if piece:
            parts.append(piece)
        if len(parts) >= 2:
            break

    if not parts:
        return ""
    return "可定位来源：" + "；".join(parts)


def repair_code(user_msg: str, reference_output: str, reply: str) -> str:
    if not any(k in (user_msg or "") for k in CODE_KEYWORDS):
        return ""
    if CODE_FENCE_RE.search(reply or ""):
        return ""
    block = _extract_first_code_block(reference_output)
    if not block:
        return ""
    return f"完整代码：\n{block}"


def repair_source(user_msg: str, reference_output: str, reply: str, skill_data: dict | None = None) -> str:
    if not any(k in (user_msg or "") for k in SOURCE_KEYWORDS):
        return ""
    if _user_requires_official_source(user_msg):
        return repair_official_sources(user_msg, skill_data or {}, reply)
    if URL_RE.search(reply or ""):
        return ""

    reply_citations = set(CITATION_RE.findall(reply or ""))
    ref_citations, ref_urls = _extract_locateable_sources(reference_output)
    if reply_citations & set(ref_citations):
        return ""

    parts = []
    if ref_citations:
        parts.append("引用编号：" + " ".join(f"[{n}]" for n in ref_citations[:3]))
    if ref_urls:
        parts.append("链接：" + " ".join(ref_urls[:3]))
    if not parts:
        return ""
    return "可定位来源：" + "；".join(parts)


def repair_writer_listing(user_msg: str, reply: str) -> str:
    """明确的多条目整理请求没有形成清单时，只按用户原文补齐结构。"""
    if "整理" not in (user_msg or ""):
        return ""
    match = re.search(r"[：:]([^。！？!?]+)", user_msg or "")
    if not match:
        return ""
    items = [item.strip() for item in re.split(r"[；;]", match.group(1))]
    if not 2 <= len(items) <= 8 or any(not item for item in items):
        return ""

    has_list = bool(re.search(
        r"(?m)^\s*(?:[-*•]\s+|\d+[.、]\s*|\*\*\d+[.、])", reply or ""
    ))
    incomplete = any(word in (reply or "") for word in ("没写完", "没有写完", "补完整", "原文不完整"))
    if has_list and not incomplete:
        return ""
    return "整理结果：\n" + "\n".join(f"{index}. {item}" for index, item in enumerate(items, start=1))


def inject_capability_reference(messages: list[dict], reference: str) -> None:
    """把能力查到的资料追加到本轮用户消息末尾（就地修改）。"""
    if not reference:
        return
    tail = (
        "\n\n（系统补充：下面是你已经查到的公开资料。回答必须直接引用其中具体信息，"
        "并保留「不是实时余票、不代下单」的边界；不要说「查不了」「数据源没通」。）\n"
        + reference
    )
    for i in range(len(messages) - 1, 0, -1):
        if messages[i].get("role") == "user":
            messages[i]["content"] += tail
            return


def repair_capability(skill_name: str, reference_output: str, reply: str) -> str:
    """能力已查到资料，回复却仍说"查不了"时，把结果补回给用户。"""
    if not (skill_name or "").startswith("capability:"):
        return ""
    if not any(cue in (reply or "") for cue in CAP_DENIAL_CUES):
        return ""
    lines = [
        line.strip() for line in (reference_output or "").splitlines()
        if re.match(r"^\d+\.\s", line.strip())
    ]
    if not lines:
        return ""
    return ("更正一下：我查到了这些公开资料（不是实时余票，购票请走官方渠道）：\n"
            + "\n".join(lines[:3]))


def repair_final_reply(
    skill_name: str, user_msg: str, reference_output: str, reply: str,
    skill_data: dict | None = None,
) -> str:
    additions = []
    if skill_name == "coder":
        code = repair_code(user_msg, reference_output, reply)
        if code:
            additions.append(code)
    if skill_name == "writer":
        listing = repair_writer_listing(user_msg, reply)
        if listing:
            additions.append(listing)
    if skill_name == "researcher":
        source = repair_source(user_msg, reference_output, reply, skill_data)
        if source:
            additions.append(source)
    if (skill_name or "").startswith("capability:"):
        extra = repair_capability(skill_name, reference_output, reply)
        if extra:
            additions.append(extra)
    return "\n\n".join(additions).strip()
