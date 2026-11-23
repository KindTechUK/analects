"""What we believe, as a table anyone can ask questions of (D50, D50b).

Current values are worked out in Python, claim by claim, every time an entity is
read. That is right for one entity and wrong for "every Texas site under
construction, with its operator": a question over the whole graph needs a table.

    current_values    one row per value an entity holds, per relation it has
                      and per relation pointing at it — the current value, and
                      alongside it the unverified updates, contested values,
                      projections and rumours, each marked by its `standing` —
                      and every row names the claims behind it. Derived, like an
                      index: rebuilt whenever it is stale, never staged, never
                      exported.
    v_<type>          one row per entity of a type, one column per property and
                      per outgoing edge, current values only, and the claim ids
                      behind the row. Built as temporary views on the read-only
                      connection each query runs on.

`run_sql` runs one read-only SELECT: on a connection opened read-only, with
`query_only` set, an authorizer that refuses ATTACH, writes and PRAGMAs that set
anything, a row limit and a time limit. A SQL answer is a pointer for research,
not evidence: it cites claims, and the claims cite sources.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from datetime import date
from pathlib import Path
from typing import Any

from ..packs.loader import PackError, Schema
from .config import Config, load_config
from .store import Store, clock_date, utcnow
from .values import render_value

STANDINGS = ("current", "unverified_update", "contested", "projection", "rumour")
ROW_LIMIT = 200
TIME_LIMIT = 5.0
COLUMNS = ("entity_id", "type", "name", "property", "kind", "standing", "value", "value_num",
           "unit", "currency", "object_id", "object_name", "object_type", "valid_from",
           "since", "score", "sources", "unverified", "contested", "claim_ids", "built_at",
           "label")

#: What each table is, for `analects sql --schema`. Every other table is listed with
#: its columns only.
ABOUT = {
    "current_values": "what we believe now: one row per value, relation (kind=relation) "
                      "and incoming relation (relation_in: property is the edge's name, "
                      "object_type the other end's type); standing=current is the "
                      "believed value, the rest are updates waiting, disputes, forecasts "
                      "and rumours; claim_ids names the claims behind each row",
    "entities": "every entity, staged and merged (status); a merged-away entity reads "
                "as the one it was merged into",
    "claims": "every claim ever staged, merged or rejected (status) — raw, not what we "
              "believe: read current_values for that",
    "events": "what a source said: locator and exact quote",
    "sources": "each document: url, type, publisher, published date",
    "changesets": "units of work, each with its owner (contributor, agent)",
    "reviews": "every merge and rejection: who, how, why",
    "watchlists": "saved sets and scopes",
    "saved_queries": "SQL saved in this graph (`analects query save`)",
}


class SqlError(ValueError):
    pass


# ------------------------------------------------------------------- building


def _signature(store: Store, schema: Schema, on: date) -> str:
    """What the table was built from: every decision so far, the day, the packs
    on disk and which of them the graph loads (D68)."""
    from .config import pack_roots
    from ..packs.loader import pack_files
    n, last = store.db.execute("SELECT COUNT(*), MAX(rowid) FROM reviews").fetchone()
    packs = hashlib.sha256(",".join(sorted(schema.packs)).encode())
    for f in pack_files(pack_roots()):
        packs.update(f.read_bytes())
    return f"{n}:{last}:{on.isoformat()}:{packs.hexdigest()[:16]}"


def _meta(store: Store, key: str) -> str | None:
    row = store.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def ensure(store: Store, schema: Schema, *, cfg: Config | None = None,
           on: date | None = None) -> bool:
    """Rebuild the table if anything it rests on has changed. True if it did."""
    on = on or clock_date()
    if _meta(store, "views_signature") == _signature(store, schema, on):
        return False
    build(store, schema, cfg=cfg, on=on)
    return True


def build(store: Store, schema: Schema, *, cfg: Config | None = None,
          on: date | None = None) -> int:
    """Recompute every row from the claims. Returns how many rows it wrote."""
    from .identity import canonical
    from .read import get_entity
    cfg = cfg or load_config()
    on = on or clock_date()
    built = utcnow()
    rows: list[tuple] = []
    ids = [r[0] for r in store.db.execute(
        "SELECT id FROM entities WHERE status='merged' ORDER BY created_at, id")]
    for eid in ids:
        if canonical(store, eid) != eid:
            continue                        # read as the entity it was merged into
        view = get_entity(store, schema, eid, cfg=cfg, on=on)
        rows += _rows(store, schema, view, built)
    with store.batch():
        store.db.execute("DELETE FROM current_values")
        store.db.executemany(
            f"INSERT INTO current_values({', '.join(COLUMNS)}) "
            f"VALUES ({', '.join('?' for _ in COLUMNS)})", rows)
        store.db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES "
                         "('views_signature', ?)", (_signature(store, schema, on),))
        store.db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES "
                         "('views_built_at', ?)", (built,))
        # the type views live in the file too, so anything that reads SQLite —
        # Datasette at /data included — sees them (D51e); a pack change rebuilds them
        for view in [r[0] for r in store.db.execute(
                "SELECT name FROM sqlite_master WHERE type='view' AND name LIKE 'v\\_%' "
                "ESCAPE '\\'")]:
            store.db.execute(f"DROP VIEW IF EXISTS {_ident(view)}")
        _create_views(store.db, schema, temp=False)
    return len(rows)


def _rows(store: Store, schema: Schema, view, built: str) -> list[tuple]:
    name = view.name()
    out: list[tuple] = []

    def add(prop, kind, standing, sv, *, unverified=False, contested=False, obj=None):
        # an incoming relation is stored under its edge's own name (`owner`); how
        # it reads from this end (`← data_center.owner`) is its label
        label = prop
        if kind == "relation_in" and prop.startswith("\u2190 ") and "." in prop:
            subject_type, prop = prop[2:].split(".", 1)
            if obj is not None and not obj.get("type"):
                obj = {**obj, "type": subject_type}
        stored = sv.stored
        ev = sv.evidence
        froms = [e.claim.get("valid_from") or e.claim.get("period") for e in ev]
        froms = [f for f in froms if f]
        since = min((e.claim.get("valid_from") or e.claim.recorded_at) for e in ev)[:10] \
            if ev else None
        num = stored.get("value") if isinstance(stored.get("value"), (int, float)) \
            and not isinstance(stored.get("value"), bool) and not stored.get("ref") else None
        if obj is not None:
            value = obj["name"]
        else:
            value = render_value(stored)
        out.append((view.entity.id, view.type_name, name, prop, kind, standing, value, num,
                    stored.get("unit"), stored.get("currency"),
                    obj["id"] if obj else None, obj["name"] if obj else None,
                    obj["type"] if obj else None,
                    min(froms)[:10] if froms else None, since,
                    round(sv.score, 3), sv.independent_sources, int(unverified),
                    int(contested), json.dumps(sorted(e.claim.id for e in ev)), built,
                    label))

    def each(prop, st, kind):
        contested = bool(st.contested)
        believed = list(st.values) if st.spec.multi else ([st.current] if st.current else [])
        believed += list(st.events) + list(st.periods.values())
        for sv in believed:
            add(prop, kind, "current", sv, unverified=st.current_is_unverified
                and sv is st.current, contested=contested, obj=_obj(store, schema, sv, kind))
        for standing, group in (("unverified_update", st.unverified),
                                ("contested", st.contested),
                                ("projection", st.projections), ("rumour", st.rumours)):
            for sv in group:
                if sv in believed:
                    continue
                add(prop, kind, standing, sv, obj=_obj(store, schema, sv, kind))

    for prop, st in view.state.items():
        each(prop, st, "property")
    for prop, st in view.out_edges.items():
        each(prop, st, "relation")
    for prop, st in view.in_edges.items():
        each(prop, st, "relation_in")
    return out


def _obj(store: Store, schema: Schema, sv, kind: str) -> dict | None:
    if kind == "property" or not sv.stored.get("ref"):
        return None
    from .relations import entity_label
    oid = sv.stored["value"]
    ent = store.get("entities", oid)
    return {"id": oid, "name": sv.stored.get("label") or entity_label(store, oid, schema),
            "type": sv.stored.get("type") or (ent.type if ent else None)}


# ------------------------------------------------------------ per-type views


def _ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def type_view_sql(schema: Schema, type_name: str) -> str:
    """One row per entity of a type; a column per property and outgoing edge."""
    spec = schema.entity(type_name)
    cols = ["cv.entity_id AS id", "MAX(cv.name) AS name"]
    taken = {"id", "name", "claim_ids"}
    for prop, ps in spec.properties.items():
        if prop in taken:
            continue
        taken.add(prop)
        match = (f"cv.kind='property' AND cv.property={_lit(prop)}")
        if ps.type in ("number", "integer") and not ps.multi:
            cols.append(f"MAX(CASE WHEN {match} THEN cv.value_num END) AS {_ident(prop)}")
        else:
            cols.append(f"GROUP_CONCAT(CASE WHEN {match} THEN cv.value END, '; ') "
                        f"AS {_ident(prop)}")
    for edge in spec.edges:
        col = edge if edge not in taken else f"{edge}_edge"
        taken.add(col)
        cols.append(f"GROUP_CONCAT(CASE WHEN cv.kind='relation' AND cv.property={_lit(edge)} "
                    f"THEN cv.object_name END, '; ') AS {_ident(col)}")
    cols.append("(SELECT json_group_array(j.value) FROM current_values c2, "
                "json_each(c2.claim_ids) j WHERE c2.entity_id = cv.entity_id "
                "AND c2.standing='current' AND c2.kind != 'relation_in') AS claim_ids")
    return (f"SELECT {', '.join(cols)} FROM current_values cv "
            f"WHERE cv.type={_lit(type_name)} AND cv.standing='current' "
            f"GROUP BY cv.entity_id")


def _lit(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def view_names(schema: Schema) -> dict[str, str]:
    return {f"v_{t}": t for t in schema.concrete_types()}


def _create_views(conn: sqlite3.Connection, schema: Schema, temp: bool = True) -> None:
    for view, type_name in view_names(schema).items():
        conn.execute(f"CREATE {'TEMP ' if temp else ''}VIEW IF NOT EXISTS {_ident(view)} AS "
                     f"{type_view_sql(schema, type_name)}")


# ---------------------------------------------------------------- read-only SQL


_READ_PRAGMAS = {"table_info", "table_xinfo", "table_list", "index_list", "index_info",
                 "foreign_key_list"}


def _authorizer(action, arg1, arg2, db, source):
    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
               getattr(sqlite3, "SQLITE_RECURSIVE", 33)}
    if action in allowed:
        return sqlite3.SQLITE_OK
    # a pragma that only reads takes a table name as its argument; one that sets
    # something (journal_mode=…) is not in the list, whatever its argument
    if action == sqlite3.SQLITE_PRAGMA and (arg1 or "").lower() in _READ_PRAGMAS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def clock(conn) -> None:
    """`today()`: the graph's own clock (ANALECTS_NOW when a session pins it), where
    SQLite's date('now') is the machine's. A question like "what is still open
    for comment" must answer the same in a replayed session (D57)."""
    from .store import utcnow
    conn.create_function("today", 0, lambda: utcnow()[:10])


def _connect(store: Store, schema: Schema) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{Path(store.path).resolve().as_uri()}?mode=ro", uri=True)
    clock(conn)
    _create_views(conn, schema)
    conn.execute("PRAGMA query_only=ON")
    conn.set_authorizer(_authorizer)
    return conn


def run_sql(store: Store, schema: Schema, sql: str, *, params: dict | None = None,
            limit: int | None = ROW_LIMIT, timeout: float = TIME_LIMIT,
            cfg: Config | None = None, on: date | None = None) -> dict[str, Any]:
    """One read-only SELECT over the graph and its views."""
    if not sql or not sql.strip():
        raise SqlError("give a SELECT")
    ensure(store, schema, cfg=cfg, on=on)
    conn = _connect(store, schema)
    deadline = time.monotonic() + timeout
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
    try:
        cur = conn.execute(sql.strip().rstrip(";"), params or {})
        if cur.description is None:
            raise SqlError("only a SELECT is allowed")
        columns = [d[0] for d in cur.description]
        rows = cur.fetchmany(limit + 1) if limit else cur.fetchall()
    except sqlite3.OperationalError as exc:
        text = str(exc)
        if "interrupted" in text:
            raise SqlError(f"stopped after {timeout:g}s: narrow the query or add a LIMIT") \
                from exc
        if "not authorized" in text or "readonly" in text or "read-only" in text:
            raise SqlError(f"read-only: {text}. `analects sql` answers questions; it never "
                           "writes, attaches or sets anything") from exc
        raise SqlError(text) from exc
    except (sqlite3.ProgrammingError, sqlite3.DatabaseError) as exc:
        text = str(exc)
        if "one statement" in text:
            raise SqlError("one statement at a time") from exc
        if "not authorized" in text:
            raise SqlError("read-only: `analects sql` answers questions; it never writes, "
                           "attaches or sets anything") from exc
        raise SqlError(text) from exc
    finally:
        conn.close()
    truncated = bool(limit and len(rows) > limit)
    rows = [list(r) for r in (rows[:limit] if limit else rows)]
    return {"columns": columns, "rows": rows, "truncated": truncated, "limit": limit}


def sql_schema(store: Store, schema: Schema, *, cfg: Config | None = None,
               on: date | None = None) -> list[dict]:
    """The tables and views a query may read, with a line on what each is."""
    ensure(store, schema, cfg=cfg, on=on)
    conn = _connect(store, schema)
    try:
        out = []
        for view, type_name in view_names(schema).items():
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({_ident(view)})")]
            out.append({"name": view, "kind": "view", "columns": cols,
                        "about": f"one row per {type_name} we hold: current values only, "
                                 "a column per property and outgoing edge, and the claims "
                                 "behind the row"})
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                    "ORDER BY name"):
            if name.startswith("sqlite_"):
                continue
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({_ident(name)})")]
            out.append({"name": name, "kind": "table", "columns": cols,
                        "about": ABOUT.get(name)})
        return out
    finally:
        conn.close()


def render_rows(r: dict, *, width: int = 48) -> str:
    cols, rows = r["columns"], r["rows"]
    if not rows:
        return "(no rows)"
    cells = [[_cell(v, width) for v in row] for row in rows]
    widths = [max(len(c), *(len(row[i]) for row in cells)) for i, c in enumerate(cols)]
    lines = ["  ".join(c.ljust(w) for c, w in zip(cols, widths)).rstrip(),
             "  ".join("-" * w for w in widths)]
    lines += ["  ".join(v.ljust(w) for v, w in zip(row, widths)).rstrip() for row in cells]
    lines.append(f"({len(rows)} row{'s' if len(rows) != 1 else ''}"
                 + (f"; stopped at {r['limit']} — `--limit` for more" if r["truncated"] else "")
                 + ")")
    return "\n".join(lines)


def _cell(v, width: int) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        v = f"{v:g}"
    text = " ".join(str(v).split())
    return text if len(text) <= width else text[: width - 1] + "…"


def render_csv(r: dict) -> str:
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(r["columns"])
    w.writerows(r["rows"])
    return buf.getvalue()


def render_schema(rows: list[dict]) -> str:
    lines = []
    for r in rows:
        lines.append(f"{r['name']}  [{r['kind']}]" + (f" — {r['about']}" if r.get("about")
                                                      else ""))
        lines.append("    " + ", ".join(r["columns"]))
    return "\n".join(lines)


# -------------------------------------------------------------- saved queries


def queries(store: Store, schema: Schema) -> list[dict]:
    """Pack diagnostics and this graph's own saved queries; a local name shadows
    a pack one (D50b)."""
    out = {q.name: {"name": q.name, "description": q.description, "sql": q.sql.strip(),
                    "params": dict(q.params), "from": "pack"}
           for q in schema.queries().values()}
    for r in store.query("SELECT * FROM saved_queries ORDER BY name"):
        shadowed = r.name in out
        out[r.name] = {"name": r.name, "description": r.description, "sql": r.sql,
                       "params": {}, "from": "local", "shadows_pack": shadowed}
    return sorted(out.values(), key=lambda q: (q["from"] != "pack", q["name"]))


def query_save(store: Store, schema: Schema, name: str, sql: str,
               description: str | None = None) -> dict:
    if not name or not name.replace("_", "").replace("-", "").isalnum():
        raise SqlError("a query name is letters, digits, - and _")
    head = sql.lstrip().split(None, 1)[0].lower() if sql.strip() else ""
    if head not in ("select", "with"):
        raise SqlError("a saved query is a SELECT")
    run_sql(store, schema, sql, limit=1, params=_blank_params(sql))   # it must run
    store.db.execute("INSERT OR REPLACE INTO saved_queries(name, sql, description, "
                     "created_at) VALUES (?,?,?,?)", (name, sql.strip(), description, utcnow()))
    store.commit()
    shadows = name in schema.queries()
    return {"name": name, "shadows_pack": shadows}


def query_rm(store: Store, name: str) -> bool:
    cur = store.db.execute("DELETE FROM saved_queries WHERE name=?", (name,))
    store.commit()
    return cur.rowcount > 0


def query_run(store: Store, schema: Schema, name: str, *, params: dict | None = None,
              limit: int | None = ROW_LIMIT, cfg: Config | None = None,
              on: date | None = None) -> dict:
    found = {q["name"]: q for q in queries(store, schema)}
    q = found.get(name)
    if q is None:
        raise SqlError(f"no query {name!r}. Known: {', '.join(sorted(found)) or 'none'}")
    given = {**q["params"], **(params or {})}
    r = run_sql(store, schema, q["sql"], params=given, limit=limit, cfg=cfg, on=on)
    return {**r, "name": name, "description": q["description"], "params": given,
            "from": q["from"], "shadows_pack": q.get("shadows_pack", False)}


def _blank_params(sql: str) -> dict:
    import re
    return {m: None for m in re.findall(r":([A-Za-z_]\w*)", sql)}


def validate_queries(schema: Schema) -> list[str]:
    """Every pack query compiles against the store's schema and the type views."""
    from .store import SCHEMA
    conn = sqlite3.connect(":memory:")
    clock(conn)
    conn.executescript(SCHEMA)
    _create_views(conn, schema)
    problems = []
    for q in schema.queries().values():
        try:
            conn.execute("EXPLAIN " + q.sql.strip().rstrip(";"),
                         {**_blank_params(q.sql), **q.params})
        except sqlite3.Error as exc:
            problems.append(f"query {q.name!r}: {exc}")
    conn.close()
    return problems


def render_queries(rows: list[dict]) -> str:
    lines = []
    for q in rows:
        tag = "pack" if q["from"] == "pack" else "local" + (
            ", shadows the pack's" if q.get("shadows_pack") else "")
        params = ", ".join(f":{k}={v!r}" for k, v in q["params"].items())
        lines.append(f"{q['name']}  [{tag}]  {q['description'] or ''}"
                     + (f"  ({params})" if params else ""))
    return "\n".join(lines) or "no saved queries."


# ------------------------------------------------------------------ export


def export(store: Store, schema: Schema, dest: Path, *, force: bool = False,
           cfg: Config | None = None, on: date | None = None) -> dict:
    """A standalone file of what we believe, for Datasette or anything that
    reads SQLite: the table, each type view as a table, and the saved queries as
    canned queries in metadata.json beside it."""
    dest = Path(dest)
    if dest.resolve() == Path(store.path).resolve():
        raise SqlError("that is the graph itself: export to a new file")
    if dest.exists():
        if not force:
            raise SqlError(f"{dest} exists: choose a new file, or --force to replace it")
        dest.unlink()
    ensure(store, schema, cfg=cfg, on=on)
    dest.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(dest)
    src = _connect(store, schema)
    try:
        cols = ", ".join(COLUMNS)
        conn.execute(f"CREATE TABLE current_values ({cols})")
        conn.executemany(f"INSERT INTO current_values VALUES ({', '.join('?' for _ in COLUMNS)})",
                         src.execute(f"SELECT {cols} FROM current_values"))
        counts = {"current_values": conn.execute(
            "SELECT COUNT(*) FROM current_values").fetchone()[0]}
        for view in view_names(schema):
            cur = src.execute(f"SELECT * FROM {_ident(view)}")
            names = [d[0] for d in cur.description]
            conn.execute(f"CREATE TABLE {_ident(view)} ({', '.join(_ident(n) for n in names)})")
            rows = cur.fetchall()
            conn.executemany(f"INSERT INTO {_ident(view)} VALUES "
                             f"({', '.join('?' for _ in names)})", rows)
            counts[view] = len(rows)
        conn.commit()
    finally:
        src.close()
        conn.close()
    meta = datasette_metadata(store, schema, dest.stem, tables=set(counts))
    meta["description_html"] += ("<p>Exported by <code>analects views export</code>; it may hold "
                                 "local-only rows.</p>")
    meta_path = dest.with_name("metadata.json")
    meta_path.write_text(json.dumps(meta, indent=2))
    return {"file": str(dest), "metadata": str(meta_path), "tables": counts}


#: What a reader sees at /data, in this order: a view per type, the table they
#: are built from, and the evidence behind it. Everything else — logs, leases,
#: captures, bundles — is hidden, and still answers SQL (D54).
SHOWN = ("current_values", "claims", "events", "sources")

#: The columns of `current_values`, in words.
COLUMN_ABOUT = {
    "entity_id": "the entity's id — click it for every value and the quote behind it",
    "type": "the entity's type",
    "name": "the entity's name",
    "property": "a property, or a relation's edge name",
    "kind": "property; relation (this entity points at another); relation_in (another "
            "points at this one)",
    "standing": "current: what we believe. unverified_update: newer, not yet supported "
                "enough to replace it. contested: another value for the same time. "
                "projection: a forecast. rumour: anonymous sourcing",
    "value": "the value as written, or the other entity's name for a relation",
    "value_num": "the value as a number, for sorting and sums",
    "unit": "the unit of value_num",
    "currency": "a money value's currency — never converted",
    "object_id": "for a relation, the other entity's id",
    "object_name": "for a relation, the other entity's name",
    "object_type": "for a relation, the other entity's type",
    "valid_from": "when the value started, where a source says",
    "since": "the earliest date behind this value: when it started, or when first reported",
    "score": "confidence, 0 to 1, from the sources behind the value",
    "sources": "how many independent sources back it",
    "unverified": "1 when the current value is itself not yet supported enough",
    "contested": "1 when another value disputes it",
    "claim_ids": "the claims behind this row, each citing a source and a quote",
    "built_at": "when this table was last rebuilt from the claims",
    "label": "how the row reads from this entity's side",
}

EVIDENCE_ABOUT = {
    "claims": ("Every claim", "every claim ever made — one value, one source, one quote "
               "each — including ones rejected or not yet merged (status). Raw: "
               "current_values is what we believe"),
    "events": ("What sources said", "one quote from one source, with where in it (locator)"),
    "sources": ("Sources", "each document read: its address, type, publisher and date"),
}

#: The page behind every entity: each value with the quote and source behind it.
ENTITY_SQL = """SELECT cv.name, cv.property, cv.standing, cv.value, cv.since, e.quote,
       e.locator, s.url AS source, s.published_at
FROM current_values cv, json_each(cv.claim_ids) j
JOIN claims c ON c.id = j.value
JOIN events e ON e.id = c.event_id
JOIN sources s ON s.id = e.source_id
WHERE cv.entity_id = :id
ORDER BY cv.kind, cv.property, cv.standing != 'current', cv.standing, s.published_at DESC"""


def plural(type_name: str) -> str:
    """`data_center` → "Data centers": a view's title, not an identifier."""
    words = type_name.replace("_", " ")
    special = {"person": "people"}
    last = words.split()[-1]
    if last in special:
        words = words[: -len(last)] + special[last]
    elif last.endswith("y") and last[-2:-1] not in "aeiou":
        words = words[:-1] + "ies"
    elif not last.endswith("s"):
        words += "s"
    return words[:1].upper() + words[1:]


def _column_about(schema: Schema, type_name: str) -> dict[str, str]:
    spec = schema.entity(type_name)
    out = {"id": "open it: every value this entity holds and the quote behind each",
           "name": f"the {type_name.replace('_', ' ')}'s name"}
    # only what the column's name does not already say: a list of thirty
    # restatements pushes the table off the page
    for prop, ps in spec.properties.items():
        if prop in out or not (ps.description or ps.unit):
            continue
        out[prop] = (ps.description or "") + (
            f" (in {ps.unit})" if ps.description and ps.unit else
            f"in {ps.unit}" if ps.unit else "")
    for edge, es in spec.edges.items():
        col = edge if edge not in out else f"{edge}_edge"
        target = es.to.replace("_", " ") if getattr(es, "to", None) else "entity"
        out[col] = es.description or f"the {target}'s name"
    out["claim_ids"] = "the claims behind this row"
    return out


#: Properties a type is broken down by on the front page, in this order.
BREAKDOWN = ("status", "country", "house", "party", "type")


def _first_sentence(text: str | None) -> str:
    text = " ".join((text or "").split())
    return text.split(". ")[0].rstrip(".") if text else ""


def topic(store: Store, cfg: Config) -> tuple[str | None, str | None]:
    """A graph's title and what it is about, as a person wrote them (D68): a
    dataset's, shared by everyone who works on it; else what the graph recorded
    (`analects init --title --about`); else analects.yaml's. None where nobody wrote one."""
    out = []
    for key in ("title", "about"):
        mine = store.meta(key)
        if cfg.dataset is not None:            # analects.yaml's own is ignored then (D47e)
            out.append(cfg.get(key) or mine)
        else:
            out.append(mine or cfg.get(key))
    return out[0], out[1]


def overview(store: Store, schema: Schema, cfg: Config | None = None) -> dict:
    """What the graph is about and what it holds, for its front page (D54).

    Worked out from what we believe, so it is never out of step with the tables:
    each type held, broken down by status and place, its headline totals and
    who it is most connected to; how the values are sourced; and the scopes
    being tracked. `title` and `about` come from analects.yaml or dataset.yaml when a
    person has written them, else from the packs in use.
    """
    cfg = cfg or load_config()
    q = lambda sql, *a: store.db.execute(sql, a).fetchall()
    counts = dict(q("SELECT type, COUNT(DISTINCT entity_id) FROM current_values "
                    "WHERE standing='current' GROUP BY type"))
    in_use = [pk for pk in schema.packs.values()
              if any(counts.get(t) for t in pk.entities) and pk.description]
    in_use.sort(key=lambda pk: -sum(counts.get(t, 0) for t in pk.entities))
    named, said = topic(store, cfg)
    title = named or (_first_sentence(in_use[0].description) if in_use
                      else "A research record")
    about = said or " ".join(_first_sentence(pk.description) + "." for pk in in_use)

    types = []
    for t, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        spec = schema.entity(t)
        entry = {"type": t, "count": n, "breakdowns": [], "totals": [], "linked": []}
        for prop in [b for b in BREAKDOWN if b in spec.properties][:2]:
            rows = q("SELECT value, COUNT(DISTINCT entity_id) FROM current_values "
                     "WHERE type=? AND property=? AND kind='property' AND standing='current' "
                     "GROUP BY value ORDER BY 2 DESC, 1", t, prop)
            if len(rows) > 1:          # one value for everything says nothing
                entry["breakdowns"].append({"property": prop, "values": rows[:5],
                                            "more": max(0, len(rows) - 5),
                                            "stated": sum(n for _, n in rows)})
        for prop, ps in spec.properties.items():
            if ps.unit and ps.type in ("number", "integer") and not ps.multi:
                total, held = q("SELECT SUM(value_num), COUNT(DISTINCT entity_id) FROM "
                                "current_values WHERE type=? AND property=? AND "
                                "standing='current' AND value_num IS NOT NULL", t, prop)[0]
                if held:
                    entry["totals"].append({"property": prop, "unit": ps.unit,
                                            "sum": total, "of": held})

        entry["totals"] = sorted(entry["totals"], key=lambda x: -x["of"])[:2]
        entry["linked"] = [
            {"name": name, "count": k, "to": other}
            for name, other, k in q(
                "SELECT name, object_type, COUNT(DISTINCT object_id) FROM current_values "
                "WHERE type=? AND kind='relation_in' AND standing='current' "
                "GROUP BY entity_id, object_type ORDER BY 3 DESC, 1 LIMIT 3", t)]
        types.append(entry)

    src = q("SELECT COUNT(DISTINCT s.id), COUNT(DISTINCT s.domain), MIN(s.published_at), "
            "MAX(s.published_at) FROM sources s JOIN events e ON e.source_id=s.id "
            "JOIN claims c ON c.event_id=e.id WHERE c.status='merged'")[0]
    firm, total = q("SELECT SUM(sources >= 2), COUNT(*) FROM current_values "
                    "WHERE kind='property' AND standing='current'")[0]
    backers = q("SELECT s.domain, COUNT(DISTINCT cv.rowid) FROM current_values cv, "
                "json_each(cv.claim_ids) j JOIN claims c ON c.id=j.value "
                "JOIN events e ON e.id=c.event_id JOIN sources s ON s.id=e.source_id "
                "WHERE cv.kind='property' AND cv.standing='current' "
                "GROUP BY s.domain ORDER BY 2 DESC, 1 LIMIT 3")
    waiting = q("SELECT COUNT(*) FROM (SELECT DISTINCT entity_id, property FROM "
                "current_values WHERE standing='unverified_update')")[0][0]
    disputed = q("SELECT COUNT(*) FROM (SELECT DISTINCT entity_id, property FROM "
                 "current_values WHERE standing='contested')")[0][0]

    scopes = []
    from .scopes import scope_members
    for name, type_name, criteria in q("SELECT name, type, criteria FROM watchlists "
                                       "WHERE type IS NOT NULL ORDER BY name"):
        try:
            members, _ = scope_members(store, schema, name, cfg=cfg)
        except Exception:                  # noqa: BLE001 - a broken scope is not the page's
            continue
        scopes.append({"name": name, "type": type_name, "members": len(members),
                       "criteria": _first_sentence(criteria)})
    return {"title": title, "about": about, "types": types,
            "sources": {"count": src[0], "publishers": src[1],
                        "from": (src[2] or "")[:7], "to": (src[3] or "")[:7]},
            "corroborated": (firm or 0, total or 0), "backers": backers,
            "waiting": waiting,
            "disputed": disputed, "scopes": scopes,
            "packs": _by_pack(schema, types, scopes)}


def _by_pack(schema: Schema, types: list[dict], scopes: list[dict]) -> list[dict]:
    """What the graph holds, a heading per pack (D68c): each pack's own first
    sentence, its types as `types` has them, and the scopes that track them. A
    pack something is tracked in comes first, being what the graph is for; then
    the pack holding most."""
    groups = []
    for pk in schema.packs.values():
        held = [t for t in types if t["type"] in pk.entities]
        tracked = [s for s in scopes if s["type"] in pk.entities]
        if not held and not tracked:       # a scope shows before its first find
            continue
        groups.append({"pack": pk.ref,
                       "heading": _first_sentence(pk.description)
                       or "Shared by every pack",
                       "types": held,
                       "scopes": tracked})
    return sorted(groups, key=lambda g: (-len(g["scopes"]),
                                         -sum(t["count"] for t in g["types"])))


def _many(n: int, type_name: str) -> str:
    """`1 data center`, `3 data centers`."""
    word = type_name.replace("_", " ") if n == 1 else plural(type_name).lower()
    return f"{n:,} {word}"


def _num(x: float) -> str:
    return f"{x:,.0f}" if abs(x) >= 10 else f"{x:,.1f}"


def front_page(ov: dict, db: str, queries_: dict, built: str | None) -> str:
    """The front page as HTML: what this is about, what it holds, how well it is
    sourced, what is tracked, how to read it (D54)."""
    from html import escape as e

    def link(path: str, text: str) -> str:
        return f'<a href="{e(db)}/{e(path)}">{e(text)}</a>'

    out = [f"<p><strong>{e(ov['about'] or ov['title'])}</strong> Every value here comes "
           "from a claim that cites a source and quotes it.</p>", "<h3>What it holds</h3>"]
    for group in ov["packs"]:
        out.append(f"<h4>{e(group['heading'])}</h4><ul>")
        for t in group["types"]:
            bits = []
            for b in t["breakdowns"]:
                vals = " · ".join(f"{e(str(v))} {n}" for v, n in b["values"])
                said = "" if b["stated"] == t["count"] else f" ({b['stated']} of {t['count']} say)"
                bits.append(f"by {e(b['property'])}{said}: {vals}" + (" · …" if b["more"] else ""))
            for tot in t["totals"]:
                bits.append(f"<code>{e(tot['property'])}</code> totals {_num(tot['sum'])} "
                            f"{e(tot['unit'])} across the {tot['of']} that state it")
            if t["linked"]:
                bits.append("most connected: " + ", ".join(
                    f"{e(x['name'])} ({e(_many(x['count'], x['to']))})"
                    for x in t["linked"]))
            held = _many(t["count"], t["type"])
            out.append(f"<li>{link('v_' + t['type'], held)}"
                       + (" — " + "; ".join(bits) if bits else "") + "</li>")
        for sc in group["scopes"]:
            out.append(f"<li>Tracked: <strong>{e(sc['name'])}</strong> — "
                       f"{e(_many(sc['members'], sc['type']))}"
                       + (f": {e(sc['criteria'])}" if sc["criteria"] else "") + "</li>")
        out.append("</ul>")
    s, (firm, total) = ov["sources"], ov["corroborated"]
    share = f"{firm:,} of {total:,} current values"
    span = f", published {s['from']} to {s['to']}" if s["from"] else ""
    out.append("<h3>How well sourced</h3>")
    out.append(f"<p>{s['count']} sources from {s['publishers']} publishers{span}. {share} of "
               "rest on two or more independent sources"
               + ("; the sources most values rest on are " + ", ".join(
                   f"{e(d)} ({n:,})" for d, n in ov["backers"]) if ov["backers"] else "")
               + ". "
               + (link("unverified_updates", f"{ov['waiting']} newer values")
                  if "unverified_updates" in queries_ else f"{ov['waiting']} newer values")
               + f" wait for a second source, and {ov['disputed']} "
                 f"{'is' if ov['disputed'] == 1 else 'are'} disputed.</p>")
    out.append("<h3>How to read it</h3>")
    out.append("<p>Each type's page has one row per entity and a column per property; "
               "click an id for every value it holds and the quote behind each. "
               f"{link('current_values', 'Every value, with its standing')} also holds what "
               "is not yet believed: <code>unverified_update</code> (newer, waiting for a "
               "second source), <code>contested</code>, <code>projection</code> and "
               "<code>rumour</code>.</p>")
    asks = " · ".join(link(n, q_["title"]) for n, q_ in queries_.items() if n != "entity")
    if asks:
        out.append(f"<p><strong>Saved questions:</strong> {asks}</p>")
    if built:
        out.append(f"<p><small>Built {e(built[:16].replace('T', ' '))} UTC. Read-only: SQL "
                   "answers questions and never changes anything.</small></p>")
    return "".join(out)


def datasette_metadata(store: Store, schema: Schema, db_name: str, *,
                       hide: tuple[str, ...] = (), tables: set[str] | None = None,
                       base: str = "/", cfg: Config | None = None) -> dict:
    """What Datasette shows about a graph (D50, D51e, D54): a front page saying what
    this is and where to start, a readable title and column descriptions for each
    view, the internals hidden, and the saved questions as canned queries.

    `tables` limits it to what a file holds (an export has no claims table).
    """
    present = tables if tables is not None else {
        r[0] for r in store.db.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
    counts = dict(store.db.execute(
        "SELECT type, COUNT(DISTINCT entity_id) FROM current_values "
        "WHERE standing='current' GROUP BY type").fetchall()) \
        if "current_values" in present else {}
    # a type nothing is held of says nothing: its view is hidden, and so is a
    # saved question that reads only such views
    views = {v: t for v, t in view_names(schema).items() if v in present and counts.get(t)}
    empty = {v for v in view_names(schema) if v in present and v not in views}
    out: dict = {v: {"hidden": True} for v in empty}
    for view, t in views.items():
        out[view] = {"title": f"{plural(t)} — what we believe now",
                     "description": (schema.entity(t).description or "")
                     + (" " if schema.entity(t).description else "")
                     + f"One row per {t.replace('_', ' ')}, current values only. "
                       "Click an id for every value and the quote behind it.",
                     "sort": "name",
                     "columns": _column_about(schema, t),
                     "facets": [c for c in ("region", "status", "type", "party", "house")
                                if c in schema.entity(t).properties]}
    if "current_values" in present:
        out["current_values"] = {
            "title": "Every value, with its standing",
            "description": "One row per value an entity holds, per relation it has and "
                           "per relation pointing at it — what we believe (standing = "
                           "current) and, beside it, what is waiting, disputed, forecast "
                           "or rumoured.",
            "sort": "name", "columns": COLUMN_ABOUT,
            "facets": ["standing", "type", "property"]}
    for name, (title, about) in EVIDENCE_ABOUT.items():
        if name in present:
            out[name] = {"title": title, "description": about}
    if "sources" in present:
        out["sources"]["label_column"] = "url"
    if "changesets" in present:
        out["changesets"] = {"label_column": "label"}
    for name in present:
        if name.startswith("sqlite_") or name in views or name in SHOWN or name in empty:
            continue
        out.setdefault(name, {})["hidden"] = True
    for name in hide:
        out.setdefault(name, {})["hidden"] = True

    canned = {}
    if {"current_values", "claims", "events", "sources"} <= present:
        canned["entity"] = {"sql": ENTITY_SQL, "title": "One entity, value by value",
                            "description": "every value an entity holds, each with the "
                                           "quote and source behind it",
                            "params": ["id"], "hide_sql": True}
    for q in queries(store, schema):
        if q["name"] in canned:
            continue
        canned[q["name"]] = {"sql": q["sql"],
                             "title": q["name"].replace("_", " ").capitalize(),
                             "description": q["description"] or "",
                             "params": [m for m in dict.fromkeys(_blank_params(q["sql"]))]}
    canned = {k: v for k, v in canned.items() if _compiles(store, v["sql"], present)
              and not _reads_only(v["sql"], empty)}

    db = f"{base.rstrip('/')}/{db_name}"
    ov = overview(store, schema, cfg)
    front = front_page(ov, db, canned, _meta(store, "views_built_at"))
    from html import escape
    home = base if base.endswith("/") else base + "/"
    tables = (f"<p>The tables and views behind <strong>{escape(ov['title'])}</strong>. "
              f'Start from <a href="{escape(home)}">the front page</a>: it says what the '
              "graph holds and links each type's page.</p>")
    # the front page is `/`; the database page is its tables (D68c)
    return {"title": ov["title"], "description_html": front,
            "databases": {db_name: {"title": ov["title"], "description_html": tables,
                                    "tables": out, "queries": canned}}}


def _reads_only(sql: str, empty: set[str]) -> bool:
    """Does a query read type views, all of them empty?"""
    import re
    read = set(re.findall(r"\bv_\w+", sql))
    return bool(read) and read <= empty


def _compiles(store: Store, sql: str, present: set[str]) -> bool:
    """A canned query only where the file holds every table it reads: an export
    has no claims, so the entity page is left out there."""
    import re
    named = set(re.findall(r"\b(?:FROM|JOIN)\s+([A-Za-z_]\w*)", sql, re.I))
    return named <= present | {"json_each"}


def check_pack_queries(schema: Schema) -> None:
    """For `analects schema test`: raise a PackError naming every query that does not compile."""
    problems = validate_queries(schema)
    if problems:
        raise PackError("\n".join(problems))


def visible(conn: sqlite3.Connection, rows: list[dict], type_name: str,
            hidden: frozenset[str] | set[str]) -> list[dict]:
    """A per-type view's rows with nothing kept local in them (D66).

    A `v_<type>` row folds every current value of an entity into a column, and
    the table it is built from does not know what a person kept local. A cell
    whose claims include one kept local is computed again from the claims that
    may be shown — or left empty, when there are none — so a kept-local value
    never reaches a page, a download or a map built from these rows."""
    if not hidden or not rows:
        return rows
    affected: dict[str, dict[str, str]] = {}
    for ent, prop, kind, ids in conn.execute(
            "SELECT entity_id, property, kind, claim_ids FROM current_values "
            "WHERE type = ? AND standing = 'current' AND kind IN ('property', 'relation')",
            (type_name,)):
        if any(c in hidden for c in json.loads(ids or "[]")):
            affected.setdefault(ent, {})[prop] = kind
    if not affected:
        return rows
    out = []
    for row in rows:
        cells = affected.get(row.get("id"))
        if not cells:
            out.append(row)
            continue
        row = dict(row)
        for prop, kind in cells.items():
            col = prop if prop in row else f"{prop}_edge"
            if col not in row:
                continue
            shown = current(conn, row["id"], prop, kind=kind, hidden=hidden)
            vals = [r["object_name"] if kind == "relation" else r["value"] for r in shown]
            if not vals:
                row[col] = None
            elif len(vals) == 1 and not isinstance(row[col], str):
                row[col] = vals[0]
            else:
                row[col] = "; ".join(str(v) for v in vals)
        if row.get("claim_ids"):
            ids = json.loads(row["claim_ids"]) if isinstance(row["claim_ids"], str) \
                else row["claim_ids"]
            row["claim_ids"] = json.dumps([c for c in ids if c not in hidden])
        out.append(row)
    return out


def current(conn: sqlite3.Connection, entity_id: str, prop: str, *, kind: str = "property",
            hidden: frozenset[str] | set[str] = frozenset()) -> list[dict[str, Any]]:
    """What the graph believes of one property or relation of an entity now: each
    current row, with the claims behind it (D63). A row whose every claim is kept
    local is left out; a relation row carries the attributes of its first claim
    shown. Merged entities, retractions, supersession and expiry are the
    engine's, as for every row of the table."""
    cur = conn.execute(
        "SELECT cv.value, cv.value_num, cv.object_id, cv.object_name, cv.claim_ids "
        "FROM current_values cv WHERE cv.entity_id = ? AND cv.property = ? "
        "AND cv.kind = ? AND cv.standing = 'current'", (entity_id, prop, kind))
    out = []
    for value, num, obj, obj_name, claim_ids in cur.fetchall():
        shown = [c for c in json.loads(claim_ids or "[]") if c not in hidden]
        if not shown or (obj and obj in hidden):
            continue
        if num is not None and float(num).is_integer():
            num = int(num)
        row = {"value": num if num is not None and kind == "property" else value,
               "object_id": obj, "object_name": obj_name, "claim_ids": shown}
        if kind == "relation":
            got = conn.execute("SELECT json_extract(value, '$.attributes') FROM claims "
                               "WHERE id = ?", (shown[0],)).fetchone()
            row["attributes"] = json.loads(got[0]) if got and got[0] else {}
        out.append(row)
    return out


def name_of(conn: sqlite3.Connection, entity_id: str) -> str:
    """An entity's name, as the table holds it."""
    got = conn.execute("SELECT name FROM current_values WHERE entity_id = ? AND name "
                       "IS NOT NULL LIMIT 1", (entity_id,)).fetchone()
    return got[0] if got else entity_id
