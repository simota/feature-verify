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
import tempfile
import zlib
from pathlib import Path

SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
BIT_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
# Colour of a changed pixel and of the box around the change; unchanged pixels fade towards white.
MARK = (230, 0, 126)
FADE = bytes(255 - (255 - v) * 2 // 5 for v in range(256))
# Integrity validation streams every supported PNG without retaining decoded pixels.
# Pixel comparison is optional presentation work, bounded separately from valid evidence.
STREAM_BYTES = 64 * 1024
VALID_FILTERS = bytes(int(value <= 4) for value in range(256))
PALETTE_WORK_BYTES = 16 * 1024 * 1024
PALETTE_STORAGE_BYTES = 16 * 1024 * 1024
DECODE_PIXELS = 4_000_000
DECODE_WORK_BYTES = 48 * 1024 * 1024
CACHE_BYTES = 16 * 1024 * 1024
# Above this many pixels the composite is skipped: the page embeds it, and a pure-Python
# encoder would stall the render.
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
_cache_bytes = 0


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


def _passes(header):
    """At most seven (width, height, row-bytes) tuples, including packed and Adam7 images."""
    width, height, depth, color, _, _, interlace = header
    steps = ((0, 0, 1, 1),) if not interlace else (
        (0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
        (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
    for x, y, dx, dy in steps:
        w, h = max(0, (width - x + dx - 1) // dx), max(0, (height - y + dy - 1) // dy)
        if w and h:
            yield w, h, (w * depth * CHANNELS[color] + 7) // 8


class _Scanlines:
    """Validate decompressed bytes without allocating a row or an image in memory.

    Only a partial indexed palette needs pixel reconstruction. Its previous/current
    packed rows live in a temporary file, accessed in fixed blocks; non-indexed images
    and full palettes need only row counters and the filter byte.
    """
    def __init__(self, header, entries):
        self.passes = list(_passes(header))
        self.remaining = sum(height * (stride + 1) for _, height, stride in self.passes)
        self.depth, color = header[2:4]
        self.entries = entries if color == 3 and entries < 2 ** self.depth else None
        self.palette_limited = self.entries is not None and (
            sum(height * (stride + 64) for _, height, stride in self.passes) > PALETTE_WORK_BYTES
            or any(height > 1 and stride * 2 > PALETTE_STORAGE_BYTES
                   for _, height, stride in self.passes))
        if self.palette_limited:
            self.entries = None
        self.table = None
        self.storage = None
        if self.entries is not None:
            mask = (1 << self.depth) - 1
            self.table = bytes(int(all((value >> shift) & mask < entries
                                       for shift in range(8 - self.depth, -1, -self.depth)))
                               for value in range(256))
            if any(height > 1 for _, height, _ in self.passes):
                self.storage = tempfile.TemporaryFile()
        self.pass_index = -1
        self._next_pass()

    def close(self):
        if self.storage is not None:
            self.storage.close()

    def _next_pass(self):
        self.pass_index += 1
        if self.pass_index < len(self.passes):
            self.width, self.height, self.stride = self.passes[self.pass_index]
            self.row, self.offset, self.previous, self.current = 0, -1, 0, 1

    def feed(self, data):
        if len(data) > self.remaining:
            raise Corrupt("PNG image data exceeds its dimensions")
        self.remaining -= len(data)
        if self.entries is None:
            self._filters(data)
            return
        pos = 0
        while pos < len(data):
            if self.offset == -1:
                self.filter = data[pos]
                if self.filter > 4:
                    raise Corrupt(f"unknown PNG filter {self.filter}")
                self.left, self.upper_left, self.offset = 0, 0, 0
                pos += 1
            take = min(len(data) - pos, self.stride - self.offset)
            if self.entries is not None and take:
                self._palette(data[pos:pos + take])
            self.offset += take
            pos += take
            if self.offset == self.stride:
                self.row += 1
                self.previous, self.current = self.current, self.previous
                self.offset = -1
                if self.row == self.height:
                    self._next_pass()

    def _filters(self, data):
        # Check all filter positions in a block in C, rather than one Python loop
        # per row. A highly compressed 1-pixel-wide image may contain millions of rows.
        pos = 0
        while pos < len(data):
            take = min(len(data) - pos, (self.height - self.row) * (self.stride + 1) - self.offset - 1)
            first = 0 if self.offset == -1 else self.stride - self.offset
            if 0 in data[pos + first:pos + take:self.stride + 1].translate(VALID_FILTERS):
                raise Corrupt("unknown PNG filter")
            rows, offset = divmod(self.offset + 1 + take, self.stride + 1)
            self.row, self.offset = self.row + rows, offset - 1
            pos += take
            if self.row == self.height:
                self._next_pass()

    def _palette(self, data):
        # Indexed pixels always have filter bpp=1, including packed 1/2/4-bit indices.
        if self.row and self.filter > 1:
            self.storage.seek(self.previous * self.stride + self.offset)
            above = self.storage.read(len(data))
        else:
            above = bytes(len(data))
        line = bytearray(data)
        if self.filter == 1:
            for i in range(len(line)):
                self.left = line[i] = (line[i] + self.left) & 255
        elif self.filter == 2:
            line = bytearray((a + b) & 255 for a, b in zip(line, above))
        elif self.filter in (3, 4):
            for i, upper in enumerate(above):
                if self.filter == 3:
                    predictor = (self.left + upper) >> 1
                else:
                    p = self.left + upper - self.upper_left
                    a, b, c = abs(p - self.left), abs(p - upper), abs(p - self.upper_left)
                    predictor = self.left if a <= b and a <= c else upper if b <= c else self.upper_left
                self.left = line[i] = (line[i] + predictor) & 255
                self.upper_left = upper
        # Padding bits in the final packed byte are not palette indices.
        padding = self.width % (8 // self.depth)
        if padding and self.offset + len(line) == self.stride:
            mask = (1 << self.depth) - 1
            if any((line[-1] >> (8 - self.depth * (index + 1))) & mask >= self.entries
                   for index in range(padding)):
                raise Corrupt("palette index out of range")
            checked = line[:-1]
        else:
            checked = line
        if 0 in checked.translate(self.table):
            raise Corrupt("palette index out of range")
        if self.storage is not None:
            self.storage.seek(self.current * self.stride + self.offset)
            self.storage.write(line)


def validate(path):
    """Validate PNG structure and pixels' encoding with bounded memory and no image cache.

    CRCs cover all chunks. Zlib output is consumed in fixed blocks, including row
    filters, packed samples, Adam7 passes and partial-palette indices. Huge valid
    captures remain evidence even when pixel comparison would exceed its budget.
    """
    scanlines = None
    try:
        with Path(path).open("rb") as source:
            if source.read(len(SIGNATURE)) != SIGNATURE:
                raise Unsupported("not a PNG")
            header, palette, transparency, inflater = None, None, False, None
            idat_ended = False
            while True:
                prefix = source.read(8)
                if not prefix:
                    raise Corrupt("missing PNG end chunk")
                if len(prefix) != 8:
                    raise Corrupt("truncated PNG chunk")
                length, kind = struct.unpack(">I4s", prefix)
                if length >= 2 ** 31:
                    raise Corrupt("invalid PNG chunk length")
                if kind == b"IHDR":
                    if header is not None or length != 13:
                        raise Corrupt("invalid PNG header")
                elif header is None:
                    raise Corrupt("PNG header must be the first chunk")
                if kind == b"PLTE":
                    if palette is not None or inflater is not None or not 0 < length <= 768 or length % 3:
                        raise Corrupt("invalid PNG palette")
                    if header[3] in (0, 4) or (header[3] == 3 and length // 3 > 2 ** header[2]):
                        raise Corrupt("invalid PNG palette")
                if kind == b"tRNS":
                    color = header[3]
                    allowed = (length == 2 if color == 0 else length == 6 if color == 2 else
                               palette is not None and length <= palette if color == 3 else False)
                    if transparency or inflater is not None or not allowed:
                        raise Corrupt("invalid PNG transparency key length or position")
                    transparency = True
                if kind == b"IEND" and length:
                    raise Corrupt("invalid PNG end chunk")
                if kind == b"IDAT":
                    if idat_ended:
                        raise Corrupt("PNG image chunks must be consecutive")
                    if inflater is None:
                        if header[3] == 3 and palette is None:
                            raise Corrupt("missing PNG palette")
                        scanlines = _Scanlines(header, palette)
                        inflater = zlib.decompressobj()
                elif inflater is not None:
                    idat_ended = True
                checksum, remaining, body = zlib.crc32(kind), length, bytearray()
                while remaining:
                    block = source.read(min(remaining, STREAM_BYTES))
                    if not block:
                        raise Corrupt("truncated PNG chunk")
                    remaining -= len(block)
                    checksum = zlib.crc32(block, checksum)
                    if kind == b"IHDR":
                        body.extend(block)  # Header length was checked before reading.
                    elif kind == b"IDAT" and not inflater.eof:
                        compressed = block
                        while not inflater.eof:
                            maximum = min(STREAM_BYTES, scanlines.remaining + 1)
                            try:
                                raw = inflater.decompress(compressed, maximum)
                            except zlib.error as exc:
                                raise Corrupt(f"corrupt image data: {exc}") from None
                            scanlines.feed(raw)
                            compressed = inflater.unconsumed_tail
                            if not compressed and len(raw) < maximum:
                                break
                trailer = source.read(4)
                if len(trailer) != 4:
                    raise Corrupt("truncated PNG chunk")
                if struct.unpack(">I", trailer)[0] != checksum:
                    raise Corrupt("PNG chunk checksum mismatch")
                if kind == b"IHDR":
                    header = _header(body)
                elif kind == b"PLTE":
                    palette = length // 3
                elif kind == b"IEND":
                    if inflater is None or not inflater.eof or scanlines.remaining:
                        raise Corrupt("PNG image data does not match its dimensions or is truncated")
                    if scanlines.palette_limited:
                        raise Unsupported("PNG palette reconstruction exceeds its work or temporary-storage budget; "
                                          "structure and compressed image data were validated")
                    return
                elif kind not in (b"IDAT", b"tRNS") and not kind[0] & 0x20:
                    raise Unsupported("unknown critical PNG chunk")
    finally:
        if scanlines is not None:
            scanlines.close()


def _cached_bytes(key, value):
    width, height, rows = value
    return width * height * 4 + height * 64 + len(key[0]) * 4 + 512


def _remember(key, value):
    global _cache_bytes
    if not _cache:
        _cache_bytes = 0
    cost = _cached_bytes(key, value)
    if cost > CACHE_BYTES:
        return
    while _cache and _cache_bytes + cost > CACHE_BYTES:
        oldest = next(iter(_cache))
        _cache_bytes -= _cached_bytes(oldest, _cache.pop(oldest))
    _cache[key] = value
    _cache_bytes += cost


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
    """Bounded pixel-comparison decode; validate() remains available for larger captures."""
    path = Path(path)
    stat = path.stat()
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    if key not in _cache:
        # Inspect only the fixed-size header before any file-sized or row-sized allocation.
        with path.open("rb") as source:
            first = source.read(33)
        chunks = list(_chunks(first))
        if len(chunks) != 1 or chunks[0][0] != b"IHDR":
            raise Corrupt("PNG header must be the first chunk")
        header = _header(chunks[0][1])
        width, height, depth, color, _, _, interlace = header
        raw_bytes = height * (1 + width * CHANNELS[color])
        # Include compressed copies, raw+unfiltered rows, RGBA rows, Python row objects,
        # and full-width temporary buffers. The separate cache has its own total limit.
        working = 4 * stat.st_size + 2 * raw_bytes + width * height * 4 + height * 160 + width * 32
        if depth != 8 or interlace or width * height > DECODE_PIXELS or working > DECODE_WORK_BYTES:
            validate(path)  # A resource limit must not turn a corrupt image into valid evidence.
            if depth != 8 or interlace:
                raise Unsupported(f"PNG with bit depth {depth}, colour type {color}, interlace {interlace}")
            raise Unsupported("PNG pixel comparison exceeds its pixel or memory budget; integrity was validated")
        data = path.read_bytes()
        # One buffer avoids a Python object per chunk when IDAT is split into tiny pieces.
        header, idat, palette, alphas, ended = None, bytearray(), b"", b"", False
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
                idat.extend(body)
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
            raw = inflater.decompress(idat, min(expected + 1, sys.maxsize))
        except zlib.error as exc:
            raise Corrupt(f"corrupt image data: {exc}") from None
        if len(raw) != expected or not inflater.eof or inflater.unconsumed_tail:
            raise Corrupt("PNG image data does not match its dimensions or is truncated")
        # PNG permits unused bytes after the final zlib stream; they are not pixel data.
        # Check the entire raw size before _unfilter allocates even its first full-width row.
        rows = _unfilter(raw, width, height, CHANNELS[color])
        result = (width, height, _to_rgba(rows, color, palette, alphas))
        _remember(key, result)
        return result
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


def same_pixels(before, after):
    """Whether supported PNGs show the same pixels, without constructing difference regions.

    Decode both pictures with the usual validation and resource limits before comparing
    rows. Unsupported, corrupt or unreadable images cannot establish equality.
    """
    try:
        bw, bh, brows = decode(before)
        aw, ah, arows = decode(after)
    except (OSError, Unsupported, struct.error, IndexError):
        return False
    if (bw, bh) != (aw, ah):
        return False
    return all(old == new or _visible(old) == _visible(new)
               for old, new in zip(brows, arows))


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
            # Each undirected edge needs one union: the upper half-plane and
            # the cells to the left cover every neighbour pair exactly once.
            for dy in range(-REACH, 1 if dx < 0 else 0):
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

