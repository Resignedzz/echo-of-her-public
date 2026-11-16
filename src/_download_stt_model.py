"""Download sherpa-onnx Chinese zipformer model"""
import os, urllib.request, shutil, sys

# Model files needed for Chinese zipformer transducer
base_url = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-zipformer-zh-14M-2023-02-21"

files = [
    "encoder-epoch-99-avg-1.onnx",
    "decoder-epoch-99-avg-1.onnx", 
    "joiner-epoch-99-avg-1.onnx",
    "tokens.txt",
]

model_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stt_model")
os.makedirs(model_dir, exist_ok=True)

for fname in files:
    local = os.path.join(model_dir, fname)
    if os.path.exists(local):
        size = os.path.getsize(local)
        print(f"  ✓ {fname} ({size/1024/1024:.1f}MB)")
        continue
    
    url = f"{base_url}/{fname}"
    print(f"  ↓ {fname} ...", end=" ", flush=True)
    try:
        urllib.request.urlretrieve(url, local)
        size = os.path.getsize(local)
        print(f"OK ({size/1024/1024:.1f}MB)")
    except Exception as e:
        print(f"FAILED: {e}")
        sys.exit(1)

print(f"\n✅ All models downloaded to {model_dir}")
