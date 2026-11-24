import datetime
import pathlib
import re

dist = pathlib.Path(r"F:\echo-of-her\electron-app\dist")
for f in dist.glob("EchoOfHer-Setup*.exe"):
    print("安装包:", f.name, round(f.stat().st_size / 1048576, 1), "MB",
          datetime.datetime.fromtimestamp(f.stat().st_mtime))

r = dist / "win-unpacked" / "resources"
server = (r / "src" / "server.py").read_text(encoding="utf-8")
print("POST /api/llm 在包内:", '@app.post("/api/llm"' in server)
print("GET  /api/llm 在包内:", '@app.get("/api/llm"' in server)
print("memory.js 格式化函数:", "formatProfileValue" in (r / "web" / "memory.js").read_text(encoding="utf-8"))
print("llm.py 热更新:", "def reload_config" in (r / "src" / "llm.py").read_text(encoding="utf-8"))

config = (r / "src" / "config.py").read_text(encoding="utf-8")
voices = re.search(r"VOICES = \{(.*?)\n\}", config, re.S).group(1)
print("包内音色数:", len(re.findall(r"zh-CN-", voices)))
print("index.html 无调试错误条:", "window.onerror" not in (r / "index.html").read_text(encoding="utf-8"))
