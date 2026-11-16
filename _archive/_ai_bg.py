"""AI background removal with u2netp (320x320 fixed input)"""
from PIL import Image
import numpy as np
import onnxruntime as ort
import os, io

MODEL = os.path.join(os.path.expanduser('~'), '.u2net', 'u2netp.onnx')
SRC = r"F:\echo-of-her\assets\pet-avatar.jpg"
DST = r"F:\echo-of-her\assets\pet-avatar-nobg.png"

img = Image.open(SRC).convert('RGB')
orig_w, orig_h = img.size
print(f"Original: {orig_w}x{orig_h}")

# u2netp needs 320x320
SIZE = 320
small = img.resize((SIZE, SIZE), Image.LANCZOS)

print(f"Loading model ({os.path.getsize(MODEL)//1024}KB)...")
session = ort.InferenceSession(MODEL, providers=['CPUExecutionProvider'])

mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
arr = np.array(small, dtype=np.float32) / 255.0
arr = arr[:, :, ::-1]
arr = (arr - mean) / std
arr = np.transpose(arr, (2, 0, 1))[np.newaxis, ...]

print(f"Input shape: {arr.shape}, dtype: {arr.dtype}")
print("Running AI inference...")
output = session.run(None, {'input.1': arr})[0][0, 0]
print(f"Output shape: {output.shape}")

# Resize mask back to original
mask_img = Image.fromarray((output * 255).astype(np.uint8))
mask_img = mask_img.resize((orig_w, orig_h), Image.LANCZOS)
mask = np.array(mask_img) > 127

# Apply to original
orig_rgba = Image.open(SRC).convert('RGBA')
orig_arr = np.array(orig_rgba)
orig_arr[:, :, 3] = np.where(mask, 255, 0)

# Trim
alpha = orig_arr[:, :, 3]
rows = np.any(alpha > 0, axis=1)
cols = np.any(alpha > 0, axis=0)
ymin, ymax = rows.nonzero()[0][[0, -1]]
xmin, xmax = cols.nonzero()[0][[0, -1]]
body = alpha[ymin:ymax+1, xmin:xmax+1]

print(f"Body opaque: {(body==255).sum()/body.size*100:.1f}%")
print(f"Body transparent: {(body==0).sum()/body.size*100:.1f}%")

result = Image.fromarray(orig_arr, 'RGBA').crop((xmin, ymin, xmax+1, ymax+1))
result.save(DST, 'PNG', optimize=True)
fsize_kb = len(open(DST, 'rb').read()) / 1024
print(f"Saved: {DST} ({result.size[0]}x{result.size[1]}, {fsize_kb:.0f}KB)")
