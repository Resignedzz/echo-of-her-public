"""Direct ONNX Runtime background removal — bypass rembg's pooch"""
from PIL import Image
import numpy as np
import onnxruntime as ort
import os

MODEL = os.path.join(os.path.expanduser('~'), '.u2net', 'u2net.onnx')
SRC = r"F:\echo-of-her\assets\pet-avatar.jpg"
DST = r"F:\echo-of-her\assets\pet-avatar-nobg.png"

# Resize for CPU speed
img = Image.open(SRC).convert('RGB')
orig_w, orig_h = img.size

# u2net requires multiples of 32
target_w = 640
ratio = target_w / max(orig_w, orig_h)
new_w = int(orig_w * ratio)
new_h = int(orig_h * ratio)
# Pad to multiple of 32
pad_w = (32 - new_w % 32) % 32
pad_h = (32 - new_h % 32) % 32
new_w += pad_w
new_h += pad_h

print(f"Original: {orig_w}x{orig_h}")
print(f"Model input: {new_w}x{new_h}")

small = img.resize((new_w, new_h), Image.LANCZOS)

# Load model
print(f"Loading model: {MODEL} ({os.path.getsize(MODEL)//1024//1024}MB)")
session = ort.InferenceSession(MODEL, providers=['CPUExecutionProvider'])

# Prepare input: normalize to [0,1], BGR, mean=[0.485,0.456,0.406], std=[0.229,0.224,0.225]
arr = np.array(small).astype(np.float32) / 255.0
arr = arr[:, :, ::-1]  # RGB -> BGR
arr = (arr - np.array([0.485, 0.456, 0.406])) / np.array([0.229, 0.224, 0.225])
arr = np.transpose(arr, (2, 0, 1))[np.newaxis, ...]  # 1,3,H,W

print("Running inference...")
output = session.run(None, {'input': arr})[0][0, 0]  # 1,1,H,W -> H,W

# Resize mask back to original
mask_img = Image.fromarray((output * 255).astype(np.uint8))
mask_img = mask_img.resize((orig_w, orig_h), Image.LANCZOS)
mask = np.array(mask_img) > 127  # binary mask

# Apply to original
orig_rgba = Image.open(SRC).convert('RGBA')
orig_arr = np.array(orig_rgba)
orig_arr[:, :, 3] = np.where(mask, 255, 0)

# Trim
alpha = orig_arr[:, :, 3]
rows = np.any(alpha > 0, axis=1); cols = np.any(alpha > 0, axis=0)
ymin, ymax = rows.nonzero()[0][[0, -1]]
xmin, xmax = cols.nonzero()[0][[0, -1]]
body = alpha[ymin:ymax+1, xmin:xmax+1]

print(f"Body opaque: {(body==255).sum()/body.size*100:.1f}%")
print(f"Body transparent: {(body==0).sum()/body.size*100:.1f}%")

result = Image.fromarray(orig_arr, 'RGBA').crop((xmin, ymin, xmax+1, ymax+1))
result.save(DST, 'PNG', optimize=True)
print(f"Saved: {DST} ({result.size[0]}x{result.size[1]})")
