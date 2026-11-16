"""API 冒烟测试：app 可导入、首页与前端静态资源可达、若干无副作用 GET 接口可用。

为什么不启动后台任务 / 不连外部服务：
- `import src.server` 只在模块层创建 FastAPI app、注册路由与静态目录挂载；
  lifespan（db.init_db / 加载技能 / 启动学习调度器）不会被 import 触发。
- 这里使用 `TestClient(app)` 但**不使用 with 上下文**：Starlette 仅在 `with TestClient(...)`
  时执行 lifespan，所以学习调度器的后台协程不会启动，也不会打开摄像头或访问 LLM。
"""
import pytest
from fastapi.testclient import TestClient

from src.server import app


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def test_app_importable():
    assert app.title == "Echo of Her"
    assert any(getattr(r, "path", "") == "/api/voices" for r in app.routes)


def test_index_returns_html(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"].lower()
    assert "<html" in resp.text.lower()


def test_camera_manager_js_has_javascript_mime(client):
    # 回归点：MIME 若错成 text/plain，浏览器加载 ES module 会失败
    resp = client.get("/web/camera-manager.js")
    assert resp.status_code == 200
    assert "javascript" in resp.headers["content-type"].lower()


def test_voices_endpoint(client):
    resp = client.get("/api/voices")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, dict) and data
    assert data.get("xiaoxiao") == "zh-CN-XiaoxiaoNeural"


def test_llm_info_endpoint(client):
    # 仅返回后端选择信息，不发起请求
    resp = client.get("/api/llm")
    assert resp.status_code == 200
    data = resp.json()
    assert data.get("backend") in ("deepseek", "ollama")
    assert "model" in data


def test_emotion_state_endpoint(client):
    # 读取内存中的情绪快照，无 IO、无副作用
    resp = client.get("/api/emotion")
    assert resp.status_code == 200
    data = resp.json()
    assert {"mood", "timestamp"}.issubset(data)
