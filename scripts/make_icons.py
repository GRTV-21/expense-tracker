"""Draw the app icons (green square with three rising bars) as PNG files.

Standard library only. Run from the repo root:
    .\\.venv\\Scripts\\python.exe scripts\\make_icons.py
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "app" / "web" / "static" / "icons"
GREEN = (15, 110, 92)  # #0F6E5C, the app accent
WHITE = (255, 255, 255)

# Bars in 0..1 coordinates: (center x, top y, alpha). All end at BOTTOM.
BARS = [(0.32, 0.52, 0.65), (0.50, 0.40, 0.82), (0.68, 0.27, 1.0)]
BAR_HALF_WIDTH = 0.065
BOTTOM = 0.73


def rounded_box(px, py, cx, cy, hx, hy, r):
    """Signed distance to a rounded rectangle (negative inside)."""
    qx = abs(px - cx) - hx + r
    qy = abs(py - cy) - hy + r
    outside = math.hypot(max(qx, 0.0), max(qy, 0.0))
    return outside + min(max(qx, qy), 0.0) - r


def draw(size: int, full_bleed: bool) -> bytes:
    rows = []
    for y in range(size):
        row = bytearray([0])  # PNG filter: none
        py = (y + 0.5) / size
        for x in range(size):
            px = (x + 0.5) / size
            # Background: full square (maskable / iOS) or a rounded square.
            if full_bleed:
                bg = 1.0
            else:
                d = rounded_box(px, py, 0.5, 0.5, 0.5, 0.5, 0.22) * size
                bg = min(max(0.5 - d, 0.0), 1.0)
            r, g, b = GREEN
            for cx, top, alpha in BARS:
                hy = (BOTTOM - top) / 2
                d = rounded_box(px, py, cx, top + hy, BAR_HALF_WIDTH, hy, 0.035) * size
                cover = min(max(0.5 - d, 0.0), 1.0) * alpha
                if cover:
                    r = r + (WHITE[0] - r) * cover
                    g = g + (WHITE[1] - g) * cover
                    b = b + (WHITE[2] - b) * cover
            row += bytes((round(r), round(g), round(b), round(bg * 255)))
        rows.append(bytes(row))
    return png(size, b"".join(rows))


def png(size: int, raw: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # 8-bit RGBA
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, size, full in [
        ("icon-192.png", 192, False),
        ("icon-512.png", 512, False),
        ("maskable-512.png", 512, True),
        ("apple-touch-icon.png", 180, True),  # iOS rounds the corners itself
    ]:
        (OUT / name).write_bytes(draw(size, full))
        print("wrote", OUT / name)


if __name__ == "__main__":
    main()
