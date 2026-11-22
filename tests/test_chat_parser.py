"""chat_parser 回归：WeChatMsg txt 解析不应因 datetime 作用域崩溃。"""
from src.chat_parser import parse_file


def test_parse_wechatmsg_txt_reports_style(tmp_path):
    log = tmp_path / "chat.txt"
    log.write_text(
        "2026-10-10 20:00:00 小夏\n"
        "你回来了\n"
        "2026-10-10 20:01:12 阿树\n"
        "刚下班\n"
        "2026-10-10 20:02:30 小夏\n"
        "先喝口水\n",
        encoding="utf-8",
    )

    result = parse_file(str(log), "小夏", "wechatmsg_txt")

    assert result["total_messages"] == 3
    assert result["target_messages"] == 2
    assert result["style_analysis"]["avg_reply_seconds"] == 75
