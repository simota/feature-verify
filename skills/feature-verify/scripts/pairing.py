"""What corresponds to what between a before and an after picture (internal helper).

A pair is matched by meaning first: with the layouts layout_probe.js wrote beside both pictures, elements
are paired by their text, role and place in the page, so content pushed down by an insertion is *moved*,
not changed. Without layouts, rows of pixels are aligned instead, which finds the same insertions but
cannot name them. Everything here is derived from hashed files at render time; nothing is recorded and no
level or verdict reads it; the gate reports `condition_gaps` and `one_sided_quotes` of the pair the pages show.
"""
from bisect import bisect_left
from collections import Counter
from difflib import SequenceMatcher
import json
import re

import imagediff
from vrecord import IMAGE_KINDS, LAYOUT_SUFFIX, MEDIA_LEVELS, RecordError

FORMAT = "feature-verify-layout/1"
LAYOUT_LIMIT = 4 * 1024 * 1024
CONDITIONS = ("viewport", "pixel_ratio", "language", "time_zone", "theme", "motion", "fonts", "browser")
CONTROLS = {"button", "input", "select", "textarea", "img", "svg", "canvas", "video"}
SHIFT = 2                # CSS pixels an element may drift before it counts as moved
SIMILAR = 0.5            # how alike two texts in the same place must be to be one changed text
ROW_GAP = 14             # unchanged rows this few between two changed bands keep them one change


def layout_problem(value):
    """Why VALUE is not a layout this version reads, or None."""
    if not isinstance(value, dict) or value.get("format") != FORMAT:
        return f"not a {FORMAT} document"
    if not isinstance(value.get("conditions"), dict) or not isinstance(value.get("elements"), list):
        return "no conditions or elements"
    for item in value["elements"]:
        if not (isinstance(item, dict) and isinstance(item.get("tag"), str) and isinstance(item.get("text"), str)
                and isinstance(item.get("box"), list) and len(item["box"]) == 4
                and all(type(n) is int and abs(n) < 10 ** 7 for n in item["box"])
                and all(isinstance(item.get(key, ""), str) for key in ("id", "heading", "column", "row", "label", "style"))):
            return "an element without tag, text or box"
    page, scroll = value.get("page"), value.get("scroll")
    if not all(isinstance(pair, list) and len(pair) == 2 and all(type(n) is int for n in pair) for pair in (page, scroll)):
        return "no page or scroll size"
    return None


def read_layout(path):
    """The layout in PATH, or None when it is missing, oversized or not one."""
    try:
        if path.stat().st_size > LAYOUT_LIMIT:
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    return None if layout_problem(value) else value


def layout_beside(picture):
    """Where the layout of PICTURE is expected."""
    return picture.with_name(picture.name + LAYOUT_SUFFIX)


def checked_layout(path):
    """PATH when it holds a readable layout; a broken one is refused, never registered as evidence."""
    if read_layout(path) is None:
        raise RecordError(f"{path.name}: not a layout written by layout_probe.js ({FORMAT}); the picture is kept without it")
    return path


def representative(cited, level, arts, broken):
    """The observation that stands for one side of a pair, out of those CITED for it at LEVEL: a mismatch
    when the side has one, so a failing side never reads as matched, and one a page can display before one
    it cannot. Every page shows this one and the gate judges the conditions of this one."""
    kinds = IMAGE_KINDS if level in MEDIA_LEVELS else IMAGE_KINDS + ("output", "log")

    def displayable(obs):
        return obs["artifact"] not in broken and arts.get(obs["artifact"], {}).get("kind") in kinds
    return min(cited, key=lambda obs: (obs["matches"], not displayable(obs)), default=None)


def condition_gaps(before, after):
    """[(condition, before value, after value)] for each recorded condition the two captures do not share."""
    old, new = before["conditions"], after["conditions"]
    return [(name, old.get(name), new.get(name)) for name in CONDITIONS if old.get(name) != new.get(name)]


def placed(layout, size):
    """The layout's elements that lie inside a picture of SIZE, their boxes in its pixels. A picture as
    tall as the page is a full-page capture; any other shows the viewport where it was scrolled."""
    ratio = layout["conditions"].get("pixel_ratio") or 1
    full = abs(size[1] - layout["page"][1] * ratio) <= 2 * ratio
    left, top = (0, 0) if full else layout["scroll"]
    found = []
    for item in layout["elements"]:
        x, y, w, h = item["box"]
        x, y, w, h = (round(n * ratio) for n in (x - left, y - top, w, h))
        if x + w > 0 and y + h > 0 and x < size[0] and y < size[1]:
            x0, y0 = max(0, x), max(0, y)
            found.append({**item, "box": (x0, y0, min(size[0], x + w) - x0, min(size[1], y + h) - y0)})
    return found


def _pairs(old, new):
    """Index pairs of elements that are the same thing on both sides, then the leftovers: the same text and
    role in the same order; the same text moved elsewhere; and, where the text changed, the same place."""
    matcher = SequenceMatcher(None, [(e["tag"], e["text"]) for e in old], [(e["tag"], e["text"]) for e in new], autojunk=False)
    same, blocks = [], []
    for tag, i0, i1, j0, j1 in matcher.get_opcodes():
        if tag == "equal":
            same += zip(range(i0, i1), range(j0, j1))
        else:
            blocks.append((range(i0, i1), range(j0, j1)))
    left, right = {i for b in blocks for i in b[0]}, {j for b in blocks for j in b[1]}
    changed = []

    def take(pairs, i, j):
        pairs.append((i, j))
        left.discard(i)
        right.discard(j)
    # Moved elsewhere: only a text that names one element on each side, so a common word is never guessed.
    for key in (lambda e: (e["text"], e.get("column", ""), e.get("row", "")), lambda e: e["text"]):
        olds, news = Counter(key(old[i]) for i in left), Counter(key(new[j]) for j in right)
        places = {key(new[j]): j for j in right}
        for i in sorted(left):
            k = key(old[i])
            if len(old[i]["text"]) > 1 and olds[k] == news.get(k) == 1:
                take(same, i, places[k])
    # A value that moved out of its table now carries the header it stood under: still the same value.
    titled = {}
    for i in sorted(left):
        for title in (old[i].get("column"), old[i].get("row"), old[i].get("label")):
            if title and old[i]["text"]:
                titled.setdefault("".join((title + old[i]["text"]).split()), i)
    for j in sorted(right):
        i = titled.get("".join(new[j]["text"].split()))
        if i in left:
            take(same, i, j)
    # The same element with another text: its own ID anywhere, else the likeliest one in the same gap.
    ids = {new[j]["id"]: j for j in right if new[j].get("id")}
    for i in sorted(left):
        j = ids.get(old[i].get("id"))
        if j in right and new[j]["tag"] == old[i]["tag"]:
            take(changed, i, j)
    for olds, news in blocks:
        for i in olds:
            if i not in left:
                continue
            best, score = None, 0
            for j in news:
                if j not in right or new[j]["tag"] != old[i]["tag"]:
                    continue
                a, b = old[i], new[j]
                alike = SequenceMatcher(None, a["text"], b["text"], autojunk=False).ratio() if a["text"] and b["text"] else 0
                place = (a.get("column") == b.get("column") and "column" in a) + (a.get("row") == b.get("row") and "row" in a) \
                    + (a.get("label") == b.get("label") and "label" in a)
                alone = len(olds) == len(news) == 1
                value = alike + place if alike >= SIMILAR or place == 2 or alone or a.get("label") and place else 0
                if value > score or alone:
                    best, score = j, value
            if best is not None:
                take(changed, i, best)
    return sorted(same), sorted(changed), sorted(left), sorted(right)


def _union(boxes):
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    return (x0, y0, max(b[0] + b[2] for b in boxes) - x0, max(b[1] + b[3] for b in boxes) - y0)


def _name(items):
    """What a group of elements is called: its own heading, a shared column, else its first texts."""
    for item in items:
        if item["tag"] in ("h1", "h2", "h3", "h4", "h5", "h6", "legend"):
            return item["text"]
    if len({i["text"] for i in items}) == 1 and items[0]["text"]:
        return items[0]["text"]
    columns = {i.get("column") or (i["text"] if i["tag"] == "th" else "") for i in items}
    if len(items) > 1 and len(columns) == 1 and "" not in columns:
        return columns.pop()
    texts = [i["text"] or i.get("label", "") for i in items]
    return " / ".join(dict.fromkeys(t for t in texts if t))[:60]


def _groups(indexes, items):
    """Neighbouring leftovers under one heading are one change; so are the cells of one added column."""
    groups, columns = [], {}
    for i in indexes:
        item = items[i]
        column = item.get("column") or (item["text"] if item["tag"] == "th" else "")
        table = (item.get("heading"), column)
        beside = groups and groups[-1][-1] == i - 1 and items[i - 1].get("heading") == item.get("heading")
        if beside and (item["tag"] not in ("th", "td") or items[i - 1]["tag"] in ("th", "td")
                       or item["tag"] == "th" and items[groups[-1][0]]["tag"][0] == "h"):
            groups[-1].append(i)
            continue
        if column and table in columns and (item.get("column") or item["tag"] == "th"):
            columns[table].append(i)
            continue
        groups.append([i])
        if column:
            columns[table] = groups[-1]
    return groups


def one_sided_quotes(text, before, after):
    """(quote, state): what TEXT quotes that only one of two layouts holds; a quote neither holds is not judged."""
    pages = ["".join("".join(e["text"].split()) for e in side["elements"]) for side in (before, after)]
    for quote in ("".join(x) for x in re.findall("「([^」]{2,})」|“([^”]{2,})”|\"([^\"]{2,})\"", text)):
        held = ["".join(quote.split()) in page for page in pages]
        if held[0] != held[1]:
            yield quote, "before" if held[0] else "after"


def _settle(changes, new):
    """CHANGES without the pieces a rewritten element already tells, each bare figure named by the text beside it."""
    inside = lambda a, b: a and b and a[0] >= b[0] - 2 and a[1] >= b[1] - 2 and a[0] + a[2] <= b[0] + b[2] + 2 and a[1] + a[3] <= b[1] + b[3] + 2
    bare = lambda text: "".join(text.split())
    whole = [c for c in changes if c["kind"] == "text"]

    def told(c):
        if c["kind"] == "text":
            return any(w is not c and w["count"] == c["count"] == 1 and w["after"] != c["after"] and inside(c["before"], w["before"]) and inside(c["after"], w["after"])
                       and bare(c["from"]) in bare(w["from"]) and bare(c["to"]) in bare(w["to"]) for w in whole)
        if c["kind"] not in ("added", "removed"):
            return False
        box, text = ("after", "to") if c["kind"] == "added" else ("before", "from")
        return any(inside(c[box], w[box]) and all(bare(x) in bare(w[text]) for x in c["texts"]) for w in whole)
    kept = [c for c in changes if not told(c)]
    for c in kept:
        if c["kind"] == "text" and not c["name"] and not c["heading"] and re.fullmatch(r"[\d\s.,:/%¥$€+-]+", c["to"]):
            x, y, w, h = c["after"]
            near = []
            for e in new:
                a, b, p, q = e["box"]
                gap = max(a - x - w, x - a - p, 0) + max(b - y - h, y - b - q, 0)
                if gap <= 60 and re.search(r"[^\W\d]{2}", e["text"]) and len(e["text"]) <= 24 and not inside(c["after"], e["box"]):
                    near.append((gap, b, a, e["text"]))
            c["name"] = min(near)[3] if near else ""
    return kept


def _alike(changes):
    """The same single element added or removed in several places is one change."""
    first, kept = {}, []
    for change in changes:
        key = (change["kind"], change["name"], change["heading"]) if change["kind"] in ("added", "removed") and change["count"] == 1 and change["ghosts"] else None
        if key in first:
            whole, side = first[key], "after" if change["kind"] == "added" else "before"
            whole[side] = _union([whole[side], change[side]])
            whole["count"] += 1
            for part in ("boxes", "ghosts", "texts", "rows"):
                whole[part] = whole[part] + change[part]
            continue
        if key:
            first[key] = change
        kept.append(change)
    return kept


def element_changes(before, after, before_size, after_size):
    """The changes between two layouts, in page order, and what stayed the same."""
    old, new = placed(before, before_size), placed(after, after_size)
    same, changed, gone, added = _pairs(old, new)
    where = {i: j for i, j in same + changed}
    changes = []
    # A menu laid out again may join or split its elements. A text the other side holds as often is still there.
    pages = [["".join(e["text"].split()) for e in side] for side in (old, new)]

    def held(text, side):
        if len(text) > 3 and not text.isdigit():
            return "".join(pages[side]).count(text)
        return len(re.findall(rf"(?<!\d){re.escape(text)}(?!\d)" if text.isdigit() else re.escape(text), "\n".join(pages[side])))

    def lost(e, here, there):
        text = "".join(e["text"].split())
        if len(text) < 2 or held(text, there) >= held(text, here) > 0:
            return len(text) < 2
        # Or it may be told in other pieces: "No. 2081 Mocha" as a name and a number.
        # A time, a date or an amount is one word: its digits alone turn up anywhere.
        words = [w for w in (x.strip(".,:/") for x in re.split(r"[\s・：、()（）|｜]+|(?<!\d)[/:,]|[/:,](?!\d)", e["text"])) if len(w) > 1]
        return len(words) < 2 or any(held(w, there) < max(1, held(w, here)) for w in words)
    left = len(gone) + len(added)
    gone, added = [i for i in gone if lost(old[i], 0, 1)], [j for j in added if lost(new[j], 1, 0)]

    def neighbour(index, table):
        """Where the other side has the place of a leftover: just after its nearest matched predecessor."""
        for i in range(index - 1, -1, -1):
            if i in table:
                return table[i]
        return None

    def follower(index, table, others):
        """The box of the nearest matched element after a group, on the other side."""
        for i in range(index + 1, max(table, default=-1) + 1):
            if i in table:
                return others[table[i]]["box"]
        return None

    def beside(group, items, table, others):
        """The place of one element taken from or put into a line of others, such as a button between buttons."""
        x, y, w, h = items[group[0]]["box"]
        if len(group) > 1:
            return None
        for i in (group[0] + 1, group[0] - 1):
            if i in table and items[i]["text"] and min(y + h, items[i]["box"][1] + items[i]["box"][3]) - max(y, items[i]["box"][1]) > h / 2:
                here, there = items[i]["box"], others[table[i]]["box"]
                return [(x + there[0] - here[0], y + there[1] - here[1], w, h)]
        return None

    def scattered(group, items, table, others):
        """Where each separate piece of a group would stand on the other side; None for a block of its own."""
        if group[-1] - group[0] == len(group) - 1:
            return beside(group, items, table, others)
        spots = []
        for i in group:
            at = neighbour(i, table)
            if at is not None:
                near = next(k for k in range(i - 1, -1, -1) if k in table)
                x, y, w, h = items[i]["box"]
                spots.append((x + others[at]["box"][0] - items[near]["box"][0], y + others[at]["box"][1] - items[near]["box"][1], w, h))
        return spots or None
    back = {j: i for i, j in where.items()}
    for group in _groups(added, new):
        items = [new[j] for j in group]
        at = neighbour(group[0], back)
        changes.append({"kind": "added", "name": _name(items), "heading": items[0].get("heading", ""), "after": _union([i["box"] for i in items]),
                        "boxes": [i["box"] for i in items], "ghosts": scattered(group, new, back, old), "next": follower(group[-1], back, old), "anchor": old[at]["box"] if at is not None else None, "anchor_after": new[where[at]]["box"] if at is not None else None,
                        "texts": [i["text"] for i in items if i["text"]], "count": len(items), "rows": [i.get("row", "") for i in items], "order": group[0]})
    for group in _groups(gone, old):
        items = [old[i] for i in group]
        at = neighbour(group[0], where)
        changes.append({"kind": "removed", "name": _name(items), "heading": items[0].get("heading", ""), "before": _union([i["box"] for i in items]),
                        "boxes": [i["box"] for i in items], "ghosts": scattered(group, old, where, new), "next": follower(group[-1], where, new), "anchor": new[at]["box"] if at is not None else None, "anchor_after": old[back[at]]["box"] if at is not None else None,
                        "texts": [i["text"] for i in items if i["text"]], "columns": sorted({i["column"] for i in items if i.get("column")}), "count": len(items), "rows": [i.get("row", "") for i in items], "order": (at if at is not None else -1) + 0.5})
    columns = {}
    for i, j in changed:
        a, b = old[i], new[j]
        entry = {"kind": "text", "name": b.get("label") or b.get("column") or b.get("row") or "", "heading": b.get("heading", ""),
                 "before": a["box"], "after": b["box"], "from": a["text"], "to": b["text"], "texts": [a["text"], b["text"]], "row": b.get("row", ""), "count": 1, "order": j}
        bare = [re.sub(r"^\d+\s*[.．)）:、]\s*", "", x["text"]) for x in (a, b)]
        renumbered = bare[0] == bare[1] and bare[0] not in (a["text"], b["text"])
        key = "renumbered" if renumbered else (b.get("heading"), b.get("column"))
        if renumbered and key in columns:             # what follows an inserted item counts on: one change
            columns[key]["count"] += 1
            continue
        if b.get("column") and key in columns:        # one column rewritten in every row is one change
            first = columns[key]
            first.update(before=_union([first["before"], a["box"]]), after=_union([first["after"], b["box"]]), count=first["count"] + 1)
            first["texts"] += entry["texts"]
            continue
        entry["renumbered"] = renumbered
        if b.get("column") or renumbered:
            columns[key] = entry
        changes.append(entry)
    shifts = Counter((new[j]["box"][0] - old[i]["box"][0], new[j]["box"][1] - old[i]["box"][1]) for i, j in same)
    drops = Counter(dy for _, dy in shifts.elements())
    usual = {0, *(dy for dy, _ in drops.most_common(2))}
    # An element that became another kind of thing, or moved apart from its neighbours, was laid out anew.
    rebuilt = sum(old[i]["tag"] != new[j]["tag"] or not any(abs(new[j]["box"][1] - old[i]["box"][1] - dy) <= SHIFT for dy in usual)
                  for i, j in same)
    shifts = Counter({move: n for move, n in shifts.items() if max(map(abs, move)) > SHIFT})
    for i, j in same:
        a, b = old[i], new[j]
        resized = a["tag"] in CONTROLS and any(abs(a["box"][k] - b["box"][k]) > SHIFT for k in (2, 3))
        if a["tag"] == b["tag"] and a.get("style") != b.get("style") or resized or a.get("disabled") != b.get("disabled"):
            changes.append({"kind": "style", "name": b["text"] or b.get("label", ""), "heading": b.get("heading", ""), "before": a["box"], "after": b["box"],
                            "texts": [b["text"]], "count": 1, "order": j,
                            "resized": (a["box"][2:], b["box"][2:]) if resized else None})
    changes = _settle(_alike(changes), new)
    for c in changes:                              # a row that opens with its number goes by the first words after it
        if c.get("row") and not re.search(r"[^\W\d]{2}", c["row"]):
            cells = [e["text"] for e in new if e.get("row") == c["row"] and e.get("heading") == c["heading"] and re.search(r"[^\W\d]{2}", e["text"])]
            c["row"] = " ".join([c["row"], *cells[:1]])
    changes.sort(key=lambda c: c["order"])
    touched = {c["heading"] for c in changes}
    headings = list(dict.fromkeys(e["heading"] for i, j in same for e in (new[j],) if e.get("heading")))
    kept = [i for i, j in same if old[i]["text"]]
    # What stayed is named, not only counted: whole table columns, and what can be pressed or filled in.
    column = lambda e: (e.get("heading", ""), e.get("column", ""))
    total, still = Counter(column(e) for e in old if e.get("column") and e["text"]), Counter(column(old[i]) for i, j in same if old[i]["text"] and old[i].get("column") and old[i]["column"] == new[j].get("column"))
    now = {old[i].get("heading", ""): new[j].get("heading", "") for i, j in same}      # a title may have changed with its table
    controls = dict.fromkeys(e["text"] if e["tag"] in ("button", "a") else e.get("label", "")
                             for e in (old[i] for i, j in same if old[i].get("disabled") == new[j].get("disabled"))
                             if e["tag"] in ("button", "a", "input", "select", "textarea"))
    return {"changes": changes, "kept": len(kept), "texts": sum(1 for e in old if e["text"]), "kept_headings": [h for h in headings if h not in touched],
            "kept_columns": [name for (heading, name), n in still.items() if n == total[heading, name] and now.get(heading) in touched],
            "kept_cells": [(name, n, total[heading, name]) for (heading, name), n in still.items() if 1 < n < total[heading, name]],
            "kept_controls": [name for name in controls if name],
            "kept_examples": [old[i]["text"] for i in kept if old[i]["tag"] in ("td", "p", "li", "div", "span")][:4],
            "moved": sum(shifts.values()), "shift": shifts.most_common(1)[0][0] if shifts else None,
            "rebuilt": (left + rebuilt) / max(1, len(old) + len(new) - len(same))}


def _anchors(old, new, i0, i1, j0, j1):
    """Row pairs that must correspond: rows found once on each side, in the same order (patience)."""
    olds, news = Counter(old[i0:i1]), Counter(new[j0:j1])
    places = {row: j for j, row in enumerate(new[j0:j1], j0) if news[row] == 1}
    pairs = [(i, places[row]) for i, row in enumerate(old[i0:i1], i0) if olds[row] == 1 and row in places]
    tails, links, picks = [], [], []
    for n, (_, j) in enumerate(pairs):
        at = bisect_left(tails, j)
        tails[at:at + 1], picks[at:at + 1] = [j], [n]
        links.append(picks[at - 1] if at else None)
    chain, n = [], picks[-1] if picks else None
    while n is not None:
        chain.append(pairs[n])
        n = links[n]
    return chain[::-1]


def align_rows(old, new):
    """[(b0, b1, a0, a1)]: the bands of rows that differ, once the rows around them are lined up."""
    bands, last = [], (0, 0)
    for i, j in [*_anchors(old, new, 0, len(old), 0, len(new)), (len(old), len(new))]:
        i0, j0 = last
        if i < i0 or j < j0:
            continue
        while i0 < i and j0 < j and old[i0] == new[j0]:
            i0, j0 = i0 + 1, j0 + 1
        i1, j1 = i, j
        while i1 > i0 and j1 > j0 and old[i1 - 1] == new[j1 - 1]:
            i1, j1 = i1 - 1, j1 - 1
        if i1 > i0 or j1 > j0:
            if bands and i0 - bands[-1][1] <= ROW_GAP and j0 - bands[-1][3] <= ROW_GAP:
                bands[-1] = (bands[-1][0], i1, bands[-1][2], j1)
            else:
                bands.append((i0, i1, j0, j1))
        last = (i, j)
    return bands


def _columns(rows, others, width):
    """The leftmost and rightmost changed pixel of two equally tall bands."""
    left, right = width, -1
    for a, b in zip(rows, others):
        if a != b:
            pixels = imagediff._changed_pixels(a, b)
            left, right = min(left, pixels.find(1)), max(right, pixels.rfind(1))
    return left, right


def picture_changes(before, after):
    """The same answer from pixels alone, for a pair without layouts: bands added, removed or changed after
    lining up the rows around them. None when the pictures cannot be read or differ in width."""
    try:
        bw, bh, old = imagediff.decode(before)
        aw, ah, new = imagediff.decode(after)
    except (OSError, imagediff.Unsupported, ValueError, IndexError):
        return None
    if bw != aw:
        return None
    changes = []
    for b0, b1, a0, a1 in align_rows(old, new):
        entry = {"name": "", "heading": "", "texts": [], "count": 1, "order": a0}
        if b0 == b1:
            entry.update(kind="added", after=(0, a0, aw, a1 - a0), anchor=(0, max(0, b0 - 1), bw, 1), anchor_after=(0, max(0, a0 - 1), aw, 1))
        elif a0 == a1:
            entry.update(kind="removed", before=(0, b0, bw, b1 - b0), anchor=(0, max(0, a0 - 1), aw, 1), anchor_after=(0, max(0, b0 - 1), bw, 1))
        else:
            left, right = _columns(old[b0:b1], new[a0:a1], bw) if b1 - b0 == a1 - a0 else (0, bw - 1)
            if right < left:
                continue
            entry.update(kind="pixels", before=(left, b0, right - left + 1, b1 - b0), after=(left, a0, right - left + 1, a1 - a0))
        changes.append(entry)
    differing = sum(c["after"][3] if "after" in c else 0 for c in changes)
    return {"changes": changes, "kept": None, "kept_headings": [], "kept_columns": [], "kept_cells": [], "kept_controls": [], "kept_examples": [], "moved": 0,
            "shift": (0, ah - bh) if ah != bh and changes else None,
            "rebuilt": differing / ah}
