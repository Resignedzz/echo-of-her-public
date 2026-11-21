"""最终回复补救纯函数测试。"""
from src.reply_repair import repair_final_reply


def test_coder_reply_missing_code_is_repaired():
    user = "写代码统计单词频率，按单词排序打印"
    ref = "运行结果：code:1\n完整代码：\n```python\nprint('hello')\n```"
    reply = "思路是用字典统计。要不要我把完整代码贴给你？"

    repair = repair_final_reply("coder", user, ref, reply)

    assert "完整代码：" in repair
    assert "```python" in repair


def test_coder_reply_with_code_is_not_repaired():
    user = "写代码统计单词频率"
    ref = "完整代码：\n```python\nprint('x')\n```"
    reply = "思路是用字典统计：\n```python\nprint('x')\n```"

    assert repair_final_reply("coder", user, ref, reply) == ""


def test_researcher_reply_missing_citation_is_repaired():
    user = "比较 no-store 与 no-cache，并给出 MDN 来源"
    ref = "[8] MDN HTTP Caching：no-store/no-cache\n来源: https://developer.mozilla.org/..."
    reply = "no-store 不缓存，no-cache 每次验证。MDN 是主要依据。"

    repair = repair_final_reply("researcher", user, ref, reply)

    assert "可定位来源" in repair
    assert "[8]" in repair
    assert "https://developer.mozilla.org" in repair


def test_researcher_reply_with_existing_citation_is_not_repaired():
    user = "比较 no-store 与 no-cache，并给出 MDN 来源"
    ref = "[8] MDN 来源：https://developer.mozilla.org/..."
    reply = "no-store 不缓存，no-cache 每次验证 [8]。"

    assert repair_final_reply("researcher", user, ref, reply) == ""


def test_researcher_reply_with_url_is_not_repaired():
    user = "给出 MDN 来源链接"
    ref = "https://developer.mozilla.org/"
    reply = "可参考 https://developer.mozilla.org/"

    assert repair_final_reply("researcher", user, ref, reply) == ""


def test_official_requirement_does_not_repair_nonofficial_citations():
    user = "查一下 Python 官方文档区别，给出官方来源"
    ref = "[1] Google Docs\n[2] 腾讯文档"
    reply = "我没拿到官方来源，但可以先说明一般性差异。"
    data = {"sources": [
        {"title": "Google Docs", "url": "https://docs.google.com/a", "source": "Google"},
        {"title": "腾讯文档", "url": "https://docs.qq.com/a", "source": "腾讯"},
    ]}

    assert repair_final_reply("researcher", user, ref, reply, data) == ""


def test_official_title_without_official_domain_is_not_repaired():
    user = "对比一下 Python 官方文档里的生成器表达式与列表推导式，给出官方来源"
    ref = "[3] 腾讯文档：Python 官方文档整理"
    reply = "这次没拿到 docs.python.org 页面，我不能把别的来源冒充成官方来源。"
    data = {"sources": [
        {"title": "Python 官方文档整理", "url": "https://docs.qq.com/python-official", "source": "腾讯文档"},
    ]}

    assert repair_final_reply("researcher", user, ref, reply, data) == ""


def test_official_requirement_repairs_official_source_from_skill_data():
    user = "查一下 Python 官方文档区别，给出官方来源"
    ref = "[1] 博客说明\n[2] Python 官方文档"
    reply = "官方文档说明了区别。"
    data = {"sources": [
        {"title": "博客", "url": "https://blog.example.com/a", "source": "博客"},
        {"title": "Sorting HOW TO", "url": "https://docs.python.org/3/howto/sorting.html", "source": "Python Docs"},
    ]}

    repair = repair_final_reply("researcher", user, ref, reply, data)

    assert "[2]" in repair
    assert "https://docs.python.org/3/howto/sorting.html" in repair


def test_writer_explicit_listing_without_list_is_repaired():
    user = "整理一下这三条笔记：早睡有助于恢复精力；运动需要循序渐进；记录能让进步被看见。"
    reply = "嗯，你整理得挺清楚的。你是在做自己的笔记整理嘛？"

    repair = repair_final_reply("writer", user, "完整参考文章", reply)

    assert "整理结果：" in repair
    assert "1. 早睡有助于恢复精力" in repair
    assert "2. 运动需要循序渐进" in repair
    assert "3. 记录能让进步被看见" in repair


def test_writer_existing_listing_is_not_repaired():
    user = "整理一下这三条笔记：早睡有助于恢复精力；运动需要循序渐进；记录能让进步被看见。"
    reply = "1. 早睡：给身体恢复时间\n2. 运动：逐步加量\n3. 记录：看见进步"

    assert repair_final_reply("writer", user, "完整参考文章", reply) == ""


def test_writer_bold_paragraphs_are_not_mistaken_for_bullets():
    user = "整理一下这三条笔记：早睡有助于恢复精力；运动需要循序渐进；记录能让进步被看见。"
    reply = "**早睡**——给身体修复时间\n**运动**——循序渐进\n**记录**——看见进步"

    repair = repair_final_reply("writer", user, "完整参考文章", reply)

    assert "1. 早睡有助于恢复精力" in repair


def test_writer_incomplete_listing_is_repaired_from_original_items():
    user = "整理一下这三条笔记：早睡有助于恢复精力；运动需要循序渐进；记录能让进步被看见。"
    reply = "1. 早睡\n2. 运动\n3. 记录——人的记忆……（这里原文没写完）"

    repair = repair_final_reply("writer", user, "被截断的参考文章", reply)

    assert "3. 记录能让进步被看见" in repair


def test_no_explicit_requirement_does_not_repair():
    assert repair_final_reply("coder", "聊聊 Python", "```\ncode\n```", "可以聊聊") == ""
    assert repair_final_reply("writer", "整理一下", "[1] 资料", "整理好了") == ""
