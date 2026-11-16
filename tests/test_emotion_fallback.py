"""情绪感知在 AutoGLM 未配置时必须快速失败，且绝不发起网络请求。

做法：config 会自动读取 .env，环境里可能已配置 AUTOGLM_SECRET，所以测试里直接
monkeypatch `src.emotion.AUTOGLM_SECRET` 为空；同时把 `urllib.request.urlopen` 和
`_get_autoglm_token` 替换成"一旦被调用就报错"的哨兵，证明错误分支在触网之前返回。
"""
import src.emotion as emotion


def _fail_if_called(*args, **kwargs):
    raise AssertionError("AUTOGLM_SECRET 为空时不应发起任何网络请求")


def test_empty_secret_returns_readable_error(monkeypatch):
    monkeypatch.setattr(emotion, "AUTOGLM_SECRET", "")
    monkeypatch.setattr(emotion.urllib.request, "urlopen", _fail_if_called)
    monkeypatch.setattr(emotion, "_get_autoglm_token", _fail_if_called)

    result = emotion.capture_and_analyze("测试提示词")

    assert isinstance(result, dict)
    assert set(result) == {"error"}
    assert isinstance(result["error"], str) and result["error"].strip()
    assert "AUTOGLM_SECRET" in result["error"]


def test_empty_secret_does_not_touch_network(monkeypatch):
    calls = []

    def _record(*args, **kwargs):
        calls.append(args)
        raise AssertionError("不应发起网络请求")

    monkeypatch.setattr(emotion, "AUTOGLM_SECRET", "")
    monkeypatch.setattr(emotion.urllib.request, "urlopen", _record)
    monkeypatch.setattr(emotion, "_get_autoglm_token", _record)

    result = emotion.capture_and_analyze()

    assert "error" in result
    assert calls == []
