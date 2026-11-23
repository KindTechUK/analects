"""SQLite store.

Append-only (D4, hard rule 2): rows are inserted, never updated, with ONE
exception — the `status` column moves staged -> merged | rejected, and
`merged_at` is stamped when it does. Nothing else is ever mutated; a correction
is a new claim and a withdrawal is a retraction claim.

Everything goes through this module so the storage can later move behind a
different backend (D2) without touching the core.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from ..env import env
from ..ids import new_id

SCHEMA_VERSION = 16

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS changesets (
    id          TEXT PRIMARY KEY,
    label       TEXT,
    status      TEXT NOT NULL,          -- open | sealed (exported, D47c) | closed
    opened_at   TEXT NOT NULL,
    closed_at   TEXT
    -- slice 21 adds, by migration: contributor, agent, mode, scope, instance_id.
    -- A changeset is one owner's session of work (D47b); `label` is its intent.
);

CREATE TABLE IF NOT EXISTS sources (
    id              TEXT PRIMARY KEY,
    url             TEXT NOT NULL UNIQUE,   -- normalised
    url_raw         TEXT NOT NULL,
    domain          TEXT NOT NULL,
    publisher       TEXT,
    published_at    TEXT,                   -- partial dates allowed
    source_type     TEXT NOT NULL,
    snapshot        BLOB,                   -- zlib-compressed page text
    snapshot_sha    TEXT,
    created_at      TEXT NOT NULL
);

-- Every distinct text ever supplied for a source, kept (D41). A page that
-- changed between two readings, or a register queried twice, is two captures of
-- one document — and an event's quote is checked against, and bound to, the one
-- the reader actually had in front of them.
CREATE TABLE IF NOT EXISTS captures (
    id              TEXT PRIMARY KEY,
    source_id       TEXT NOT NULL REFERENCES sources(id),
    sha             TEXT NOT NULL,
    body            BLOB NOT NULL,          -- zlib-compressed page text
    chars           INTEGER NOT NULL,
    captured_at     TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS captures_unique ON captures(source_id, sha);
-- slice 22 adds, by migration, `withheld`: a capture that came from a dataset
-- without its text, because the source may not be redistributed (D47d).

-- Rows this graph keeps to itself: never written to a dataset, and neither is
-- anything that depends on them (D47f). Local bookkeeping; never exported.
CREATE TABLE IF NOT EXISTS kept_local (
    id              TEXT PRIMARY KEY,       -- the row kept back
    target_table    TEXT NOT NULL,
    why             TEXT NOT NULL,
    created_at      TEXT NOT NULL
);

-- Where this graph's rows came from, when it was rebuilt from a dataset (D47c).
CREATE TABLE IF NOT EXISTS bundles (
    id              TEXT PRIMARY KEY,       -- bd_<content hash>
    kind            TEXT NOT NULL,          -- changeset | decisions
    changeset_id    TEXT,
    instance_id     TEXT,                   -- the database it was exported from
    exported_by     TEXT,
    exported_at     TEXT,
    path            TEXT,
    rebuilt_at      TEXT NOT NULL
);
-- slice 24 adds, by migration, `base`: the newest bundle the exporting graph
-- had taken in, so a reader can tell what its writer had not seen (D47o).

-- "I am sweeping this channel until then" (D47n). Local to this graph: two
-- agents fanned out from it never sweep one channel at once. Never exported.
CREATE TABLE IF NOT EXISTS leases (
    id              TEXT PRIMARY KEY,
    scope           TEXT NOT NULL,
    channel         TEXT NOT NULL,
    contributor     TEXT,
    agent           TEXT,
    instance_id     TEXT,
    claimed_at      TEXT NOT NULL,
    expires_at      TEXT NOT NULL,
    released_at     TEXT,
    sweep_id        TEXT
);
CREATE INDEX IF NOT EXISTS leases_channel ON leases(scope, channel);

-- "This gap does not apply here, because…" (D48c). Part of someone's work, so
-- it rides their changeset and travels in its bundle; it stops counting once
-- the entity changes, so nothing stays hidden for good.
CREATE TABLE IF NOT EXISTS dismissals (
    id              TEXT PRIMARY KEY,
    entity_id       TEXT NOT NULL,
    rule            TEXT NOT NULL,
    property        TEXT,
    why             TEXT NOT NULL,
    contributor     TEXT,
    agent           TEXT,
    changeset_id    TEXT,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS dismissals_entity ON dismissals(entity_id);

-- A refresh: gap worklists sent out as research tasks (D49). The run, what each
-- task came back with, and a checker's word on whether a quote supports its
-- value (D49b) are all part of someone's work, so they ride their changeset
-- and travel in its bundle, like the sweep log.
CREATE TABLE IF NOT EXISTS refreshes (
    id              TEXT PRIMARY KEY,
    label           TEXT NOT NULL,
    target          TEXT,
    props           TEXT,
    contributor     TEXT,
    agent           TEXT,
    changeset_id    TEXT,
    created_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (
    id              TEXT PRIMARY KEY,
    refresh_id      TEXT,
    entity_id       TEXT NOT NULL,
    property        TEXT NOT NULL,
    outcome         TEXT NOT NULL,
    note            TEXT,
    contributor     TEXT,
    agent           TEXT,
    changeset_id    TEXT,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS attempts_entity ON attempts(entity_id, property);
CREATE TABLE IF NOT EXISTS judgements (
    id              TEXT PRIMARY KEY,
    target_table    TEXT NOT NULL,
    target_id       TEXT NOT NULL,
    verdict         TEXT NOT NULL,
    why             TEXT,
    contributor     TEXT,
    agent           TEXT,
    changeset_id    TEXT,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS judgements_target ON judgements(target_id);

CREATE TABLE IF NOT EXISTS events (
    id              TEXT PRIMARY KEY,
    source_id       TEXT NOT NULL REFERENCES sources(id),
    locator         TEXT NOT NULL,
    quote           TEXT NOT NULL,
    quote_key       TEXT NOT NULL,          -- normalised, for reuse detection
    quote_verified  INTEGER NOT NULL,
    observed_at     TEXT,
    changeset_id    TEXT NOT NULL REFERENCES changesets(id),
    status          TEXT NOT NULL,          -- staged | merged | rejected
    created_at      TEXT NOT NULL,
    merged_at       TEXT
);
CREATE INDEX IF NOT EXISTS events_reuse ON events(source_id, locator, quote_key);

CREATE TABLE IF NOT EXISTS entities (
    id              TEXT PRIMARY KEY,
    type            TEXT NOT NULL,
    pack            TEXT NOT NULL,
    pack_version    TEXT NOT NULL,
    created_from    TEXT REFERENCES events(id),
    changeset_id    TEXT NOT NULL REFERENCES changesets(id),
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    merged_at       TEXT
);
CREATE INDEX IF NOT EXISTS entities_type ON entities(type, status);

CREATE TABLE IF NOT EXISTS claims (
    id              TEXT PRIMARY KEY,
    entity_id       TEXT NOT NULL REFERENCES entities(id),
    property        TEXT NOT NULL,
    value           TEXT NOT NULL,          -- JSON: {"value":…, "raw":…, "unit":…}
    kind            TEXT NOT NULL,          -- stated | projection | derived | rumoured
    retracted       INTEGER NOT NULL DEFAULT 0,
    event_id        TEXT NOT NULL REFERENCES events(id),
    method          TEXT,                   -- derived claims
    inputs          TEXT,                   -- derived claims: JSON list of claim ids
    valid_from      TEXT,
    valid_to        TEXT,
    ended           TEXT,                   -- on | by: valid_to is when it stopped (D52)
    period          TEXT,
    recorded_at     TEXT NOT NULL,          -- source publication date (D18)
    pack_version    TEXT NOT NULL,
    changeset_id    TEXT NOT NULL REFERENCES changesets(id),
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    merged_at       TEXT
);
CREATE INDEX IF NOT EXISTS claims_entity ON claims(entity_id, property, status);

-- Compiled truth: an analyst's current view of an entity, labelled inference,
-- never evidence. Versioned by insertion; the latest merged row is shown (D14b).
CREATE TABLE IF NOT EXISTS truths (
    id              TEXT PRIMARY KEY,
    entity_id       TEXT NOT NULL REFERENCES entities(id),
    text            TEXT NOT NULL,
    changeset_id    TEXT NOT NULL REFERENCES changesets(id),
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    merged_at       TEXT
);

-- Things that could not be placed: no site, no quotable source, two candidate
-- entities, out of scope (D14c). Closed by a row in `closures`, never edited.
CREATE TABLE IF NOT EXISTS deferred (
    id              TEXT PRIMARY KEY,
    text            TEXT NOT NULL,
    reason          TEXT NOT NULL,
    source_url      TEXT,
    entity_id       TEXT REFERENCES entities(id),
    changeset_id    TEXT NOT NULL REFERENCES changesets(id),
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    merged_at       TEXT
);

-- Open questions: not facts to store, but things that need answering (D14a).
CREATE TABLE IF NOT EXISTS questions (
    id              TEXT PRIMARY KEY,
    entity_id       TEXT NOT NULL REFERENCES entities(id),
    text            TEXT NOT NULL,
    changeset_id    TEXT NOT NULL REFERENCES changesets(id),
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    merged_at       TEXT
);

-- Closing a deferred item or a question is itself a staged, append-only row:
-- resolved (into a claim or entity), answered (from an event), or dropped (why).
CREATE TABLE IF NOT EXISTS closures (
    id              TEXT PRIMARY KEY,
    target_id       TEXT NOT NULL,
    kind            TEXT NOT NULL,          -- resolved | answered | dropped
    into_id         TEXT,
    event_id        TEXT REFERENCES events(id),
    why             TEXT,
    changeset_id    TEXT NOT NULL REFERENCES changesets(id),
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    merged_at       TEXT
);

-- Watchlists are saved selections, not graph data: not staged, freely edited.
CREATE TABLE IF NOT EXISTS watchlists (
    name            TEXT PRIMARY KEY,
    type            TEXT,
    query           TEXT,                   -- JSON list of where-clauses
    ids             TEXT,                   -- JSON list of entity ids
    props           TEXT,                   -- JSON list: what a sweep is about
    created_at      TEXT NOT NULL
);

-- Named SQL a person saved in this graph (D50b). Like a watchlist: a saved
-- question, not graph data — never staged, never exported.
CREATE TABLE IF NOT EXISTS saved_queries (
    name            TEXT PRIMARY KEY,
    sql             TEXT NOT NULL,
    description     TEXT,
    created_at      TEXT NOT NULL
);

-- What we believe now, one row per value, relation or incoming relation, each
-- naming the claims behind it (D50). Derived, like an index: rebuilt from the
-- claims whenever it is stale, never staged, never exported. Read it through
-- `analects sql`; never write to it.
CREATE TABLE IF NOT EXISTS current_values (
    entity_id       TEXT NOT NULL,
    type            TEXT NOT NULL,
    name            TEXT,
    property        TEXT NOT NULL,
    kind            TEXT NOT NULL,          -- property | relation | relation_in
    standing        TEXT NOT NULL,          -- current | unverified_update | contested
                                            -- | projection | rumour
    value           TEXT,
    value_num       REAL,
    unit            TEXT,
    currency        TEXT,
    object_id       TEXT,
    object_name     TEXT,
    object_type     TEXT,
    valid_from      TEXT,
    since           TEXT,
    score           REAL,
    sources         INTEGER,
    unverified      INTEGER NOT NULL DEFAULT 0,
    contested       INTEGER NOT NULL DEFAULT 0,
    claim_ids       TEXT NOT NULL,          -- JSON list
    built_at        TEXT NOT NULL,
    label           TEXT                    -- how it reads from this end: `← data_center.owner`
);
CREATE INDEX IF NOT EXISTS current_values_entity ON current_values(entity_id);
CREATE INDEX IF NOT EXISTS current_values_prop ON current_values(type, property);

-- Human decisions about identity: same_as, different_from, reattribution.
-- Written from slice 4; the table exists now so ids and cascades are stable.
CREATE TABLE IF NOT EXISTS decisions (
    id              TEXT PRIMARY KEY,
    kind            TEXT NOT NULL,
    a_id            TEXT NOT NULL,
    b_id            TEXT,
    why             TEXT,
    event_id        TEXT REFERENCES events(id),
    changeset_id    TEXT NOT NULL REFERENCES changesets(id),
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    merged_at       TEXT
);

-- Every merge and rejection, one row per row it changed (D44). Append-only: a
-- status says WHAT a row is now; this says who let it in or kept it out, how,
-- and why. `actor` is declared by the caller, never verified — the same CLI is
-- run by people and by agents — and `surface` is recorded by the code.
CREATE TABLE IF NOT EXISTS reviews (
    id              TEXT PRIMARY KEY,
    target_table    TEXT NOT NULL,
    target_id       TEXT NOT NULL,
    action          TEXT NOT NULL,          -- merged | rejected
    actor           TEXT NOT NULL,          -- user | agent | unknown (declared)
    surface         TEXT NOT NULL,          -- cli | mcp | api
    via             TEXT NOT NULL,          -- named | policy | release | import
    root_id         TEXT,                   -- the id the call named, for dependents
    why             TEXT,
    changeset_id    TEXT,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reviews_target ON reviews(target_id);

-- "The set is N, according to S, as of D" (D45b). Staged and cited like a claim:
-- a count is a statement a document makes, and it can be wrong.
CREATE TABLE IF NOT EXISTS coverage (
    id              TEXT PRIMARY KEY,
    scope           TEXT NOT NULL,
    count           INTEGER NOT NULL,
    qualifier       TEXT,                   -- "contracted hyperscale campuses"
    as_of           TEXT,
    event_id        TEXT NOT NULL REFERENCES events(id),
    changeset_id    TEXT NOT NULL REFERENCES changesets(id),
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    merged_at       TEXT
);

-- Where a scope's new members and updates show up (D45c). Configuration, like a
-- watchlist: not graph data, not staged.
CREATE TABLE IF NOT EXISTS channels (
    id              TEXT PRIMARY KEY,
    scope           TEXT NOT NULL,
    name            TEXT NOT NULL,
    kind            TEXT NOT NULL,          -- newsroom | tracker | register | press | importer | query
    how             TEXT,                   -- a URL, a query template, an importer name
    role            TEXT NOT NULL,          -- discovery | evidence
    cadence_days    INTEGER,
    local_only      INTEGER NOT NULL DEFAULT 0,
    note            TEXT,
    created_at      TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS channels_unique ON channels(scope, name);

-- One run of the discovery loop: which channels were looked at, and what came
-- back. The only record of "when did we last look where" (D45c).
CREATE TABLE IF NOT EXISTS sweeps (
    id              TEXT PRIMARY KEY,
    scope           TEXT NOT NULL,
    checked         TEXT NOT NULL,          -- JSON [{channel, found, note}]
    actor           TEXT NOT NULL,
    surface         TEXT NOT NULL,
    note            TEXT,
    created_at      TEXT NOT NULL
);

-- Something a channel pointed at that is not (yet) a member. A pointer, never
-- evidence. What became of it is a separate append-only row, so an excluded or
-- unfindable candidate is remembered rather than rediscovered (D45c).
CREATE TABLE IF NOT EXISTS candidates (
    id              TEXT PRIMARY KEY,
    scope           TEXT NOT NULL,
    name            TEXT NOT NULL,
    channel         TEXT,
    url             TEXT,
    note            TEXT,
    sweep_id        TEXT,
    local_only      INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS candidates_scope ON candidates(scope);

CREATE TABLE IF NOT EXISTS dispositions (
    id              TEXT PRIMARY KEY,
    candidate_id    TEXT NOT NULL REFERENCES candidates(id),
    disposition     TEXT NOT NULL,          -- matched | added | excluded | unsourced | duplicate | open
    entity_id       TEXT,
    rule            TEXT,                   -- the exclusion it falls under
    why             TEXT,
    actor           TEXT NOT NULL,
    surface         TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS dispositions_candidate ON dispositions(candidate_id);

-- Every request this graph made of someone else's server, and how it went
-- (D58). Nothing here is evidence: it is how a run knows it read a page an hour
-- ago, has asked one council for enough today, or was refused last time. Never
-- exported: it is this machine's manners, not the dataset's content.
CREATE TABLE IF NOT EXISTS reads (
    id              TEXT PRIMARY KEY,
    url             TEXT NOT NULL,          -- normalised
    host            TEXT NOT NULL,
    server          TEXT NOT NULL,          -- the address it resolved to: many
                                            -- councils sit behind one front door
    ok              INTEGER NOT NULL,
    kept            TEXT,                   -- what the reader kept of it: the rows
                                            -- it reads, never the page (D57)
    why             TEXT,                   -- why it could not be read
    read_at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reads_url ON reads(url, read_at);
CREATE INDEX IF NOT EXISTS reads_server ON reads(server, read_at);

-- What a research run used, as whoever ran it disclosed it: one row per model
-- (D60). Counts only, never a prompt or a transcript. It is what was done, like
-- a sweep, so it travels with its changeset; `analects footprint` turns it into an
-- estimate, never stored, since the coefficients will improve.
CREATE TABLE IF NOT EXISTS usage (
    id                  TEXT PRIMARY KEY,
    scope               TEXT NOT NULL,
    sweep_id            TEXT,               -- the run it describes, when recorded
    about_changeset     TEXT,               -- the work it paid for, when not a sweep
    changeset_id        TEXT NOT NULL,      -- where it was recorded: it travels in it
    contributor         TEXT,
    agent               TEXT,
    label               TEXT,
    part                TEXT NOT NULL DEFAULT 'research',  -- or tooling: mostly
                                            -- building the tool, not this data
    provider            TEXT,
    model               TEXT NOT NULL,
    known               TEXT NOT NULL,      -- measured | reported | estimated | unknown
    basis               TEXT,               -- how it was known
    requests            INTEGER,
    input_tokens        INTEGER,            -- fresh input, not read from a cache
    cached_input_tokens INTEGER,
    cache_write_tokens  INTEGER,
    output_tokens       INTEGER,            -- reasoning included
    reasoning_tokens    INTEGER,            -- of which reasoning
    web_searches        INTEGER,
    page_fetches        INTEGER,
    active_seconds      REAL,
    started_at          TEXT,
    ended_at            TEXT,
    note                TEXT,
    local_only          INTEGER NOT NULL DEFAULT 0,
    created_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS usage_scope ON usage(scope, created_at);
"""

STAGED_TABLES = ("events", "entities", "claims", "truths", "deferred", "questions",
                 "closures", "decisions", "coverage")

#: Where someone looked and what they found (D45c). Part of a changeset's work,
#: so they travel in its bundle, but never staged: they say what was done, not
#: what is true (D47m).
LOG_TABLES = ("sweeps", "candidates", "dispositions", "dismissals",
              "refreshes", "attempts", "judgements", "usage")


_tick = 0


def utcnow() -> str:
    """Microsecond resolution: at one second, rows written in the same second
    tied on `created_at` and came back in arbitrary order — which is how a
    person briefly got labelled by their alias instead of their name.

    `ANALECTS_NOW` pins the clock for golden sessions (D26f): each call then returns
    that instant plus one more microsecond, so output is reproducible on any day
    and rows still sort in the order they were written.
    """
    pinned = env("NOW")
    if pinned:
        global _tick
        _tick += 1
        base = datetime.fromisoformat(pinned)
        if base.tzinfo is None:
            base = base.replace(tzinfo=timezone.utc)
        from datetime import timedelta
        return (base + timedelta(microseconds=_tick)).isoformat(timespec="microseconds")
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def clock_date() -> date:
    """Today on the same clock: `ANALECTS_NOW`'s date when a session pins it (D26g),
    the machine's otherwise. Not `utcnow()[:10]`, which would spend a tick and
    move an unpinned date to UTC.
    """
    pinned = env("NOW")
    return datetime.fromisoformat(pinned).date() if pinned else date.today()


@dataclass
class Row:
    """A thin dict wrapper so callers read row.field rather than row['field']."""

    table: str
    data: dict[str, Any]

    def __getattr__(self, name: str) -> Any:
        try:
            return self.data[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def get(self, name: str, default: Any = None) -> Any:
        return self.data.get(name, default)

    @property
    def value_obj(self) -> Any:
        return json.loads(self.data["value"])


class Store:
    def __init__(self, path: Path, *, wal: bool = False):
        self.path = path
        self.db = sqlite3.connect(path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        # several writers — a hosted server's requests — wait for each other
        # rather than failing; WAL lets readers go on while one writes (D51)
        self.db.execute("PRAGMA busy_timeout = 10000")
        if wal:
            self.db.execute("PRAGMA journal_mode = WAL")
        self.db.executescript(SCHEMA)
        self._migrate()
        self.db.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        # This database's own id, set once and never changed: the name a bundle
        # carries when rows leave it (D47b).
        self.db.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('instance_id', ?)",
                        (new_id("instance"),))
        self._batch = 0
        # Who is writing through this store. None means "resolve from the
        # environment" (who.whoami); the MCP server sets it per call.
        self.who = None
        self.db.commit()

    # ------------------------------------------------------------ batches

    @contextmanager
    def immediate(self):
        """Check-then-write as one step: take the write lock BEFORE reading, so
        two writers cannot both see a channel free and both claim it (D51c)."""
        if self._batch:
            yield self
            return
        self.db.commit()
        self.db.execute("BEGIN IMMEDIATE")
        self._batch += 1
        try:
            yield self
        except BaseException:
            self._batch -= 1
            self.db.rollback()
            raise
        self._batch -= 1
        self.db.commit()

    @contextmanager
    def batch(self):
        """Run several writes as one unit: all of them land, or none do (D31).

        Writes normally commit one row at a time. An ops batch is a single unit
        of work, so a failure halfway through must not leave half a site in the
        database. Nesting is allowed; only the outermost block commits.
        """
        self._batch += 1
        try:
            yield self
        except BaseException:
            if self._batch == 1:
                self.db.rollback()
            raise
        finally:
            self._batch -= 1
        if self._batch == 0:
            self.db.commit()

    def commit(self) -> None:
        """Commit, unless we are inside a batch that will commit for us."""
        if self._batch == 0:
            self.db.commit()

    def _migrate(self) -> None:
        """Additive migrations only: new columns, never rewritten rows (D24)."""
        for table, column, decl in (("claims", "inputs", "TEXT"),
                                    ("events", "capture_sha", "TEXT"),
                                    # a watchlist becomes a scope (D45)
                                    ("watchlists", "anchor", "TEXT"),
                                    ("watchlists", "anchor_edges", "TEXT"),
                                    ("watchlists", "criteria", "TEXT"),
                                    ("watchlists", "exclusions", "TEXT"),
                                    ("candidates", "fields", "TEXT"),
                                    # who owns a changeset, and who decided (D47b)
                                    ("changesets", "contributor", "TEXT"),
                                    ("changesets", "agent", "TEXT"),
                                    ("changesets", "mode", "TEXT"),
                                    ("changesets", "scope", "TEXT"),
                                    ("changesets", "instance_id", "TEXT"),
                                    ("reviews", "contributor", "TEXT"),
                                    ("reviews", "agent", "TEXT"),
                                    ("sweeps", "contributor", "TEXT"),
                                    ("sweeps", "agent", "TEXT"),
                                    ("dispositions", "contributor", "TEXT"),
                                    ("dispositions", "agent", "TEXT"),
                                    # a capture a dataset carried without its text (D47d)
                                    ("captures", "withheld", "INTEGER NOT NULL DEFAULT 0"),
                                    # the sweep log travels with a changeset (D47m)
                                    ("sweeps", "changeset_id", "TEXT"),
                                    ("sweeps", "local_only", "INTEGER NOT NULL DEFAULT 0"),
                                    ("candidates", "changeset_id", "TEXT"),
                                    ("dispositions", "changeset_id", "TEXT"),
                                    # a scope shared as a dataset file (D47l)
                                    ("watchlists", "shared", "INTEGER NOT NULL DEFAULT 0"),
                                    ("bundles", "base", "TEXT"),
                                    # which signed-in client holds a lease (D51c)
                                    ("leases", "session", "TEXT"),
                                    ("current_values", "label", "TEXT"),
                                    # a value that stopped, not one withdrawn (D52)
                                    ("claims", "ended", "TEXT"),
                                    # a research run's report, what it taught about
                                    # a channel, and the run a search belongs to (D55)
                                    ("sweeps", "report", "TEXT"),
                                    ("channels", "lessons", "TEXT"),
                                    ("attempts", "sweep_id", "TEXT")):
            existing = {r["name"] for r in
                        self.db.execute(f"PRAGMA table_info({table})")}
            if column not in existing:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
        self.db.commit()

    # ------------------------------------------------------------- changesets

    def instance_id(self) -> str:
        return self.db.execute(
            "SELECT value FROM meta WHERE key='instance_id'").fetchone()["value"]

    def meta(self, key: str) -> str | None:
        """What the graph says about itself: its packs, title and about (D68)."""
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value))
        self.db.commit()

    def current_who(self):
        """Who is writing: set on the store, else resolved from the environment."""
        if self.who is not None:
            return self.who
        from .who import whoami
        return whoami()

    def open_changeset(self, label: str | None = None, who=None) -> str:
        """Return the writer's open changeset, opening one if needed (D4, D47b).

        Each owner — a handle, the agent acting for it, and the mode — has its
        own: two agents staging at once never share one, and one agent staging
        again carries on where it left off.
        """
        who = who or self.current_who()
        row = self.db.execute(
            "SELECT id FROM changesets WHERE status='open' AND contributor=? "
            "AND agent IS ? AND mode=? ORDER BY opened_at LIMIT 1",
            (who.handle, who.agent, who.mode)).fetchone()
        if row:
            return row["id"]
        return self.new_changeset(label, who=who)

    def new_changeset(self, label: str | None = None, *, scope: str | None = None,
                      who=None) -> str:
        """Open a changeset of its own: an import, a sweep, a declared piece of work."""
        who = who or self.current_who()
        cs_id = new_id("changeset")
        self.db.execute(
            "INSERT INTO changesets(id, label, status, opened_at, contributor, agent, mode,"
            " scope, instance_id) VALUES (?,?,'open',?,?,?,?,?,?)",
            (cs_id, label, utcnow(), who.handle, who.agent, who.mode, scope,
             self.instance_id()),
        )
        self.commit()
        return cs_id

    def close_decided(self) -> list[str]:
        """Close every open changeset that held work and has none left staged.

        A changeset is a session of work: once everything in it is merged or
        rejected, the next write starts a new one (D47b). One opened and still
        empty — `analects changeset start` before the first write — stays open.
        """
        closed = []
        for row in self.db.execute(
                "SELECT id FROM changesets WHERE status IN ('open', 'sealed')"):
            cs_id = row["id"]
            held = any(self.db.execute(
                f"SELECT 1 FROM {t} WHERE changeset_id=? LIMIT 1", (cs_id,)).fetchone()
                for t in (*STAGED_TABLES, *LOG_TABLES))
            if held and self.changeset_empty(cs_id):
                closed.append(cs_id)
        for cs_id in closed:
            self.close_changeset(cs_id)
        return closed

    def open_for(self, who=None) -> dict | None:
        """The writer's open changeset, if any, without opening one."""
        who = who or self.current_who()
        row = self.db.execute(
            "SELECT * FROM changesets WHERE status='open' AND contributor=? "
            "AND agent IS ? AND mode=? ORDER BY opened_at LIMIT 1",
            (who.handle, who.agent, who.mode)).fetchone()
        return self._cs_json(row) if row else None

    def start_changeset(self, intent: str | None, scope: str | None = None) -> dict:
        """Say what your open changeset is for (opening one if needed)."""
        cs_id = self.open_changeset()
        if intent is not None or scope is not None:
            self.db.execute(
                "UPDATE changesets SET label=COALESCE(?, label), scope=COALESCE(?, scope) "
                "WHERE id=?", (intent, scope, cs_id))
            self.commit()
        return self._cs_json(self.db.execute(
            "SELECT * FROM changesets WHERE id=?", (cs_id,)).fetchone())

    def changeset_list(self, *, open_only: bool = False,
                       spec: str | None = None) -> list[dict]:
        ids = set(self.changesets_from(spec)) if spec else None
        sql = "SELECT * FROM changesets"
        if open_only:
            sql += " WHERE status='open'"
        return [self._cs_json(r) for r in self.db.execute(sql + " ORDER BY opened_at")
                if ids is None or r["id"] in ids]

    def _cs_json(self, row) -> dict:
        counts = {}
        for t in STAGED_TABLES:
            for status, n in self.db.execute(
                    f"SELECT status, COUNT(*) FROM {t} WHERE changeset_id=? GROUP BY status",
                    (row["id"],)):
                counts[status] = counts.get(status, 0) + n
        keys = row.keys()
        return {"id": row["id"], "status": row["status"], "intent": row["label"],
                "by": (row["contributor"] + (f"/{row['agent']}" if row["agent"] else ""))
                      if "contributor" in keys and row["contributor"] else None,
                "mode": row["mode"] if "mode" in keys else None,
                "scope": row["scope"] if "scope" in keys else None,
                "opened_at": row["opened_at"], "closed_at": row["closed_at"],
                "staged": counts.get("staged", 0), "merged": counts.get("merged", 0),
                "rejected": counts.get("rejected", 0)}

    def seal_changeset(self, cs_id: str) -> None:
        """Exported: it takes no more writes, and its staged rows still await a
        decision (D47c). The writer's next change opens a new changeset."""
        self.db.execute("UPDATE changesets SET status='sealed' WHERE id=? AND status='open'",
                        (cs_id,))
        self.commit()

    def close_if_unused(self, cs_id: str) -> None:
        """Drop a changeset nothing was written to: a dry run, an import that found
        nothing new. It is not a piece of work, and left behind it would be an
        empty record no bundle carries (D47c)."""
        if not any(self.db.execute(
                f"SELECT 1 FROM {t} WHERE changeset_id=? LIMIT 1", (cs_id,)).fetchone()
                for t in (*STAGED_TABLES, *LOG_TABLES, "reviews")):
            self.db.execute("DELETE FROM changesets WHERE id=?", (cs_id,))
            self.commit()

    def changesets_from(self, spec: str, *, open_only: bool = False) -> list[str]:
        """The changesets a contributor owns: `ada`, `ada/tdlr` or `/tdlr`."""
        from .who import matches
        sql = "SELECT id, contributor, agent FROM changesets"
        if open_only:
            sql += " WHERE status='open'"
        return [r["id"] for r in self.db.execute(sql + " ORDER BY opened_at")
                if matches(spec, r["contributor"], r["agent"])]

    def reopen_changeset(self, cs_id: str) -> None:
        """Open a closed changeset again, for work that belongs with it."""
        self.db.execute("UPDATE changesets SET status='open', closed_at=NULL "
                        "WHERE id=? AND status='closed'", (cs_id,))
        self.commit()

    def close_changeset(self, cs_id: str) -> None:
        self.db.execute(
            "UPDATE changesets SET status='closed', closed_at=? WHERE id=?",
            (utcnow(), cs_id),
        )
        self.commit()

    def changeset_empty(self, cs_id: str) -> bool:
        return not any(
            self.db.execute(
                f"SELECT 1 FROM {t} WHERE changeset_id=? AND status='staged' LIMIT 1",
                (cs_id,),
            ).fetchone()
            for t in STAGED_TABLES
        )

    # ------------------------------------------------------------ plain rows

    def insert(self, table: str, data: dict[str, Any]) -> str:
        cols = ", ".join(data)
        marks = ", ".join("?" for _ in data)
        self.db.execute(f"INSERT INTO {table}({cols}) VALUES ({marks})",
                        tuple(data.values()))
        self.commit()
        return data["id"]

    def get(self, table: str, id_: str) -> Row | None:
        row = self.db.execute(f"SELECT * FROM {table} WHERE id=?", (id_,)).fetchone()
        return Row(table, dict(row)) if row else None

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[Row]:
        table = sql.split("FROM", 1)[1].split()[0] if "FROM" in sql else "?"
        return [Row(table, dict(r)) for r in self.db.execute(sql, tuple(params))]

    # ------------------------------------------------------ status transitions

    def set_status(self, table: str, id_: str, status: str,
                   review: dict[str, Any] | None = None) -> None:
        """Change a staged row's status, and log the decision that changed it.

        `review` carries actor, surface, via, root_id and why (D44). A merge or
        a rejection is always logged: without a review it is logged as made by
        an unknown actor through the API, never left unrecorded.
        """
        now = utcnow()
        stamp = now if status == "merged" else None
        self.db.execute(
            f"UPDATE {table} SET status=?, merged_at=? WHERE id=?", (status, stamp, id_)
        )
        if status in ("merged", "rejected"):
            review = review or {}
            row = self.db.execute(
                f"SELECT changeset_id FROM {table} WHERE id=?", (id_,)).fetchone()
            who = self.current_who()
            self.db.execute(
                "INSERT INTO reviews(id, target_table, target_id, action, actor, surface,"
                " via, root_id, why, changeset_id, created_at, contributor, agent)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (new_id("review"), table, id_, status,
                 review.get("actor") or "unknown", review.get("surface") or "api",
                 review.get("via") or "named",
                 review.get("root_id") if review.get("root_id") != id_ else None,
                 review.get("why"), row["changeset_id"] if row else None, now,
                 who.handle, who.agent))
        self.commit()

    def reviews(self, target_id: str) -> list[Row]:
        """Every decision about one row, oldest first (D44)."""
        return self.query("SELECT * FROM reviews WHERE target_id=? ORDER BY created_at",
                          (target_id,))

    def staged(self, cs_id: str | list[str] | None = None) -> dict[str, list[Row]]:
        """Staged rows by table, from one changeset, several, or all of them."""
        out: dict[str, list[Row]] = {}
        ids = [cs_id] if isinstance(cs_id, str) else cs_id
        for table in STAGED_TABLES:
            sql = f"SELECT * FROM {table} WHERE status='staged'"
            params: list[Any] = []
            if ids is not None:
                sql += f" AND changeset_id IN ({','.join('?' for _ in ids) or 'NULL'})"
                params.extend(ids)
            sql += " ORDER BY created_at"
            rows = self.query(sql, params)
            if rows:
                out[table] = rows
        return out

    def find_staged(self, id_: str) -> tuple[str, Row] | None:
        for table in STAGED_TABLES:
            row = self.get(table, id_)
            if row is not None:
                return table, row
        return None

    def close(self) -> None:
        self.db.close()


def read_meta(path: Path, key: str) -> str | None:
    """One of a graph's own settings, read before its schema is loaded (D68): the
    packs it records decide which schema that is. None for a graph not yet made,
    or one that never recorded the key."""
    if not Path(path).is_file():
        return None
    try:
        # as_uri escapes # and ? in the path, which SQLite would read as URI syntax
        con = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
        try:
            row = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:                      # not a graph yet, or no meta table
        return None
    return row[0] if row else None


def open_store(path: Path, *, wal: bool = False) -> Store:
    path.parent.mkdir(parents=True, exist_ok=True)
    return Store(path, wal=wal)
