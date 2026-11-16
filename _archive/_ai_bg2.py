"""AI background removal using u2netp with manual session setup (bypass pooch)"""
from PIL import Image
import numpy as np
import onnxruntime as ort
import os

MODEL_PATH = os.path.join(os.path.expanduser('~'), '.u2net', 'u2netp.onnx')
SRC = r"F:\echo-of-her\assets\pet-avatar.jpg"
DST = r"F:\echo-of-her\assets\pet-avatar-nobg.png"

# rembg BaseSession doesn't need pooch — just set model path directly
from rembg.sessions.u2net import U2netSession

# Override class method to use local model
class LocalU2netpSession(U2netSession):
    @classmethod
    def download_models(cls, *args, **kwargs):
        return MODEL_PATH

session = LocalU2netpSession('u2netp')
print(f"Model loaded: {MODEL_PATH}")

# Use rembg's remove function but with our session
from rembg.bg import remove

img = Image.open(SRC).convert('RGB')
print(f"Input: {img.size[0]}x{img.size[1]}")

result = remove(img, session=session)
print(f"Output: {result.size[0]}x{result.size[1]}")

alpha = np.array(result)[:,:,3] if result.mode == 'RGBA' else np.array(result)
if len(alpha.shape) == 3:
    alpha = alpha[:,:,3]
rows = np.any(alpha>0, axis=1); cols = np.any(alpha>0, axis=0)
ymin, ymax = rows.nonzero()[0][[0,-1]]
xmin, xmax = cols.nonzero()[0][[0,-1]]
body = alpha[ymin:ymax+1, xmin:xmax+1]
print(f"Body opaque: {(body==255).sum()/body.size*100:.1f}%")
print(f"Body transparent: {(body==0).sum()/body.size*100:.1f}%")

result_rgba = result.convert('RGBA')
cropped = result_rgba.crop((xmin, ymin, xmax+1, ymax+1))
cropped.save(DST, 'PNG', optimize=True)
print(f"Saved: {DST} ({cropped.size[0]}x{cropped.size[1]})")
