"""来源守卫测试：最终回复不得写出资料外的链接或引用编号。"""
from src.source_guard import (
    UNVERIFIED_MARK,
    SourceGuard,
    build_source_guard,
    normalize_url,
)

REAL_MDN = "https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/Cache-Control"
FAKE_MDN = "https://developer.mozilla.org/en-US/docs/Web/HTTP/Caching"


def _guard(sources=None, ref=""):
    return build_source_guard({"sources": sources or []}, ref)


def test_verified_url_is_kept():
    guard = _guard([{"url": REAL_MDN}], f"[1] MDN: {REAL_MDN}")

    out = guard.sanitize(f"来源：{REAL_MDN}")

    assert REAL_MDN in out
    assert UNVERIFIED_MARK not in out


def test_fabricated_url_is_marked():
    guard = _guard([{"url": REAL_MDN}], f"[1] MDN: {REAL_MDN}")

    out = guard.sanitize(f"来源：{FAKE_MDN}")

    assert FAKE_MDN not in out
    assert UNVERIFIED_MARK in out


def test_url_split_across_chunks_is_still_verified():
    guard = _guard([{"url": REAL_MDN}], "")
    chunks = ["来源：https://developer.mozilla", ".org/en-US/docs/Web/", "HTTP/Headers/Cache-Control", "。完"]

    out = "".join(guard.feed(c) for c in chunks) + guard.flush()

    assert REAL_MDN in out
    assert UNVERIFIED_MARK not in out


def test_fabricated_url_split_across_chunks_is_blocked():
    guard = _guard([], "")
    chunks = ["参考：https://dev", "eloper.mozilla.org/zh-CN/docs/", "Web/HTTP/Caching。", "后续"]

    out = "".join(guard.feed(c) for c in chunks) + guard.flush()

    assert "developer.mozilla.org" not in out
    assert UNVERIFIED_MARK in out
    assert "后续" in out


def test_locale_prefix_difference_is_accepted():
    ref = "https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/Cache-Control"
    zh_url = "https://developer.mozilla.org/zh-CN/docs/Web/HTTP/Headers/Cache-Control"
    guard = _guard([], ref)

    out = guard.sanitize(zh_url)

    assert out == zh_url


def test_out_of_range_citation_is_removed():
    guard = _guard([{"url": REAL_MDN}], f"[1] {REAL_MDN}")

    out = guard.sanitize("结论来自 [1]，补充见 [8]。")

    assert "[1]" in out
    assert "[8]" not in out


def test_no_sources_blocks_every_url():
    guard = _guard([], "没有可用资料")

    out = guard.sanitize("参考 https://example.com/a 和 https://example.com/b")

    assert "example.com" not in out
    assert out.count(UNVERIFIED_MARK) == 2


def test_trailing_punctuation_is_preserved():
    guard = _guard([], "")

    out = guard.sanitize("来源：https://example.com/a。")

    assert out.endswith("。")
    assert "example.com" not in out


def test_markdown_link_keeps_text():
    guard = _guard([], "")

    out = guard.sanitize("见 [MDN](https://example.com/x) 的说明")

    assert "MDN" in out
    assert "example.com" not in out


def test_normalize_url_ignores_scheme_www_and_slash():
    assert normalize_url("http://www.Example.com/path/") == normalize_url(
        "https://example.com/path"
    )


def test_partial_citation_is_held_until_complete():
    guard = _guard([{"url": REAL_MDN}], f"[1] {REAL_MDN}")

    first = guard.feed("结论见 [")
    second = guard.feed("2")
    third = guard.feed("]。")
    out = first + second + third + guard.flush()

    assert "[2]" not in out
    assert "结论见" in out
