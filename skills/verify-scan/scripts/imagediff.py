"""Pixel comparison of a before and an after picture, standard library only.

Decodes non-interlaced 8-bit PNG (grey, RGB, palette, with or without alpha),
the format keyframes.py extracts and browsers and test runners write by
default. Anything else (JPEG, WebP, 16-bit or interlaced PNG) is reported as
unsupported rather than guessed at.

`compare` says whether two pictures hold the same pixels, how many differ, the
box around them and the separate regions they fall into; `composite` draws the after picture faded with the
changed pixels and that box in one colour, so a reader sees where the change
is. The diff is derived from hashed evidence and never recorded as evidence
itself: it is recomputed from the files each time.
"""
import struct
import sys
import zlib
from pathlib import Path

SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
BIT_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
# Colour of a changed pixel and of the box around the change; unchanged pixels fade towards white.
MARK = (230, 0, 126)
FADE = bytes(255 - (255 - v) * 2 // 5 for v in range(256))
# Above this many pixels the composite is skipped: the page embeds it, and a pure-Python
# encoder would stall the render. The comparison itself still runs.
COMPOSITE_LIMIT = 4_000_000
# Changed pixels are grouped on a grid of CELL-pixel squares; squares up to REACH squares apart join one
# region, so the glyphs of one changed label are one region and two changes far apart are two.
CELL = 8
REACH = 2
# A region of fewer changed pixels is left unmarked as noise (antialiasing, a cursor blink) unless it is
# the largest one; past MAX_REGIONS only the largest are marked. Every changed pixel still counts in
# `changed` and `box`, and the composite still draws it.
MIN_REGION_PIXELS = 4
MAX_REGIONS = 12

_cache = {}


class Unsupported(Exception):
    pass


class Corrupt(Unsupported):
    """A recognized PNG violates its format, rather than using a valid unsupported encoding."""


def _chunks(data):
    if not data.startswith(SIGNATURE):
        raise Unsupported("not a PNG")
    pos = len(SIGNATURE)
    while pos < len(data):
        if pos + 12 > len(data):
            raise Corrupt("truncated PNG chunk")
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        end = pos + 12 + length
        if end > len(data):
            raise Corrupt("truncated PNG chunk")
        body = data[pos + 8:end - 4]
        checksum, = struct.unpack(">I", data[end - 4:end])
        if checksum != zlib.crc32(kind + body):
            raise Corrupt("PNG chunk checksum mismatch")
        yield kind, body
        pos = end


def _header(body):
    if len(body) != 13:
        raise Corrupt("invalid PNG header")
    header = struct.unpack(">IIBBBBB", body)
    width, height, depth, color, compression, filtering, interlace = header
    # PNG 3e, 11.2.1: invalid headers must not take the valid-but-unsupported
    # route, which still allows a human to review a 16-bit or Adam7 capture.
    if not 0 < width < 2 ** 31 or not 0 < height < 2 ** 31:
        raise Corrupt("invalid PNG dimensions")
    if depth not in BIT_DEPTHS.get(color, ()):
        raise Corrupt(f"invalid PNG bit depth {depth} for colour type {color}")
    if compression != 0 or filtering != 0:
        raise Corrupt(f"invalid PNG compression method {compression} or filter method {filtering}")
    if interlace not in (0, 1):
        raise Corrupt(f"invalid PNG interlace method {interlace}")
    return header


def _unfilter(raw, width, height, bpp):
    stride = width * bpp
    rows, prev, pos = [], bytearray(stride), 0
    for _ in range(height):
        kind, line = raw[pos], bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        if len(line) != stride:
            raise Corrupt("truncated image data")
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
            raise Corrupt(f"unknown PNG filter {kind}")
        rows.append(line)
        prev = line
    return rows


def _to_rgba(rows, color, palette, alphas):
    """Each row as RGBA bytes, so pictures of different PNG colour types compare by what they show."""
    transparent = None
    if alphas and color in (0, 2):
        if len(alphas) != CHANNELS[color] * 2:
            raise Corrupt("invalid PNG transparency key length")
        # tRNS stores two bytes per sample even at depth 8. PNG requires unused high bits to be
        # masked, so the low bytes name the one grey value or RGB triple whose alpha is zero.
        transparent = alphas[1::2]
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
                    raise Corrupt("palette index out of range")
                rgba[i * 4:i * 4 + 3] = palette[index * 3:index * 3 + 3]
                rgba[i * 4 + 3] = alphas[index] if index < len(alphas) else 255
        if transparent is not None:
            bpp = CHANNELS[color]
            for i in range(n):
                if line[i * bpp:(i + 1) * bpp] == transparent:
                    rgba[i * 4 + 3] = 0
        out.append(bytes(rgba))
    return out


def decode(path):
    """(width, height, rows of RGBA bytes) of a PNG, cached by path, size and mtime."""
    path = Path(path)
    stat = path.stat()
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    if key not in _cache:
        data = path.read_bytes()
        header, idat, palette, alphas, ended = None, [], b"", b"", False
        for kind, body in _chunks(data):
            if kind == b"IHDR":
                if header is not None:
                    raise Corrupt("invalid PNG header")
                header = _header(body)
            elif header is None:
                raise Corrupt("PNG header must be the first chunk")
            elif kind == b"PLTE":
                palette = body
            elif kind == b"tRNS":
                alphas = body
            elif kind == b"IDAT":
                idat.append(body)
            elif kind == b"IEND":
                if body:
                    raise Corrupt("invalid PNG end chunk")
                ended = True
                break
            elif not kind[0] & 0x20:
                raise Unsupported("unknown critical PNG chunk")
        if not header:
            raise Corrupt("no PNG header")
        if not ended:
            raise Corrupt("missing PNG end chunk")
        width, height, depth, color, _, _, interlace = header
        if depth != 8 or interlace:
            raise Unsupported(f"PNG with bit depth {depth}, colour type {color}, interlace {interlace}")
        expected = height * (1 + width * CHANNELS[color])
        try:
            inflater = zlib.decompressobj()
            # One overflow-detection byte bounds expansion by what these scanlines can hold. Very
            # large dimensions need no allocation unless the stream really contains that much data.
            raw = inflater.decompress(b"".join(idat), min(expected + 1, sys.maxsize))
        except zlib.error as exc:
            raise Corrupt(f"corrupt image data: {exc}") from None
        if len(raw) != expected or not inflater.eof or inflater.unconsumed_tail:
            raise Corrupt("PNG image data does not match its dimensions or is truncated")
        # PNG permits unused bytes after the final zlib stream; they are not pixel data.
        # Check the entire raw size before _unfilter allocates even its first full-width row.
        rows = _unfilter(raw, width, height, CHANNELS[color])
        _cache[key] = (width, height, _to_rgba(rows, color, palette, alphas))
    return _cache[key]


def _visible(row):
    """RGBA for comparison: colour under zero alpha is invisible, without changing decoded data."""
    alphas = row[3::4]
    if 0 not in alphas:
        return row
    visible = bytearray(row)
    for x, alpha in enumerate(alphas):
        if alpha == 0:
            visible[x * 4:x * 4 + 3] = b"\x00\x00\x00"
    return bytes(visible)


def compare(before, after):
    """What differs between two pictures, as a dict with `status`:

    - identical: same size and every pixel the same
    - changed: same `size`; `changed` pixels of `total` differ inside `box` (x, y, width, height); `regions`
      lists the separate places they differ as (x, y, width, height, changed pixels), top to bottom and
      left to right, and `unmarked` counts the regions too small or too many to list
    - resized: the sizes differ (`before_size`, `after_size`), so pixels are not compared
    - unsupported: either file is not a PNG this module reads (`reason`); `invalid`
      is true only for known corruption, never for a valid unsupported encoding
    """
    try:
        bw, bh, brows = decode(before)
        aw, ah, arows = decode(after)
    except Corrupt as exc:
        return {"status": "unsupported", "reason": str(exc), "invalid": True}
    except (OSError, Unsupported) as exc:
        return {"status": "unsupported", "reason": str(exc)}
    except (struct.error, IndexError):
        # A file cut short inside a chunk header or the image data.
        return {"status": "unsupported", "reason": "truncated PNG", "invalid": True}
    if (bw, bh) != (aw, ah):
        return {"status": "resized", "before_size": (bw, bh), "after_size": (aw, ah)}
    changed, left, top, right, bottom = 0, aw, ah, -1, -1
    cells = {}
    for y, (old, new) in enumerate(zip(brows, arows)):
        if old == new:
            continue
        old, new = _visible(old), _visible(new)
        if old == new:
            continue
        # One grid cell's span of the row at a time: an unchanged span is skipped whole, and a changed
        # one updates its cell once.
        for x0 in range(0, aw, CELL):
            x1 = min(aw, x0 + CELL)
            if old[x0 * 4:x1 * 4] == new[x0 * 4:x1 * 4]:
                continue
            xs = [x for x in range(x0, x1) if old[x * 4:x * 4 + 4] != new[x * 4:x * 4 + 4]]
            changed += len(xs)
            left, right = min(left, xs[0]), max(right, xs[-1])
            cell = cells.get((x0 // CELL, y // CELL))
            if cell is None:
                cells[(x0 // CELL, y // CELL)] = [len(xs), xs[0], y, xs[-1], y]
            else:
                cell[0] += len(xs)
                cell[1], cell[3], cell[4] = min(cell[1], xs[0]), max(cell[3], xs[-1]), y
        top, bottom = min(top, y), y
    if not changed:
        return {"status": "identical", "total": aw * ah}
    regions, unmarked = _regions(cells)
    return {"status": "changed", "changed": changed, "total": aw * ah, "size": (aw, ah),
            "box": (left, top, right - left + 1, bottom - top + 1), "regions": regions, "unmarked": unmarked}


def _regions(cells):
    """Changed grid cells joined into regions (cells within REACH of each other), each region the tight
    box of its changed pixels and their count; the noise and the overflow are only counted."""
    parent = {c: c for c in cells}

    def find(c):
        while parent[c] != c:
            parent[c] = parent[parent[c]]
            c = parent[c]
        return c
    for cx, cy in cells:
        for dx in range(-REACH, REACH + 1):
            for dy in range(-REACH, REACH + 1):
                if (cx + dx, cy + dy) in parent:
                    parent[find((cx + dx, cy + dy))] = find((cx, cy))
    groups = {}
    for c, (n, x0, y0, x1, y1) in cells.items():
        g = groups.setdefault(find(c), [0, x0, y0, x1, y1])
        g[0] += n
        g[1], g[2], g[3], g[4] = min(g[1], x0), min(g[2], y0), max(g[3], x1), max(g[4], y1)
    ranked = sorted(groups.values(), key=lambda g: (-g[0], g[2], g[1]))
    kept = [g for g in ranked if g[0] >= MIN_REGION_PIXELS][:MAX_REGIONS] or ranked[:1]
    boxes = [(x0, y0, x1 - x0 + 1, y1 - y0 + 1, n) for n, x0, y0, x1, y1 in kept]
    return sorted(boxes, key=lambda b: (b[1], b[0])), len(groups) - len(kept)


def _png(width, height, rows):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    raw = b"".join(b"\x00" + row for row in rows)
    return (SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def composite(before, after, result=None):
    """PNG bytes of the after picture on white and faded, its changed pixels and box in MARK; None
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
        # The composite is RGB: blend transparency onto its white background before fading it.
        # Otherwise invisible colour channels would become visible in the difference view.
        for x, alpha in enumerate(new[3::4]):
            if alpha != 255:
                start = x * 3
                rgb[start:start + 3] = bytes((v * alpha + 255 * (255 - alpha) + 127) // 255
                                           for v in rgb[start:start + 3])
        rgb = bytearray(rgb.translate(FADE))
        if old != new:
            old, new = _visible(old), _visible(new)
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

