import asyncio
import sys

sys.path.insert(0, r"F:\echo-of-her")

from src import tts


async def main():
    # 模拟 edge-tts 不可用，验证熔断 + SAPI 兜底 + 后续句子直接走本地
    async def broken(*args, **kwargs):
        raise RuntimeError("edge-tts unreachable (simulated)")

    tts._synth_with_retry = broken
    chunks = []
    async for c in tts.tts_stream_sentences("第一句测试。第二句测试。", "zh-CN-XiaoxiaoNeural"):
        chunks.append({k: v for k, v in c.items() if k != "audio"})
        if c.get("audio"):
            import base64
            raw = base64.b64decode(c["audio"])
            print(f"  句子 {c['index']}: format={c['format']} fallback={c['fallback']} RIFF={raw[:4] == b'RIFF'}")
        else:
            print("  无音频:", c)
    print("熔断已触发:", tts._edge_suspended())


asyncio.run(main())
