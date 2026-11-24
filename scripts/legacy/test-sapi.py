import asyncio
import sys

sys.path.insert(0, r"F:\echo-of-her")

from src import tts


async def main():
    audio = await tts.sapi_synthesize("你好，我在。今天想聊点什么？", mood="happy")
    print("SAPI 字节数:", len(audio))
    print("WAV 头正确:", audio[:4] == b"RIFF" and audio[8:12] == b"WAVE")
    out = r"F:\echo-of-her\tools\sapi-test.wav"
    with open(out, "wb") as f:
        f.write(audio)
    print("已保存:", out)


asyncio.run(main())
