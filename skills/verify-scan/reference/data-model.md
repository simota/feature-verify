# Data model — ER diagrams before and after a schema change

**Read when:** SCOPE, when a use-case plan has a `database` system or the change
between `meta.base` and `meta.head` touches a database schema, migrations, ORM
models or the data a flow writes; RUN, before the schema dumps.

Every database a use case passes through, and any other the change alters, gets
its data model drawn before and after the change: one ER diagram per database at base and at head, with
every added, removed and changed table, column, foreign key and index listed.
The diagrams come from schema snapshots, never from a model drawn by hand.

## Capture a snapshot pair

A schema snapshot is a file an output probe writes: the probe builds the
database the code at that commit creates (applies its migrations to an empty
database, or loads its schema file) and dumps the result. Run the same probe at
head and in a worktree at base (`reference/perf.md` §The probe):

```sh
python3 <skill>/scripts/run_capture.py <out> --level output --label head --output out/schema-orders.json -- <dump probe>
python3 <skill>/scripts/run_capture.py <out> --level output --label base --cwd <scratch>/base --output out/schema-orders.json -- <dump probe>
```

The file has this shape; any key outside it is an error, so a typo cannot drop
a column silently:

```json
{"format": "verify-scan-schema/1", "system": "orders",
 "tables": [
   {"name": "customers", "columns": [{"name": "id", "type": "bigint", "primary_key": true}]},
   {"name": "orders", "kind": "table",
    "columns": [{"name": "id", "type": "bigint", "primary_key": true},
                {"name": "customer_id", "type": "bigint"},
                {"name": "status", "type": "text", "default": "'pending'", "nullable": false}],
    "foreign_keys": [{"columns": ["customer_id"], "references": {"table": "customers", "columns": ["id"]},
                      "on_delete": "cascade"}],
    "indexes": [{"name": "orders_status", "columns": ["status"], "unique": false}]}
 ]}
```

- `system` names the database, the same ID as its system in a use-case plan
  when there is one (that is how the gate matches a planned `database` system
  to its snapshots); each database gets its own pair.
- A column has `name` and `type` (as the database reports it), and optionally
  `nullable`, `primary_key`, `unique` (booleans, absent means false) and
  `default` (the database's expression as a string, or null).
- `kind` is `table` (the default) or `view`.
- `foreign_keys` and `indexes` are lists when present; use `[]` for none.
  A null, string or object is invalid and is reported by the gate.
- Keep every foreign-key constraint, including parallel constraints with the
  same columns and referenced columns. Include its `name`, `on_delete` and
  `on_update` when the catalog provides them. Comparison preserves repeated
  constraints and ignores list reordering; after matching unchanged entries,
  it pairs changes by constraint name, or by columns and reference for unnamed
  keys. Names and referential actions appear in the change list and diagram
  tooltips; parallel diagram links are separated within their column rows so
  an unchanged relationship does not cover a changed one's line and tooltip.
- Dump from the database's own catalog (`information_schema`, `sqlite_master`,
  `pg_catalog`), not from the model classes, so the diagram shows what the code
  actually creates. Sort nothing by hand; the order of tables and columns is kept.

## What the dashboard and the gate do

The *Data model* section draws both states on one shared layout: tables that
others reference to the left of the tables that reference them, foreign keys in
crow's-foot notation, added tables and columns green, removed ones red and
dashed, changed columns (type, default, nullability, keys) amber with the old
and new values. A schema of more than 12 tables is drawn around the changed
tables and their foreign-key neighbours; the list of differences is complete.

The gate names every `database` system of a use-case plan that has no
snapshot (`no schema snapshot of database …`), a snapshot without its pair (`no before pair` / `no after pair`),
one from a dirty, unusable or unpinned run, and one whose JSON does not match
the format. Each snapshot must be in its output run's captured artifact list,
carry that run's commit and have the run's own intact log. The snapshots are
evidence-grade files; the ER diagram itself is a presentation, and a criterion
about stored data still needs its own checks
(an `e2e` database checkpoint, an `output` observation of the dump).

The flow of data between systems is drawn from the use-case `steps`
(`reference/cross-application.md` §Record the screen transitions): its *Data
flow* view keeps only the hand-overs between systems, before and after.
