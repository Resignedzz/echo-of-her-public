"""Generate ICO with heart shape using PNG format"""
import struct
import zlib
import os

OUT = r"F:\echo-of-her\assets\icons\app.ico"
os.makedirs(os.path.dirname(OUT), exist_ok=True)

W, H = 32, 32

# ── Build PNG with RGBA pixels ──
# Heart curve: (x²+y²-1)³ - x²y³ ≤ 0

def filter_none(b):
    return b'\x00' + b'\xff' + b'\xff' + b'\x00'

def paeth(a, b, c):
    p = a + b - c
    pa = abs(p - a); pb = abs(p - b); pc = abs(p - c)
    return a if pa <= pb and pa <= pc else (b if pb <= pc else c)

raw = b''
prev_row = None
for y in range(H):
    row = b''
    for x in range(W):
        # Normalize: center at (16,12), scale ~13
        px = (x - 16) / 13.0
        py = (y - 9) / 13.0
        
        # True heart curve
        v = (px*px + py*py - 1)**3 - px*px * py*py*py
        
        if v <= 0.05:
            # Inside heart: pink gradient
            dist = abs(v) / 0.3
            dist = min(dist, 1)
            r = int(235 - dist * 80)
            g = int(110 - dist * 100)
            b = int(180 - dist * 100)
            a = 255
        else:
            r = g = b = a = 0
        row += struct.pack('BBBB', r, g, b, a)
    
    # Filter byte + filtered row
    raw += b'\x01'  # sub filter
    filtered = bytes([row[0], row[1], row[2], row[3]])  # first pixel raw
    for i in range(4, len(row)):
        filtered += bytes([(row[i] - row[i-4]) & 0xff])
    raw += filtered

def chunk(ctype, data):
    c = ctype + data
    return struct.pack('>I', len(data)) + c + struct.pack('>I', zlib.crc32(c) & 0xffffffff)

# PNG signature
png = b'\x89PNG\r\n\x1a\n'
# IHDR
png += chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 6, 0, 0, 0))
# IDAT
compressed = zlib.compress(raw)
png += chunk(b'IDAT', compressed)
# IEND
png += chunk(b'IEND', b'')

# ── Wrap in ICO ──
ico = struct.pack('<HHH', 0, 1, 1)  # reserved, type=1, count=1
img_offset = 6 + 16
ico += struct.pack('<BBBBHHII', W, H, 0, 0, 1, 32, len(png), img_offset)
ico += png

with open(OUT, 'wb') as f:
    f.write(ico)
print(f"Created: {OUT} ({len(ico)} bytes)")
