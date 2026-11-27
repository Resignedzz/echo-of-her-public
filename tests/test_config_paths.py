"""数据目录推断与旧库迁移导入的单元测试。

覆盖三件事：
1. 安装态/开发态判定不依赖运行环境（用假的可执行文件路径模拟）；
2. 数据目录与数据库路径的优先级（环境变量 > 安装态用户目录 > 开发态项目目录）；
3. 旧库导入是"整库覆盖 + 先备份"，不破坏现有数据且可回滚。
"""
import os
import sqlite3

import pytest

from src import config, db


# ─── 安装态判定 ────────────────────────────────────────

def test_is_packaged_detects_bundled_runtime(tmp_path):
    base = tmp_path / "resources"
    exe = base / "runtime" / "python" / "python.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    assert config.is_packaged(base_dir=base, executable=exe) is True


def test_is_packaged_false_for_dev_layout(tmp_path):
    base = tmp_path / "project"
    exe = tmp_path / "python.exe"
    exe.write_bytes(b"")
    assert config.is_packaged(base_dir=base, executable=exe) is False


def test_is_packaged_detects_marker_file(tmp_path):
    base = tmp_path / "install"
    base.mkdir()
    (base / "首次使用说明.txt").write_text("stub", encoding="utf-8")
    exe = tmp_path / "python.exe"
    exe.write_bytes(b"")
    assert config.is_packaged(base_dir=base, executable=exe) is True


# ─── 数据目录解析 ──────────────────────────────────────

def test_resolve_data_dir_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("ECHO_DATA_DIR", str(tmp_path / "custom"))
    assert config.resolve_data_dir(base_dir=tmp_path, packaged=True) == tmp_path / "custom"


def test_resolve_data_dir_packaged_uses_appdata(tmp_path, monkeypatch):
    monkeypatch.delenv("ECHO_DATA_DIR", raising=False)
    got = config.resolve_data_dir(
        base_dir=tmp_path, packaged=True, appdata=str(tmp_path / "AppData")
    )
    assert got == tmp_path / "AppData" / "echo-of-her"


def test_resolve_data_dir_dev_uses_project_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("ECHO_DATA_DIR", raising=False)
    assert config.resolve_data_dir(base_dir=tmp_path, packaged=False) == tmp_path


# ─── 数据库路径解析 ────────────────────────────────────

def test_resolve_db_path_dev(tmp_path, monkeypatch):
    monkeypatch.delenv("ECHO_DB_PATH", raising=False)
    assert config.resolve_db_path(base_dir=tmp_path, packaged=False) == tmp_path / "echo.db"


def test_resolve_db_path_packaged_uses_data_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("ECHO_DB_PATH", raising=False)
    got = config.resolve_db_path(
        base_dir=tmp_path, data_dir=tmp_path / "data", packaged=True
    )
    assert got == tmp_path / "data" / "echo.db"


def test_resolve_db_path_env_override_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("ECHO_DB_PATH", str(tmp_path / "x.db"))
    assert config.resolve_db_path(base_dir=tmp_path, packaged=False) == tmp_path / "x.db"


# ─── .env 读取 ─────────────────────────────────────────

def test_read_env_file_strips_quotes_and_comments(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        "# 注释\nDEEPSEEK_API_KEY=\"sk-abc\"\n\nLLM_BACKEND='deepseek'\n",
        encoding="utf-8",
    )
    data = config._read_env_file(env)
    assert data == {"DEEPSEEK_API_KEY": "sk-abc", "LLM_BACKEND": "deepseek"}


def test_read_env_file_missing_returns_empty(tmp_path):
    assert config._read_env_file(tmp_path / "nope.env") == {}


# ─── 旧库位置解析 ──────────────────────────────────────

def test_resolve_legacy_prefers_install_dir(tmp_path):
    install = tmp_path / "install"
    data = tmp_path / "data"
    install.mkdir()
    (install / "echo.db").write_bytes(b"x")
    got = config.resolve_legacy_db_path(
        base_dir=install, data_dir=data, db_path=data / "echo.db"
    )
    assert got == (install / "echo.db").resolve()


def test_resolve_legacy_falls_back_to_staged_copy(tmp_path):
    install = tmp_path / "install"
    data = tmp_path / "data"
    staged = data / "legacy" / "echo.db"
    staged.parent.mkdir(parents=True)
    staged.write_bytes(b"x")
    got = config.resolve_legacy_db_path(
        base_dir=install, data_dir=data, db_path=data / "echo.db"
    )
    assert got == staged.resolve()


def test_resolve_legacy_ignores_current_db(tmp_path):
    install = tmp_path / "install"
    install.mkdir()
    (install / "echo.db").write_bytes(b"x")
    got = config.resolve_legacy_db_path(
        base_dir=install, data_dir=install, db_path=install / "echo.db"
    )
    assert got is None


def test_resolve_legacy_none_when_absent(tmp_path):
    assert config.resolve_legacy_db_path(
        base_dir=tmp_path / "install",
        data_dir=tmp_path / "data",
        db_path=tmp_path / "data" / "echo.db",
    ) is None


# ─── 旧库导入 ──────────────────────────────────────────

def _make_db(path, content):
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, content TEXT)")
    conn.execute("INSERT INTO messages (content) VALUES (?)", (content,))
    conn.commit()
    conn.close()


def test_import_database_overwrites_target_and_keeps_backup(tmp_path, monkeypatch):
    target = tmp_path / "target.db"
    legacy = tmp_path / "legacy.db"
    _make_db(target, "新记忆")
    _make_db(legacy, "旧记忆")
    monkeypatch.setattr(db, "DB_PATH", target)

    backup = db.import_database(legacy)

    assert backup.startswith(str(target) + ".bak-")
    assert os.path.exists(backup)
    assert db.messages_total() == 1
    conn = sqlite3.connect(str(target))
    try:
        row = conn.execute("SELECT content FROM messages").fetchone()
    finally:
        conn.close()
    assert row[0] == "旧记忆"


def test_import_database_creates_missing_target(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy.db"
    _make_db(legacy, "旧记忆")
    target = tmp_path / "new.db"
    monkeypatch.setattr(db, "DB_PATH", target)

    backup = db.import_database(legacy)

    assert backup == ""
    assert db.messages_total() == 1


def test_import_database_missing_legacy_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "target.db")
    with pytest.raises(FileNotFoundError):
        db.import_database(tmp_path / "missing.db")


def test_messages_total_missing_table_returns_zero(tmp_path, monkeypatch):
    path = tmp_path / "empty.db"
    sqlite3.connect(str(path)).close()
    monkeypatch.setattr(db, "DB_PATH", path)
    assert db.messages_total() == 0


def test_user_messages_total_ignores_assistant_greeting(tmp_path, monkeypatch):
    path = tmp_path / "greet.db"
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, role TEXT, content TEXT)")
    conn.execute("INSERT INTO messages (role, content) VALUES ('assistant', '初次见面')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    assert db.user_messages_total() == 0
    assert db.messages_total() == 1
