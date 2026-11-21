"""来源守卫：最终回复只能使用参考资料里出现过的链接和引用编号。

背景：researcher 曾凭记忆写出资料里不存在的 MDN 地址，格式看起来完全正常，
用户无法分辨。判分只能看到文本，也无法区分"真实检索到的链接"和"模型编的链接"。

这里做确定性拦截：
- URL 必须能在本轮技能结果或参考资料中找到（忽略协议、www、语言前缀、末尾斜杠）；
- 引用编号必须在本轮结果或参考资料中出现过；
- 拦不住的（伪造 URL）替换为明确的"未核实"标记，而不是静默删除。

按 URL 粒度流式处理，保证用户看到的、保存的、判分拿到的文本一致。
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

# URL 只取 RFC 常见字符，遇到中文、括号、引号即终止
_URL_CHARS = r"A-Za-z0-9\-._~:/?#@!$&*+,;=%"
URL_RE = re.compile(rf"https?://[{_URL_CHARS}]+")
# 流式场景下 URL 可能还没接收完，先扣住不输出
PARTIAL_URL_RE = re.compile(rf"https?://[{_URL_CHARS}]*$")
# 引用编号也可能跨 chunk
PARTIAL_CITATION_RE = re.compile(r"\[[0-9]{0,3}$")
CITATION_RE = re.compile(r"\[(\d+)\]")
_TRAILING_PUNCT = ".,;:!?"
_LOCALE_SEGMENT_RE = re.compile(
    r"/(?:en-US|en-GB|zh-CN|zh-TW|ja|ko|fr|de|es|pt-BR|ru)/", re.IGNORECASE
)
UNVERIFIED_MARK = "（来源链接未核实）"


def normalize_url(url: str) -> str:
    """归一化到 host + path，忽略协议、www、语言前缀和末尾斜杠。"""
    try:
        parsed = urlparse((url or "").strip())
    except ValueError:
        return (url or "").strip().lower()
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = _LOCALE_SEGMENT_RE.sub("/", parsed.path.rstrip("/"))
    return host + path


def collect_verified_sources(skill_data: dict | None, reference_output: str) -> tuple[set[str], set[str]]:
    """返回（可信 URL 集合，可信引用编号集合）。"""
    sources = (skill_data or {}).get("sources")
    urls: list[str] = []
    citations: set[str] = set()
    if isinstance(sources, list):
        for index, source in enumerate(sources, start=1):
            if not isinstance(source, dict):
                continue
            url = str(source.get("url") or "").strip()
            if url:
                urls.append(url)
            citations.add(str(index))
    urls.extend(URL_RE.findall(reference_output or ""))
    citations |= set(CITATION_RE.findall(reference_output or ""))
    return {normalize_url(u) for u in urls if u}, citations


class SourceGuard:
    """流式过滤未核实来源；只处理 researcher 的最终回复。"""

    def __init__(self, verified_urls: set[str], valid_citations: set[str]):
        self.verified_urls = verified_urls
        self.valid_citations = valid_citations
        self._pending = ""

    def feed(self, chunk: str) -> str:
        self._pending += chunk or ""
        # 先把可能还没接收完的 URL / 引用编号扣住
        m = PARTIAL_URL_RE.search(self._pending)
        if m:
            head, self._pending = self._pending[: m.start()], self._pending[m.start():]
        else:
            m = PARTIAL_CITATION_RE.search(self._pending)
            if m:
                head, self._pending = self._pending[: m.start()], self._pending[m.start():]
            else:
                head, self._pending = self._pending, ""
        return self.sanitize(head)

    def flush(self) -> str:
        head, self._pending = self._pending, ""
        return self.sanitize(head)

    def sanitize(self, text: str) -> str:
        if not text:
            return ""

        def _url_repl(match: re.Match) -> str:
            raw = match.group(0)
            core = raw.rstrip(_TRAILING_PUNCT)
            tail = raw[len(core):]
            if normalize_url(core) in self.verified_urls:
                return raw
            return UNVERIFIED_MARK + tail

        text = URL_RE.sub(_url_repl, text)
        text = text.replace(UNVERIFIED_MARK + ")", UNVERIFIED_MARK)
        text = CITATION_RE.sub(
            lambda m: m.group(0) if m.group(1) in self.valid_citations else "", text
        )
        return text


def build_source_guard(skill_data: dict | None, reference_output: str) -> SourceGuard:
    verified, citations = collect_verified_sources(skill_data, reference_output)
    return SourceGuard(verified, citations)
