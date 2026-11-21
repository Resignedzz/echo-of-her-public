import asyncio

from src import llm
from src.skills.skills.writer import WriterSkill
from src.skills.skill_router import WRITER_DELIVERY_RULES


def test_writer_medium_uses_complete_article_token_budget(monkeypatch):
    captured = {}

    def fake_chat_once(messages, model=None, temperature=0.1, max_tokens=512):
        captured["max_tokens"] = max_tokens
        return "## 完整文章\n\n三条笔记都已整理。"

    monkeypatch.setattr(llm, "chat_once", fake_chat_once)
    writer = WriterSkill()
    monkeypatch.setattr(writer, "_get_preference_injection", lambda: "")
    monkeypatch.setattr(writer, "_get_evolution_injection", lambda: "")
    monkeypatch.setattr(writer, "_get_growth_injection", lambda: "")

    article = asyncio.run(writer._generate_article(
        topic="整理三条笔记",
        style="popular_science",
        length="medium",
        materials="早睡；运动；记录",
        language="中文",
    ))

    assert "三条笔记都已整理" in article
    assert captured["max_tokens"] == 1536


def test_writer_reply_rules_reject_false_praise_and_followup_questions():
    assert "直接交付整理结果" in WRITER_DELIVERY_RULES
    assert "不要说“你已经整理好了”" in WRITER_DELIVERY_RULES
    assert "不要在结果后追问用途或询问是否继续" in WRITER_DELIVERY_RULES
