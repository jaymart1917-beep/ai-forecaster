"""Draws assets/ai-forecaster.ico with the standard library: a rising line on a blue tile, like the logo in the app."""
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "assets" / "ai-forecaster.ico"
LINE = ((14, 46), (27, 34), (36, 40), (50, 20))


def distance(x, y, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0, min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy)))
    return ((x - a[0] - t * dx) ** 2 + (y - a[1] - t * dy) ** 2) ** .5


def cover(d, scale):
    """How much of the pixel is inside a shape whose edge is d away. Gives smooth edges."""
    return max(0, min(1, .5 - d * scale))


def pixel(x, y, scale):
    cx, cy = min(max(x, 16), 48), min(max(y, 16), 48)
    tile = cover(((x - cx) ** 2 + (y - cy) ** 2) ** .5 - 14, scale)
    white = max(cover(min(distance(x, y, a, b) for a, b in zip(LINE, LINE[1:])) - 2.5, scale), cover(((x - 50) ** 2 + (y - 20) ** 2) ** .5 - 5.5, scale))
    return (*(round(c + (255 - c) * white) for c in (37, 99, 217)), round(255 * tile))


def png(n):
    s = n / 64
    raw = b"".join(b"\0" + bytes(v for x in range(n) for v in pixel((x + .5) / s, (y + .5) / s, s)) for y in range(n))
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


if __name__ == "__main__":
    sizes = (16, 24, 32, 48, 64, 128, 256)
    images, offset, index = [png(n) for n in sizes], 6 + 16 * 7, b""
    for n, img in zip(sizes, images):
        index += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(img), offset)
        offset += len(img)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_bytes(struct.pack("<HHH", 0, 1, len(sizes)) + index + b"".join(images))
    print(f"Wrote {OUT}")
