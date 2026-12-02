"""exporter 技能：把上一步结果落成本地文件，并限制在导出目录内。"""
import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from src.server import app
from src.skills.base_skill import SkillContext, SkillResult
from src.skills.skills.exporter import ExportSkill


def _ctx(user_input: str, output: str = "") -> SkillContext:
    ctx = SkillContext(user_input=user_input)
    if output:
        ctx.extra["prev_results"] = {
            "step_write": SkillResult(success=True, output=output),
        }
    return ctx


def test_export_writes_markdown(tmp_path, monkeypatch):
    monkeypatch.setenv("ECHO_EXPORT_DIR", str(tmp_path))
    result = asyncio.run(ExportSkill()._execute(
        _ctx("帮我整理一份出行方案并保存成文件", "# 出行方案\n\n1. 高铁\n2. 换乘"),
        title="银川到北京出行方案",
    ))

    assert result.success
    path = Path(result.data["artifact"]["path"])
    assert path.exists()
    assert path.parent == tmp_path.resolve()
    body = path.read_text(encoding="utf-8")
    assert "出行方案" in body and "高铁" in body


def test_export_requires_content(tmp_path, monkeypatch):
    monkeypatch.setenv("ECHO_EXPORT_DIR", str(tmp_path))
    result = asyncio.run(ExportSkill()._execute(_ctx("存成文件")))
    assert not result.success
    assert "没有可保存的内容" in result.error


def test_export_filename_sanitized(tmp_path, monkeypatch):
    monkeypatch.setenv("ECHO_EXPORT_DIR", str(tmp_path))
    result = asyncio.run(ExportSkill()._execute(
        _ctx("保存成文件", "正文内容"), title="../../evil:name?",
    ))
    assert result.success
    path = Path(result.data["artifact"]["path"])
    assert path.parent == tmp_path.resolve()
    assert ".." not in path.name and ":" not in path.name and "?" not in path.name


def test_export_calendar(tmp_path, monkeypatch):
    monkeypatch.setenv("ECHO_EXPORT_DIR", str(tmp_path))
    result = asyncio.run(ExportSkill()._execute(
        SkillContext(user_input="生成日程"),
        format="calendar",
        title="银川出行",
        events=[{"title": "去北京", "start": "2026-12-02 09:00", "location": "银川站"}],
    ))

    assert result.success
    path = Path(result.data["artifact"]["path"])
    assert path.suffix == ".ics"
    body = path.read_text(encoding="utf-8")
    assert "BEGIN:VCALENDAR" in body
    assert "DTSTART:20261202T090000" in body
    assert "SUMMARY:去北京" in body


def test_export_calendar_requires_time(tmp_path, monkeypatch):
    monkeypatch.setenv("ECHO_EXPORT_DIR", str(tmp_path))
    result = asyncio.run(ExportSkill()._execute(
        SkillContext(user_input="帮我生成日程"), format="calendar",
    ))
    assert not result.success
    assert "日期和时间" in result.error


def test_events_from_text_parses_tomorrow():
    from src.skills.skills.exporter import _events_from_text

    events = _events_from_text("提醒我明天下午3点去见客户")
    assert len(events) == 1
    assert events[0]["start"].endswith("15:00")


def test_ics_escapes_special_chars(tmp_path, monkeypatch):
    monkeypatch.setenv("ECHO_EXPORT_DIR", str(tmp_path))
    result = asyncio.run(ExportSkill()._execute(
        SkillContext(user_input="生成日程"),
        format="calendar",
        events=[{"title": "A,B;C", "start": "2026-12-02"}],
    ))
    assert result.success
    body = Path(result.data["artifact"]["path"]).read_text(encoding="utf-8")
    assert "SUMMARY:A\\,B\\;C" in body


def test_relative_date_beats_planner_events(tmp_path, monkeypatch):
    import datetime as dt

    monkeypatch.setenv("ECHO_EXPORT_DIR", str(tmp_path))
    result = asyncio.run(ExportSkill()._execute(
        SkillContext(user_input="提醒我明天上午9点出发，生成日程"),
        format="calendar",
        events=[{"title": "错的日期", "start": "2026-06-10 09:00"}],
    ))

    assert result.success
    path = Path(result.data["artifact"]["path"])
    raw = path.read_bytes()
    assert b"\r\r\n" not in raw
    tomorrow = dt.date.today() + dt.timedelta(days=1)
    assert f"DTSTART:{tomorrow:%Y%m%d}T090000" in raw.decode("utf-8")


def test_open_rejects_path_outside_export_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("ECHO_EXPORT_DIR", str(tmp_path))
    client = TestClient(app)
    resp = client.post("/api/files/open", json={"path": str(tmp_path.parent / "other.md")})
    assert resp.status_code == 403


def test_open_missing_file_returns_404(tmp_path, monkeypatch):
    monkeypatch.setenv("ECHO_EXPORT_DIR", str(tmp_path))
    client = TestClient(app)
    resp = client.post("/api/files/open", json={"path": str(tmp_path / "nope.md")})
    assert resp.status_code == 404
