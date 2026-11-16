"""pytest 公共配置：把项目根目录加入 sys.path，便于直接 `pytest` 或 `python -m pytest` 都能 `import src`。

安全约束（整套测试通用）：
- 只通过 fastapi.testclient.TestClient 直接调用 app，不启动 uvicorn、不占用端口。
- 不使用 `with TestClient(app)`，因此不会触发 lifespan；学习调度器等后台循环不会启动。
- 测试中涉及外部服务的路径（AutoGLM / DeepSeek / SerpAPI / Edge-TTS）均被 monkeypatch 成哨兵，
  不会发出真实网络请求。
"""
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
