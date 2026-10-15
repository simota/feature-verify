"""Pixel comparison of a before and an after picture, standard library only.

Decodes non-interlaced 8-bit PNG (grey, RGB, palette, with or without alpha),
the format keyframes.py extracts and browsers and test runners write by
default. Anything else (JPEG, WebP, 16-bit or interlaced PNG) is reported as
unsupported rather than guessed at.

`compare` says whether two pictures hold the same pixels, how many differ and
the box around them; `composite` draws the after picture faded with the
changed pixels and that box in one colour, so a reader sees where the change
is. The diff is derived from hashed evidence and never recorded as evidence
itself: it is recomputed from the files each time.
"""
import struct
import zlib
from pathlib import Path

SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
# Colour of a changed pixel and of the box around the change; unchanged pixels fade towards white.
MARK = (230, 0, 126)
FADE = bytes(255 - (255 - v) * 2 // 5 for v in range(256))
# Above this many pixels the composite is skipped: the page embeds it, and a pure-Python
# encoder would stall the render. The comparison itself still runs.
COMPOSITE_LIMIT = 4_000_000

_cache = {}


class Unsupported(Exception):
    pass


def _chunks(data):
    if not data.startswith(SIGNATURE):
        raise Unsupported("not a PNG")
    pos = len(SIGNATURE)
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        yield kind, data[pos + 8:pos + 8 + length]
        pos += 12 + length


def _unfilter(raw, width, height, bpp):
    stride = width * bpp
    rows, prev, pos = [], bytearray(stride), 0
    for _ in range(height):
        kind, line = raw[pos], bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        if len(line) != stride:
            raise Unsupported("truncated image data")
        if kind == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif kind == 2:
            line = bytearray((a + b) & 255 for a, b in zip(line, prev))
        elif kind == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif kind == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif kind != 0:
            raise Unsupported(f"unknown PNG filter {kind}")
        rows.append(line)
        prev = line
    return rows


def _to_rgba(rows, color, palette, alphas):
    """Each row as RGBA bytes, so pictures of different PNG colour types compare by what they show."""
    out = []
    for line in rows:
        n = len(line) // CHANNELS[color]
        rgba = bytearray(b"\xff" * (n * 4))
        if color == 6:
            rgba[:] = line
        elif color == 2:
            for c in range(3):
                rgba[c::4] = line[c::3]
        elif color in (0, 4):
            grey = line[0::CHANNELS[color]]
            for c in range(3):
                rgba[c::4] = grey
            if color == 4:
                rgba[3::4] = line[1::2]
        else:
            for i, index in enumerate(line):
                if index * 3 + 3 > len(palette):
                    raise Unsupported("palette index out of range")
                rgba[i * 4:i * 4 + 3] = palette[index * 3:index * 3 + 3]
                rgba[i * 4 + 3] = alphas[index] if index < len(alphas) else 255
        out.append(bytes(rgba))
    return out


def decode(path):
    """(width, height, rows of RGBA bytes) of a PNG, cached by path, size and mtime."""
    path = Path(path)
    stat = path.stat()
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    if key not in _cache:
        data = path.read_bytes()
        header, idat, palette, alphas = None, [], b"", b""
        for kind, body in _chunks(data):
            if kind == b"IHDR":
                header = struct.unpack(">IIBBBBB", body[:13])
            elif kind == b"PLTE":
                palette = body
            elif kind == b"tRNS":
                alphas = body
            elif kind == b"IDAT":
                idat.append(body)
            elif kind == b"IEND":
                break
        if not header:
            raise Unsupported("no PNG header")
        width, height, depth, color, _, _, interlace = header
        if depth != 8 or color not in CHANNELS or interlace:
            raise Unsupported(f"PNG with bit depth {depth}, colour type {color}, interlace {interlace}")
        try:
            raw = zlib.decompress(b"".join(idat))
        except zlib.error as exc:
            raise Unsupported(f"corrupt image data: {exc}") from None
        rows = _unfilter(raw, width, height, CHANNELS[color])
        _cache[key] = (width, height, _to_rgba(rows, color, palette, alphas))
    return _cache[key]


def compare(before, after):
    """What differs between two pictures, as a dict with `status`:

    - identical: same size and every pixel the same
    - changed: same size; `changed` pixels of `total` differ inside `box` (x, y, width, height)
    - resized: the sizes differ (`before_size`, `after_size`), so pixels are not compared
    - unsupported: either file is not a PNG this module reads (`reason`)
    """
    try:
        bw, bh, brows = decode(before)
        aw, ah, arows = decode(after)
    except (OSError, Unsupported) as exc:
        return {"status": "unsupported", "reason": str(exc)}
    except (struct.error, IndexError):
        # A file cut short inside a chunk header or the image data.
        return {"status": "unsupported", "reason": "truncated PNG"}
    if (bw, bh) != (aw, ah):
        return {"status": "resized", "before_size": (bw, bh), "after_size": (aw, ah)}
    changed, left, top, right, bottom = 0, aw, ah, -1, -1
    for y, (old, new) in enumerate(zip(brows, arows)):
        if old == new:
            continue
        for x in range(aw):
            if old[x * 4:x * 4 + 4] != new[x * 4:x * 4 + 4]:
                changed += 1
                left, right = min(left, x), max(right, x)
        top, bottom = min(top, y), y
    if not changed:
        return {"status": "identical", "total": aw * ah}
    return {"status": "changed", "changed": changed, "total": aw * ah,
            "box": (left, top, right - left + 1, bottom - top + 1)}


def _png(width, height, rows):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    raw = b"".join(b"\x00" + row for row in rows)
    return (SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def composite(before, after, result=None):
    """PNG bytes of the after picture faded, its changed pixels and the box around them in MARK; None
    when there is no same-size change to draw or the picture is too large to embed."""
    result = result or compare(before, after)
    if result["status"] != "changed" or result["total"] > COMPOSITE_LIMIT:
        return None
    width, height, brows = decode(before)
    arows = decode(after)[2]
    mark = bytes(MARK)
    x0, y0, w, h = result["box"]
    rows = []
    for y, (old, new) in enumerate(zip(brows, arows)):
        rgb = bytearray(width * 3)
        for c in range(3):
            rgb[c::3] = new[c::4]
        rgb = bytearray(rgb.translate(FADE))
        if old != new:
            for x in range(width):
                if old[x * 4:x * 4 + 4] != new[x * 4:x * 4 + 4]:
                    rgb[x * 3:x * 3 + 3] = mark
        if y0 <= y < y0 + h:
            if y in (y0, y0 + h - 1):
                rgb[x0 * 3:(x0 + w) * 3] = mark * w
            else:
                rgb[x0 * 3:x0 * 3 + 3] = mark
                rgb[(x0 + w - 1) * 3:(x0 + w) * 3] = mark
        rows.append(bytes(rgb))
    return _png(width, height, rows)

