"""ER diagrams of a database schema before (base) and after (head) the change, from captured schema dumps.

A schema snapshot is an `output` artifact of an output probe run (`run_capture.py --level output`) whose
JSON names `"format": "verify-scan-schema/1"`: the probe dumps the schema the code at that commit creates.
The snapshot of each database comes as a pair, one from a clean base run and one from a clean head run, and
this module validates it, lists what changed (tables, columns, keys, indexes) and draws both states as
inline SVG on the same layout, with the changed tables and their foreign-key neighbours in focus. Like every
diagram it is presentation: the snapshot files are the evidence.

    {"format": "verify-scan-schema/1", "system": "orders",
     "tables": [{"name": "orders", "kind": "table",
                 "columns": [{"name": "id", "type": "bigint", "nullable": false, "primary_key": true},
                             {"name": "customer_id", "type": "bigint", "nullable": false}],
                 "foreign_keys": [{"columns": ["customer_id"],
                                   "references": {"table": "customers", "columns": ["id"]}}],
                 "indexes": [{"name": "orders_customer", "columns": ["customer_id"], "unique": false}]}]}
"""
import hashlib
import html
import json

from flow import lines, tspans
from vrecord import COMPARISON_LABELS, RecordError, parse_json, run_evidence_problems, safe_artifact_path

FORMAT = "verify-scan-schema/1"
MAX_BYTES = 4 * 1024 * 1024
MAX_TABLES, MAX_COLUMNS = 500, 500
COLUMN_FLAGS = ("nullable", "primary_key", "unique")
BOX_W, HEAD_H, ROW_H = 280, 30, 20
GAP_X, GAP_Y, MARGIN = 150, 36, 30
FOCUS_ALL = 12


def esc(value):
    return html.escape(str(value), quote=True)


def _text(value, where):
    if not isinstance(value, str) or not value.strip() or len(value) > 1000:
        raise RecordError(f"{where}: expected a nonempty string")


def _names(value, where):
    if not isinstance(value, list) or not value:
        raise RecordError(f"{where}: expected a nonempty list of names")
    for name in value:
        _text(name, where)


def validate(schema):
    """The documented shape only: a typo is an error, not a silently missing column."""
    if not isinstance(schema, dict) or schema.get("format") != FORMAT or not set(schema) <= {"format", "system", "tables"}:
        raise RecordError(f"schema snapshot: expected format {FORMAT}, system and tables")
    _text(schema.get("system"), "schema.system")
    tables = schema.get("tables")
    if not isinstance(tables, list) or len(tables) > MAX_TABLES:
        raise RecordError(f"schema.tables: expected a list of at most {MAX_TABLES} tables")
    seen = set()
    for table in tables:
        if not isinstance(table, dict) or not {"name", "columns"} <= set(table) \
                or not set(table) <= {"name", "kind", "columns", "foreign_keys", "indexes"}:
            raise RecordError("schema table: expected name, columns and optionally kind, foreign_keys, indexes")
        name = table["name"]
        _text(name, "schema table name")
        if name in seen:
            raise RecordError(f"schema: duplicate table {name}")
        seen.add(name)
        if table.get("kind", "table") not in ("table", "view"):
            raise RecordError(f"{name}.kind: expected table or view")
        columns = table["columns"]
        if not isinstance(columns, list) or not 0 < len(columns) <= MAX_COLUMNS:
            raise RecordError(f"{name}.columns: expected 1 to {MAX_COLUMNS} columns")
        names = set()
        for column in columns:
            if not isinstance(column, dict) or not {"name", "type"} <= set(column) \
                    or not set(column) <= {"name", "type", "default", *COLUMN_FLAGS}:
                raise RecordError(f"{name}: a column needs name, type and optionally default, {', '.join(COLUMN_FLAGS)}")
            _text(column["name"], f"{name} column name")
            _text(column["type"], f"{name}.{column['name']}.type")
            if column["name"] in names:
                raise RecordError(f"{name}: duplicate column {column['name']}")
            names.add(column["name"])
            for flag in COLUMN_FLAGS:
                if flag in column and type(column[flag]) is not bool:
                    raise RecordError(f"{name}.{column['name']}.{flag}: expected true or false")
            if "default" in column and column["default"] is not None and not isinstance(column["default"], str):
                raise RecordError(f"{name}.{column['name']}.default: expected a string or null")
        for field in ("foreign_keys", "indexes"):
            if not isinstance(table.get(field, []), list):
                raise RecordError(f"{name}.{field}: expected a list")
        for key in table.get("foreign_keys", []):
            if not isinstance(key, dict) or not {"columns", "references"} <= set(key) \
                    or not set(key) <= {"name", "columns", "references", "on_delete", "on_update"}:
                raise RecordError(f"{name}: a foreign key needs columns and references")
            _names(key["columns"], f"{name} foreign key columns")
            if not set(key["columns"]) <= names:
                raise RecordError(f"{name}: a foreign key names an unknown column")
            ref = key["references"]
            if not isinstance(ref, dict) or set(ref) != {"table", "columns"}:
                raise RecordError(f"{name}: references needs table and columns")
            _text(ref["table"], f"{name} references table")
            _names(ref["columns"], f"{name} references columns")
            if len(ref["columns"]) != len(key["columns"]):
                raise RecordError(f"{name}: a foreign key pairs a different number of columns")
            for field in ("name", "on_delete", "on_update"):
                if field in key:
                    _text(key[field], f"{name} foreign key {field}")
        for index in table.get("indexes", []):
            if not isinstance(index, dict) or set(index) != {"name", "columns", "unique"} or type(index["unique"]) is not bool:
                raise RecordError(f"{name}: an index needs name, columns and unique")
            _text(index["name"], f"{name} index name")
            _names(index["columns"], f"{name} index columns")
    for table in tables:
        for key in table.get("foreign_keys", []):
            target = key["references"]["table"]
            if target not in seen:
                raise RecordError(f"{table['name']}: references unknown table {target}")
            columns = {c["name"] for t in tables if t["name"] == target for c in t["columns"]}
            if not set(key["references"]["columns"]) <= columns:
                raise RecordError(f"{table['name']}: references an unknown column of {target}")
    return schema


def snapshots(out, record, broken):
    """{system: {"before"|"after": entry}} from usable output runs at the pinned commits, plus the problems.
    An entry is the latest snapshot of that system in that state: {"schema", "artifact", "run"}."""
    found, problems = {}, []
    runs = {run["id"]: run for run in record["runs"] if run.get("level") == "output"}
    # Output-run validation binds the log to its run without rereading unrelated JUnit or perf files.
    invalid = run_evidence_problems(out, {"runs": list(runs.values()), "artifacts": record["artifacts"]}, broken)
    for artifact in record["artifacts"]:
        run = runs.get(artifact.get("run"))
        if artifact["kind"] != "output" or not run or artifact["id"] in broken:
            continue
        try:
            path = safe_artifact_path(out, artifact["path"])
            if path.stat().st_size > MAX_BYTES:
                continue
            value = parse_json(path.read_text(encoding="utf-8"))
        except (RecordError, OSError, ValueError, RecursionError):
            continue
        if not isinstance(value, dict) or value.get("format") != FORMAT:
            continue
        try:
            validate(value)
        except RecordError as exc:
            problems.append(f"{artifact['id']}: invalid schema snapshot ({exc})")
            continue
        label = run.get("label")
        state = "before" if label == "base" else "after"
        pinned = record["meta"].get("base" if state == "before" else "head")
        problem = invalid.get(run["id"])
        if not problem and (artifact.get("commit") != run.get("commit")
                            or artifact["id"] not in run.get("artifacts", [])):
            problem = "schema artifact was not collected by this run at its commit"
        if label not in COMPARISON_LABELS or run.get("commit") != pinned or run.get("dirty") or problem:
            problems.append(f"{artifact['id']}: schema snapshot is not from a usable clean {label} run at the pinned "
                            f"commit; capture it again" + (f" ({problem})" if problem else ""))
            continue
        found.setdefault(value["system"], {})[state] = {"schema": value, "artifact": artifact, "run": run}
    for system, states in sorted(found.items()):
        for state, other in (("after", "before"), ("before", "after")):
            if state in states and other not in states:
                problems.append(f"schema snapshot of {system} has no {other} pair; dump the same schema at the pinned "
                                f"{'base' if other == 'before' else 'head'} with the same output probe")
    return found, problems


def _fk_key(key):
    if "name" in key:
        return ("name", key["name"])
    return ("reference", tuple(key["columns"]), key["references"]["table"], tuple(key["references"]["columns"]))


def _foreign_keys(keys):
    """Exact constraint occurrences, stable across catalog ordering and shared references."""
    counts, entries = {}, {}
    for key in keys:
        value = json.dumps(key, sort_keys=True, separators=(",", ":"))
        occurrence = counts.get(value, 0)
        counts[value] = occurrence + 1
        entries[(value, occurrence)] = key
    return entries


def _compare_foreign_keys(name, before, after, diff):
    old, new = _foreign_keys(before), _foreign_keys(after)
    # Match unchanged occurrences first. Otherwise removing one of two parallel
    # constraints can either hide the removal or mislabel its surviving neighbour.
    groups = {}
    for side, entries, other in ((0, old, new), (1, new, old)):
        for ident, key in entries.items():
            if ident not in other:
                groups.setdefault(_fk_key(key), ([], []))[side].append(ident)
    for previous, current in groups.values():
        previous.sort()
        current.sort()
        for index in range(max(len(previous), len(current))):
            left = previous[index] if index < len(previous) else None
            right = current[index] if index < len(current) else None
            change = "added" if left is None else "removed" if right is None else "changed"
            if left is not None:
                diff["keys"][(name, left)] = change
            if right is not None:
                diff["keys"][(name, right)] = change
            description = (describe_key("keys", old[left]) + " → " + describe_key("keys", new[right])
                           if left is not None and right is not None else
                           describe_key("keys", new[right] if right is not None else old[left]))
            diff["items"].append((change, f"{name}: {description}"))


def compare(before, after):
    """Every structural difference, keyed so both diagrams can mark it."""
    old = {t["name"]: t for t in (before or {}).get("tables", [])}
    new = {t["name"]: t for t in (after or {}).get("tables", [])}
    diff = {"tables": {}, "columns": {}, "keys": {}, "indexes": {}, "items": []}
    for name in [*old, *(n for n in new if n not in old)]:
        if name not in new or name not in old:
            change = "removed" if name not in new else "added"
            diff["tables"][name] = change
            diff["items"].append((change, f"{name}"))
            continue
        ocols = {c["name"]: c for c in old[name]["columns"]}
        ncols = {c["name"]: c for c in new[name]["columns"]}
        for column in [*ocols, *(c for c in ncols if c not in ocols)]:
            if column not in ncols or column not in ocols:
                change = "removed" if column not in ncols else "added"
                diff["columns"][(name, column)] = (change, "")
                diff["items"].append((change, f"{name}.{column} {(ncols.get(column) or ocols[column])['type']}"))
                continue
            notes = [f"{field}: {describe(ocols[column].get(field))} → {describe(ncols[column].get(field))}"
                     for field in ("type", "default", *COLUMN_FLAGS)
                     if ocols[column].get(field, False if field in COLUMN_FLAGS else None)
                     != ncols[column].get(field, False if field in COLUMN_FLAGS else None)]
            if notes:
                diff["columns"][(name, column)] = ("changed", "; ".join(notes))
                diff["items"].append(("changed", f"{name}.{column}: " + "; ".join(notes)))
        _compare_foreign_keys(name, old[name].get("foreign_keys", []), new[name].get("foreign_keys", []), diff)
        okeys = {key["name"]: key for key in old[name].get("indexes", [])}
        nkeys = {key["name"]: key for key in new[name].get("indexes", [])}
        for key in [*okeys, *(k for k in nkeys if k not in okeys)]:
            if key in okeys and key in nkeys and okeys[key] == nkeys[key]:
                continue
            change = "removed" if key not in nkeys else "added" if key not in okeys else "changed"
            diff["indexes"][(name, key)] = change
            diff["items"].append((change, f"{name}: {describe_key('indexes', nkeys.get(key) or okeys[key])}"))
        if old[name].get("kind", "table") != new[name].get("kind", "table"):
            diff["tables"][name] = "changed"
            diff["items"].append(("changed", f'{name}: {old[name].get("kind", "table")} → {new[name].get("kind", "table")}'))
    return diff


def describe(value):
    return "null" if value is None else json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value


def describe_key(part, key):
    if part == "keys":
        ref = key["references"]
        name = " " + key["name"] if "name" in key else ""
        actions = "".join(f" {label} {key[field]}" for field, label in
                          (("on_delete", "ON DELETE"), ("on_update", "ON UPDATE")) if field in key)
        return f'FK{name} ({", ".join(key["columns"])}) → {ref["table"]} ({", ".join(ref["columns"])}){actions}'
    return f'{"UNIQUE " if key["unique"] else ""}INDEX {key["name"]} ({", ".join(key["columns"])})'


def changed_tables(diff):
    return ({name for name in diff["tables"]} | {name for name, _ in diff["columns"]}
            | {name for name, _ in diff["keys"]} | {name for name, _ in diff["indexes"]})


def focus(before, after, diff):
    """All tables of a small schema; otherwise the changed ones and their foreign-key neighbours."""
    tables = {t["name"]: t for s in (before, after) if s for t in s["tables"]}
    if len(tables) <= FOCUS_ALL:
        return sorted(tables)
    chosen = set(changed_tables(diff))
    for schema in (before, after):
        for table in (schema or {}).get("tables", []):
            for key in table.get("foreign_keys", []):
                if table["name"] in chosen or key["references"]["table"] in chosen:
                    chosen.update((table["name"], key["references"]["table"]))
    return sorted(chosen)


def layout(before, after, names):
    """One position per table for both states: referenced tables left of the tables that reference them."""
    tables = {}
    for schema in (before, after):
        for table in (schema or {}).get("tables", []):
            if table["name"] in names:
                tables.setdefault(table["name"], []).append(table)
    refs = {name: {k["references"]["table"] for t in versions for k in t.get("foreign_keys", [])
                   if k["references"]["table"] in tables and k["references"]["table"] != name}
            for name, versions in tables.items()}
    level = {}

    for name in sorted(tables):
        if name in level:
            continue
        # An explicit DFS stack supports the full schema limit without Python call-stack growth.
        # A reference to an active ancestor closes a cycle and does not add another depth.
        active = {name}
        pending = [(name, iter(sorted(refs[name])))]
        while pending:
            current, children = pending[-1]
            child = next(children, None)
            if child is not None:
                if child not in level and child not in active:
                    active.add(child)
                    pending.append((child, iter(sorted(refs[child]))))
                continue
            level[current] = 1 + max((level[r] for r in refs[current] if r not in active), default=-1)
            active.remove(current)
            pending.pop()
    height = {name: HEAD_H + ROW_H * max(len(t["columns"]) for t in versions) + 8 for name, versions in tables.items()}
    place, columns = {}, {}
    for name in sorted(tables, key=lambda n: (level[n], n)):
        x = MARGIN + level[name] * (BOX_W + GAP_X)
        y = columns.get(level[name], MARGIN)
        place[name] = (x, y)
        columns[level[name]] = y + height[name] + GAP_Y
    width = MARGIN * 2 + (max(level.values(), default=0) + 1) * (BOX_W + GAP_X) - GAP_X
    return place, width, max(columns.values(), default=MARGIN) + MARGIN - GAP_Y


def svg(schema, state, diff, place, size, labels, prefix):
    """One state's tables at their shared positions; changes marked against the other state."""
    # The caller's prefix includes a database display name. Keep it out of HTML attributes and
    # CSS URL fragments; hashing also preserves valid, distinct IDs for spaces and punctuation.
    prefix = "erd-" + hashlib.sha256(prefix.encode("utf-8", "surrogatepass")).hexdigest()
    width, height = size
    tables = {t["name"]: t for t in schema["tables"] if t["name"] in place}
    rows = {name: {c["name"]: i for i, c in enumerate(t["columns"])} for name, t in tables.items()}
    mine = "removed" if state == "before" else "added"
    parts = [f'<svg class="erd-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
             f'height="{height}" role="img" aria-labelledby="{prefix}-t"><title id="{prefix}-t">{esc(labels["title"])}</title>'
             f'<defs><marker id="{prefix}-many" viewBox="0 0 12 12" refX="11" refY="6" markerWidth="12" markerHeight="12" '
             f'orient="auto-start-reverse"><path d="M11 0L1 6L11 12M1 6H12" class="erd-mark"/></marker>'
             f'<marker id="{prefix}-one" viewBox="0 0 12 12" refX="11" refY="6" markerWidth="12" markerHeight="12" '
             f'orient="auto"><path d="M6 1V11M9 1V11M0 6H12" class="erd-mark"/></marker></defs>']

    def row_y(name, column):
        return place[name][1] + HEAD_H + ROW_H * rows[name].get(column, 0) + ROW_H / 2 + 2
    for name, table in tables.items():
        keys = _foreign_keys(table.get("foreign_keys", []))
        parallel = {}
        for ident, key in keys.items():
            endpoint = (key["columns"][0], key["references"]["table"], key["references"]["columns"][0])
            parallel.setdefault(endpoint, []).append(ident)
        # Separate parallel links within their column rows so a later unchanged
        # relationship cannot cover a changed one's colour or its own tooltip.
        # row_y sits two pixels above the row centre; retain one more pixel for the stroke.
        offsets = {ident: (index - (len(group) - 1) / 2) * min(6, (ROW_H - 6) / max(1, len(group) - 1))
                   for group in parallel.values() for index, ident in enumerate(group)}
        for ident, key in keys.items():
            target = key["references"]["table"]
            if target not in tables:
                continue
            # Every key of an added (or removed) table is itself added (or removed).
            change = diff["keys"].get((name, ident)) or diff["tables"].get(name)
            change = change if change in (mine, "changed") else "same"
            (cx, _), (px, _) = place[name], place[target]
            y1, y2 = row_y(name, key["columns"][0]), row_y(target, key["references"]["columns"][0])
            y1, y2 = y1 + offsets[ident], y2 + offsets[ident]
            if target == name:
                x1 = cx + BOX_W
                path = f"M{x1} {y1:.6f}h36V{y2:.6f}H{x1}"
            elif px < cx:
                x1, x2 = cx, px + BOX_W
                path = f"M{x1} {y1:.6f}C{x1 - 70} {y1:.6f} {x2 + 70} {y2:.6f} {x2} {y2:.6f}"
            else:
                x1, x2 = cx + BOX_W, px
                path = f"M{x1} {y1:.6f}C{x1 + 70} {y1:.6f} {x2 - 70} {y2:.6f} {x2} {y2:.6f}"
            parts.append(f'<g class="erd-fk {change}"><title>{esc(name)}: {esc(describe_key("keys", key))}</title>'
                         f'<path d="{path}" marker-start="url(#{prefix}-many)" marker-end="url(#{prefix}-one)"/></g>')
    for name, table in tables.items():
        x, y = place[name]
        change = diff["tables"].get(name)
        change = change if change in (mine, "changed") else "same"
        h = HEAD_H + ROW_H * len(table["columns"]) + 8
        keyed = {c for k in table.get("foreign_keys", []) for c in k["columns"]}
        indexed = {i["columns"][0] for i in table.get("indexes", []) if i["unique"] and len(i["columns"]) == 1}
        title = name + (" (view)" if table.get("kind") == "view" else "")
        parts.append(f'<g class="erd-table {change}"><title>{esc(title)}</title>'
                     f'<rect x="{x}" y="{y}" width="{BOX_W}" height="{h}" rx="6"/>'
                     f'<path class="erd-head" d="M{x} {y + HEAD_H}H{x + BOX_W}"/>'
                     f'<text class="erd-name" x="{x + 10}" y="{y + 20}">'
                     + tspans(x + 10, y + 20, lines(title, 30, 1)) + '</text>')
        if change != "same":
            parts.append(f'<text class="erd-badge" x="{x + BOX_W - 10}" y="{y + 20}" text-anchor="end">{esc(labels[change])}</text>')
        for index, column in enumerate(table["columns"]):
            cy = y + HEAD_H + ROW_H * index + 4
            cchange, note = diff["columns"].get((name, column["name"]), ("same", ""))
            cchange = cchange if cchange in (mine, "changed") else "same"
            tags = " ".join(tag for tag, on in (("PK", column.get("primary_key")), ("FK", column["name"] in keyed),
                                                ("UQ", column.get("unique") or column["name"] in indexed)) if on)
            kind = column["type"] + ("" if column.get("nullable", False) else " NN")
            tip = f'{column["name"]} {kind} {tags}'.strip() + (f" · {note}" if note else "")
            parts.append(f'<g class="erd-col {cchange}"><title>{esc(tip)}</title>'
                         + (f'<rect x="{x + 2}" y="{cy}" width="{BOX_W - 4}" height="{ROW_H}"/>' if cchange != "same" else "")
                         + f'<text class="erd-tag" x="{x + 8}" y="{cy + 14}">{esc(tags)}</text>'
                         f'<text x="{x + 62}" y="{cy + 14}">{esc(lines(column["name"], 18, 1)[0])}</text>'
                         f'<text class="erd-type" x="{x + BOX_W - 8}" y="{cy + 14}" text-anchor="end">'
                         f'{esc(lines(kind, 16, 1)[0])}</text></g>')
        parts.append("</g>")
    parts.append("</svg>")
    return "".join(parts)
