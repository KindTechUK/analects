"""The log: a changeset written out as plain files, and a graph rebuilt from them.

A **dataset** is a directory: `dataset.yaml` (the packs it is written in and every
setting that changes a computed value, D47e), `bundles/` and `captures/`. A
**bundle** is one changeset — its rows exactly as stored, the reviews about them
so far, and a manifest saying whose it is (D47c). Later merges and rejections of
rows already exported travel as a **decisions** bundle. `analects rebuild` turns a
dataset back into a SQLite graph that reads the same as the one it came from:
every column is restored verbatim, each table is inserted in `(created_at, id)`
order, and a row's status is replayed from its reviews, which carry the same
timestamp `set_status` stamped on it.

Export is stateless: the dataset itself says what it already holds, and only the
difference is written. Exporting a changeset **seals** it — it takes no more
writes — because a bundle, once written, is what other people review.

Page texts travel only where the dataset's capture rule allows: official records
and openly licensed sources. The rest go as the quote and the sha of the reading
it was checked against, and read as "not held here" rather than as missing (D47d).
"""

from __future__ import annotations

import fnmatch
import gzip
import hashlib
import json
import shutil
import zlib
from pathlib import Path
from typing import Any

import yaml

from ..packs.loader import Schema
from .config import DATASET_KEYS, Config, load_config
from .sources import normalise_url
from .store import LOG_TABLES, STAGED_TABLES, Store, open_store, utcnow

FORMAT = "kg-bundle/1"
DATASET_FORMAT = "kg-dataset/1"
#: The order rows are written and restored in: whatever a row refers to comes first.
ROW_ORDER = ("changesets", "sources", "captures", *STAGED_TABLES, *LOG_TABLES, "reviews")


class BundleError(Exception):
    """A dataset or bundle that cannot be read or written; the message says why."""


# ------------------------------------------------------------------- dataset


def _pinned(schema: Schema) -> list[str]:
    return sorted(schema.packs)


def dataset_init(path: Path, schema: Schema, cfg: Config | None = None,
                 topic: dict | None = None) -> dict:
    """Create a dataset carrying the settings in force now, so nothing changes value.
    `topic` is the title and about the graph recorded (D68): they win over analects.yaml's,
    and give way to those of a dataset the graph already belongs to."""
    cfg = cfg or load_config()
    path = Path(path)
    if (path / "dataset.yaml").exists():
        raise BundleError(f"{path} is already a dataset")
    (path / "bundles").mkdir(parents=True, exist_ok=True)
    (path / "captures").mkdir(exist_ok=True)
    doc = {"format": DATASET_FORMAT, "packs": _pinned(schema)}
    doc.update({k: cfg.get(k) for k in DATASET_KEYS})
    for k, v in (topic or {}).items():
        # the order the pages use (views.topic): a dataset this graph belongs to
        # first, then what the graph recorded, then analects.yaml
        if v and (cfg.dataset is None or not doc.get(k)):
            doc[k] = v
    (path / "dataset.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))
    return dataset_info(path, schema, cfg)


#: Where a dataset's CI installs analects from. A dataset pins a version by setting the
#: repository variable `ANALECTS_SOURCE` (`git+https://…@v0.2.0`, or a package name).
CODE_SOURCE = "git+https://github.com/KindTechUK/analects"

CI_WORKFLOW = """\
# Every pull request to this dataset is checked before a person looks at it
# (analects, D47i): each bundle it adds must be intact, signed by a listed contributor,
# keep the evidence rules, and leave the dataset rebuildable.
name: verify bundles
on:
  pull_request:
  push:
    branches: [main]
jobs:
  verify:
    runs-on: ubuntu-latest
    env:
      ANALECTS_SOURCE: ${{ vars.ANALECTS_SOURCE || '__CODE_SOURCE__' }}
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
      - uses: astral-sh/setup-uv@v10.2.0
      - name: analects bundle verify
        run: |
          if [ "${{ github.event_name }}" = "pull_request" ]; then
            uvx --from "$ANALECTS_SOURCE" analects bundle verify --dataset . --since origin/${{ github.base_ref }}
          else
            uvx --from "$ANALECTS_SOURCE" analects bundle verify --dataset .
          fi
""".replace("__CODE_SOURCE__", CODE_SOURCE)


def write_ci(path: Path) -> list[str]:
    """The CI check for a dataset repository, and what it must never hold."""
    wf = path / ".github" / "workflows" / "verify.yml"
    wf.parent.mkdir(parents=True, exist_ok=True)
    wf.write_text(CI_WORKFLOW)
    ignore = path / ".gitignore"
    if not ignore.exists():
        ignore.write_text("# a graph is built from this log, never stored in it\n*.db\n*.db.bak\n")
    return [str(wf.relative_to(path)), str(ignore.relative_to(path))]


def _dataset(path: Path | str | None) -> Path:
    if path is None:
        raise BundleError("no dataset: pass --dataset, set $ANALECTS_DATASET, or put "
                          "`dataset: <dir>` in analects.yaml (`analects dataset init <dir>` makes one)")
    path = Path(path)
    if not (path / "dataset.yaml").exists():
        raise BundleError(f"{path} is not a dataset (no dataset.yaml). "
                          f"`analects dataset init {path}` makes one")
    return path


def _doc(path: Path) -> dict:
    return yaml.safe_load((path / "dataset.yaml").read_text()) or {}


def check_packs(path: Path, schema: Schema) -> None:
    """A dataset is written in particular pack versions; reading it under others
    would compute different things from the same rows (D24)."""
    pinned = set(_doc(path).get("packs") or [])
    missing = sorted(pinned - set(schema.packs))
    if missing:
        raise BundleError(f"the dataset is written in {', '.join(missing)}, which is "
                          f"not loaded (loaded: {', '.join(sorted(schema.packs))})")


def dataset_info(path: Path | str | None, schema: Schema,
                 cfg: Config | None = None) -> dict:
    path = _dataset(path)
    cfg = cfg or load_config(path)
    doc = _doc(path)
    manifests = [m for _, m in _manifests(path)]
    shared = list((path / "captures").glob("*.txt.gz"))
    return {"dataset": str(path), "packs": doc.get("packs") or [],
            "packs_loaded": sorted(schema.packs),
            "settings": {k: doc.get(k) for k in DATASET_KEYS},
            "bundles": {"changeset": sum(m["kind"] == "changeset" for m in manifests),
                        "decisions": sum(m["kind"] == "decisions" for m in manifests)},
            "captures": {"shared": len(shared),
                         "withheld": len({(c["source_url"], c["sha"]) for m in manifests
                                          for c in m["captures"] if not c["shared"]})},
            "ignored_personal_keys": list(cfg.ignored)}


def render_dataset(info: dict) -> str:
    b, c = info["bundles"], info["captures"]
    lines = [f"dataset:   {info['dataset']}",
             f"packs:     {', '.join(info['packs'])}",
             f"bundles:   {b['changeset']} changeset, {b['decisions']} decisions",
             f"captures:  {c['shared']} shared; {c['withheld']} reading(s) not shared "
             f"(quote and sha only)"]
    rule = info["settings"].get("captures") or {}
    lines.append("shares:    source types " + ", ".join(rule.get("share_source_types") or [])
                 + "; domains " + ", ".join(rule.get("share_domains") or []))
    if info["ignored_personal_keys"]:
        lines.append("ignored:   your analects.yaml sets " + ", ".join(info["ignored_personal_keys"])
                     + " — the dataset decides these, so everyone computes the same "
                       "values (D47e)")
    return "\n".join(lines)


# -------------------------------------------------------------- the capture rule


def shareable(source: dict, rule: dict) -> bool:
    """May this source's text travel? By source type, or by an open domain (D47d)."""
    if source.get("source_type") in (rule.get("share_source_types") or []):
        return True
    domain = source.get("domain") or ""
    for pattern in rule.get("share_domains") or []:
        bare = pattern[2:] if pattern.startswith("*.") else pattern
        if domain == bare or domain.endswith("." + bare) or fnmatch.fnmatch(domain, pattern):
            return True
    return False


# ------------------------------------------------------------ reading a dataset


def _manifests(path: Path) -> list[tuple[Path, dict]]:
    out = []
    for f in (path / "bundles").glob("**/manifest.json"):
        out.append((f.parent, json.loads(f.read_text())))
    out.sort(key=lambda pm: (pm[1].get("exported_at") or "", pm[1]["id"]))
    return out


def _read_rows(bundle_dir: Path, manifest: dict) -> list[dict]:
    raw = (bundle_dir / "rows.jsonl").read_bytes()
    if hashlib.sha256(raw).hexdigest() != manifest["rows_sha256"]:
        raise BundleError(f"bundle {manifest['id']} ({bundle_dir}) has been altered: "
                          f"its rows no longer match the manifest")
    return [json.loads(line) for line in raw.decode().splitlines() if line.strip()]


def _held(path: Path) -> tuple[set[str], set[str]]:
    """The changesets and reviews a dataset already carries."""
    changesets, reviews = set(), set()
    for bundle_dir, m in _manifests(path):
        if m["kind"] == "changeset":
            changesets.add(m["changeset"]["id"])
        for item in _read_rows(bundle_dir, m):
            if item["table"] == "reviews":
                reviews.add(item["row"]["id"])
    return changesets, reviews


# ----------------------------------------------------------------- export


def _plain(row: dict) -> dict:
    return {k: v for k, v in row.items() if not isinstance(v, (bytes, memoryview))}


def _line(table: str, row: dict) -> str:
    return json.dumps({"table": table, "row": _plain(row)}, sort_keys=True,
                      ensure_ascii=False)


def _rows_of(store: Store, cs_id: str) -> list[tuple[str, dict]]:
    out = []
    for table in (*STAGED_TABLES, *LOG_TABLES):
        for r in store.db.execute(f"SELECT * FROM {table} WHERE changeset_id=? "
                                  "ORDER BY created_at, id", (cs_id,)):
            out.append((table, dict(r)))
    return out


def _captures_for(store: Store, source_ids: list[str], rule: dict,
                  path: Path | None) -> tuple[list[tuple[str, dict]], list[dict]]:
    """The capture rows of these sources, and what each one ships: its text if
    the rule allows, otherwise only its sha."""
    rows, listing = [], []
    for src_id in source_ids:
        src = dict(store.db.execute("SELECT * FROM sources WHERE id=?", (src_id,)).fetchone())
        share = shareable(src, rule)
        snap = src.get("snapshot_sha")
        caps = [dict(c) for c in store.db.execute(
            "SELECT * FROM captures WHERE source_id=? ORDER BY captured_at, sha", (src_id,))]
        for c in caps:
            text = None if c.get("withheld") else zlib.decompress(c["body"]).decode()
            shared = bool(share and text is not None)
            if shared and path is not None:
                _write_capture(path, c["sha"], text)
            rows.append(("captures", {**_plain(c), "withheld": 0 if shared else 1}))
            listing.append({"source_url": src["url"], "sha": c["sha"], "chars": c["chars"],
                            "captured_at": c["captured_at"], "shared": shared,
                            "snapshot": c["sha"] == snap})
        # The source's first reading is usually also its first capture; only a
        # snapshot from before captures existed (D41) is a reading of its own.
        if snap and snap not in {c["sha"] for c in caps}:
            text = zlib.decompress(src["snapshot"]).decode() if src.get("snapshot") else None
            listing.append({"source_url": src["url"], "sha": snap, "snapshot": True,
                            "chars": len(text) if text else None,
                            "shared": bool(share and text)})
            if share and text and path is not None:
                _write_capture(path, snap, text)
    return rows, listing


def _write_capture(path: Path, sha: str, text: str) -> None:
    target = path / "captures" / f"{sha}.txt.gz"
    if not target.exists():
        target.write_bytes(gzip.compress(text.encode(), mtime=0))


def _write_bundle(path: Path, kind: str, lines: list[str], listing: list[dict],
                  manifest: dict, when: str) -> tuple[str, bool]:
    raw = ("\n".join(lines) + "\n").encode()
    digest = hashlib.sha256(raw + json.dumps(listing, sort_keys=True).encode()).hexdigest()
    bundle_id = "bd_" + digest[:24]
    folder = path / "bundles" / when[:4] / when[5:7] / f"{when[:10]}-{bundle_id}"
    if folder.exists():
        return bundle_id, None
    folder.mkdir(parents=True)
    (folder / "rows.jsonl").write_bytes(raw)
    counts: dict[str, int] = {}
    for line in lines:
        t = json.loads(line)["table"]
        counts[t] = counts.get(t, 0) + 1
    manifest = {"format": FORMAT, "id": bundle_id, "kind": kind, **manifest,
                "counts": counts, "captures": listing,
                "rows_sha256": hashlib.sha256(raw).hexdigest()}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True,
                                                     ensure_ascii=False) + "\n")
    return bundle_id, folder


def keep_local(store: Store, ids: list[str], why: str) -> dict:
    """Keep rows — and whatever depends on them — out of every dataset (D47f)."""
    if not why or not why.strip():
        raise BundleError("say why these rows stay local (--why)")
    kept = []
    for id_ in ids:
        found = store.find_staged(id_)
        if found is None:
            raise BundleError(f"{id_} is not a row of this graph")
        table, _ = found
        if not store.db.execute("SELECT 1 FROM kept_local WHERE id=?", (id_,)).fetchone():
            store.db.execute("INSERT INTO kept_local(id, target_table, why, created_at) "
                             "VALUES (?,?,?,?)", (id_, table, why.strip(), utcnow()))
        kept.append({"id": id_, "table": table})
    store.commit()
    return {"kept": kept, "with_dependents": sorted(_local_ids(store) - set(ids))}


def _local_ids(store: Store) -> set[str]:
    """Rows kept local, and everything that cannot stand without them."""
    todo = [(r["target_table"], r["id"]) for r in
            store.db.execute("SELECT id, target_table FROM kept_local")]
    out: set[str] = set()
    while todo:
        table, id_ = todo.pop()
        if id_ in out:
            continue
        out.add(id_)
        q = store.db.execute
        if table == "events":
            todo += [("claims", r[0]) for r in q("SELECT id FROM claims WHERE event_id=?", (id_,))]
            todo += [("coverage", r[0]) for r in q("SELECT id FROM coverage WHERE event_id=?", (id_,))]
            todo += [("closures", r[0]) for r in q("SELECT id FROM closures WHERE event_id=?", (id_,))]
            todo += [("entities", r[0]) for r in q("SELECT id FROM entities WHERE created_from=?", (id_,))]
        elif table == "entities":
            for t in ("claims", "truths", "questions", "deferred"):
                todo += [(t, r[0]) for r in q(f"SELECT id FROM {t} WHERE entity_id=?", (id_,))]
            todo += [("claims", r[0]) for r in q(
                "SELECT id FROM claims WHERE json_extract(value, '$.ref') = 1 "
                "AND json_extract(value, '$.value') = ?", (id_,))]
            todo += [("decisions", r[0]) for r in q(
                "SELECT id FROM decisions WHERE a_id=? OR b_id=?", (id_, id_))]
        elif table in ("deferred", "questions"):
            todo += [("closures", r[0]) for r in q("SELECT id FROM closures WHERE target_id=?", (id_,))]
    return out


def _local_log(store: Store, kept: set[str] = frozenset()) -> set[str]:
    """Sweep-log rows that stay here: local-only sweeps and candidates, what was
    decided about those candidates, and everything about a scope not shared —
    its name alone may say what it is for (D47l, D47m)."""
    q = store.db.execute
    shared = {r[0] for r in q("SELECT name FROM watchlists WHERE shared=1")}
    out = {r[0] for r in q("SELECT id, scope, local_only FROM sweeps")
           if r[2] or r[1] not in shared}
    out |= {r[0] for r in q("SELECT id, scope, local_only FROM candidates")
            if r[2] or r[1] not in shared}
    out |= {r[0] for r in q("SELECT id, candidate_id, entity_id FROM dispositions")
            if r[1] in out or r[2] in kept}
    # a dismissal says something about its entity: it stays wherever that does
    out |= {r[0] for r in q("SELECT id, entity_id FROM dismissals") if r[1] in kept}
    # a refresh of a scope not shared stays, and with it what its tasks found;
    # an attempt or a judgement also stays wherever its entity or claim does (D49)
    out |= {r[0] for r in q("SELECT id, target FROM refreshes")
            if (json.loads(r[1] or "{}").get("scope") or None) not in (None, *shared)}
    # a search made in a sweep stays with that sweep (D55)
    out |= {r[0] for r in q("SELECT id, refresh_id, entity_id, sweep_id FROM attempts")
            if r[1] in out or r[2] in kept or r[3] in out}
    out |= {r[0] for r in q("SELECT id, target_id FROM judgements") if r[1] in kept}
    # what a run used stays with the run, and with a scope not shared (D60)
    out |= {r[0] for r in q("SELECT id, scope, local_only, sweep_id FROM usage")
            if r[2] or r[1] not in shared or r[3] in out}
    return out


def _private_hits(lines: list[str], terms: list[str]) -> list[str]:
    """Rows about to leave that mention something the person marked private."""
    hits = []
    for line in lines:
        low = line.lower()
        for term in terms:
            if term.lower() in low:
                item = json.loads(line)
                hits.append(f"{item['table']} {item['row'].get('id')} mentions {term!r}")
                break
    return hits


def export(store: Store, schema: Schema, dataset: Path | str | None, *,
           changeset: str | None = None, cfg: Config | None = None,
           owner: str | None = None, peer: dict | None = None,
           terms: list[str] | None = None, already: set[str] | None = None) -> dict:
    """Write what the dataset does not yet hold: a bundle per changeset, and the
    decisions made since on rows it already carries (D47c).

    Everything is assembled first and checked against the person's
    `private_terms`; one hit refuses the whole export before a byte is written
    or a changeset sealed (D47f).

    A hosted peer exports one `owner` at a time — their changesets and the
    decisions they made — and signs with its own key, naming itself in the
    manifest: `peer = {"name", "key", "via"}` (D51d).
    """
    path = _dataset(dataset)
    check_packs(path, schema)
    only = owner                    # `owner` below is each changeset's, in the manifest
    cfg = cfg or load_config(path)
    personal = load_config()
    rule = cfg.get("captures") or {}
    from .privacy import private_terms
    terms = private_terms(personal) if terms is None else [
        str(t) for t in terms if str(t).strip()]
    kept = _local_ids(store)
    local = kept | _local_log(store, kept)
    held_cs, held_reviews = _held(path)
    # work a peer already sent in a pull request not yet merged: not again (D51d)
    held_cs |= set(already or ())
    held_reviews |= set(already or ())
    who = only or str(store.current_who())
    # `base`: the newest bundle this graph had taken in — what the contributor
    # was looking at — so a reviewer can see what landed since (D47i). A
    # changeset's is set below from when its work was done (D47o); this one is a
    # decisions bundle's. A graph that never pulled wrote the dataset itself.
    seen = store.db.execute("SELECT id FROM bundles ORDER BY exported_at DESC, id DESC "
                            "LIMIT 1").fetchone()
    known = _manifests(path)
    base = {"instance_id": store.instance_id(), "exported_by": who,
            "exported_at": utcnow(), "packs": _pinned(schema),
            "base": seen[0] if seen else (known[-1][1]["id"] if known else None)}
    key = personal.get("signing_key")
    if peer:
        key = peer["key"]
        base["peer"] = peer["name"]
        base["authenticated"] = {"handle": only, "via": peer.get("via", "github")}

    if changeset:
        if store.get("changesets", changeset) is None:
            raise BundleError(f"no changeset {changeset}")
        todo = [changeset] if changeset not in held_cs else []
    else:
        todo = [r["id"] for r in store.db.execute(
                    "SELECT id, contributor FROM changesets ORDER BY opened_at, id")
                if r["id"] not in held_cs and (only is None or r["contributor"] == only)]

    plans, skipped, carried_now, planned_reviews = [], [], set(), set()
    for cs_id in todo:
        everything = _rows_of(store, cs_id)
        rows = [(t, r) for t, r in everything if r["id"] not in local]
        if not everything:
            skipped.append({"changeset": cs_id, "why": "nothing was written to it"})
            continue
        if not rows:
            scope = store.db.execute("SELECT scope FROM changesets WHERE id=?",
                                     (cs_id,)).fetchone()[0]
            logs_only = all(t in LOG_TABLES for t, _ in everything)
            why = (f"it records a sweep of {scope}, which is not shared (`analects scope share`)"
                   if logs_only and scope and not store.db.execute(
                       "SELECT 1 FROM watchlists WHERE name=? AND shared=1", (scope,)
                   ).fetchone() else "every row in it is kept local")
            skipped.append({"changeset": cs_id, "why": why})
            continue
        cs = dict(store.db.execute("SELECT * FROM changesets WHERE id=?", (cs_id,)).fetchone())
        action = None
        if cs["status"] == "open":
            # Exported work takes no more writes: with nothing left staged it is
            # finished; otherwise it is sealed, its rows awaiting decisions.
            action = "close" if store.changeset_empty(cs_id) else "seal"
            cs["status"] = "closed" if action == "close" else "sealed"
            if action == "close":
                cs["closed_at"] = base["exported_at"]
        source_ids = sorted({r["source_id"] for t, r in rows if t == "events"})
        sources = [("sources", dict(store.db.execute("SELECT * FROM sources WHERE id=?",
                                                       (s,)).fetchone()))
                   for s in source_ids]
        capture_rows, listing = _captures_for(store, source_ids, rule, None)
        # a peer signs each person's decisions for them alone: a decision someone
        # else made on this work goes in that person's decisions bundle (D51d)
        reviews = [("reviews", dict(r)) for r in store.db.execute(
            "SELECT * FROM reviews WHERE changeset_id=? ORDER BY created_at, id", (cs_id,))
            if r["target_id"] not in local and (only is None or r["contributor"] == only)]
        lines = ([_line("changesets", cs)] + [_line(t, r) for t, r in sources]
                 + [_line(t, r) for t, r in capture_rows]
                 + [_line(t, r) for t, r in rows] + [_line(t, r) for t, r in reviews])
        owner = {k: cs.get(k) for k in ("id", "label", "status", "opened_at", "contributor",
                                        "agent", "mode", "scope", "instance_id")}
        # what this work was built on: the newest bundle the graph had taken in
        # when its last row was written — not when it happened to be exported,
        # which may be after a pull its writer never read (D47o)
        last = max(r["created_at"] for _, r in rows)
        built_on = store.db.execute(
            "SELECT id FROM bundles WHERE rebuilt_at <= ? ORDER BY exported_at DESC, id DESC "
            "LIMIT 1", (last,)).fetchone()
        plans.append({"kind": "changeset", "cs": cs, "action": action, "lines": lines,
                      "listing": listing, "sources": source_ids,
                      "manifest": {**base, "base": built_on[0] if built_on else None,
                                   "changeset": owner}, "when": cs["opened_at"],
                      "rows": len(rows), "reviews": len(reviews),
                      "kept_local": len(everything) - len(rows)})
        carried_now.add(cs_id)
        planned_reviews |= {r["id"] for _, r in reviews}

    # Decisions on rows the dataset already carried: a merge or a rejection made
    # after their bundle was written.
    carried = held_cs | carried_now
    late = [dict(r) for r in store.db.execute("SELECT * FROM reviews ORDER BY created_at, id")
            if r["id"] not in held_reviews and r["id"] not in planned_reviews
            and r["changeset_id"] in carried and r["target_id"] not in local
            and (changeset is None or r["changeset_id"] == changeset)
            and (only is None or r["contributor"] == only)]
    if late:
        touched = sorted({r["changeset_id"] for r in late})
        states = [dict(store.db.execute("SELECT * FROM changesets WHERE id=?",
                                         (c,)).fetchone()) for c in touched]
        plans.append({"kind": "decisions", "cs": None, "action": None,
                      "lines": [_line("changesets", c) for c in states]
                               + [_line("reviews", r) for r in late],
                      "listing": [], "sources": [],
                      "manifest": {**base, "changeset": None, "changesets": touched},
                      "when": base["exported_at"], "rows": 0, "reviews": len(late),
                      "kept_local": 0})

    # an entity of a pack the dataset does not pin is one its collaborators may
    # not load: refuse it, and say to pin the pack, so they are told to load it (D68)
    pinned = set(_doc(path).get("packs") or [])
    todo = list(pinned)                 # and what they import, which loads with them
    while todo:
        ref = todo.pop()
        new = [r for r in (schema.packs[ref].imports if ref in schema.packs else [])
               if r not in pinned]
        pinned |= set(new)
        todo += new
    leaving = [json.loads(line) for plan in plans for line in plan["lines"]]
    outside = sorted({(x["row"]["type"], f"{x['row']['pack']}@{x['row']['pack_version']}")
                      for x in leaving if x["table"] == "entities"})
    outside = [(t, ref) for t, ref in outside if pinned and ref not in pinned]
    if outside:
        raise BundleError(
            "nothing exported: the dataset is written in "
            + ", ".join(sorted(_doc(path).get("packs") or []))
            + ", and these are not: " + ", ".join(f"{t} ({ref})" for t, ref in outside)
            + f"\nAdd their packs to `packs:` in {path / 'dataset.yaml'} and commit it, so "
              "everyone who pulls is told to load them; then export again")

    hits = [h for plan in plans for h in _private_hits(plan["lines"], terms)]
    if hits:
        raise BundleError(
            "nothing exported: rows about to leave mention terms your analects.yaml marks "
            "private (private_terms):\n  " + "\n  ".join(hits)
            + "\nKeep them in this graph with `analects keep-local <id> ... --why \"...\"`, "
              "then export again (D47f)")

    written, sealed = [], []
    for plan in plans:
        if plan["sources"]:
            _captures_for(store, plan["sources"], rule, path)      # write shared texts
        bundle_id, folder = _write_bundle(path, plan["kind"], plan["lines"], plan["listing"],
                                          plan["manifest"], plan["when"])
        new = folder is not None
        if new and key:
            from .contributors import sign
            sign(key, folder / "manifest.json")
        cs = plan["cs"]
        if plan["action"] == "seal":
            store.seal_changeset(cs["id"])
            sealed.append(cs["id"])
        elif plan["action"] == "close":
            store.close_changeset(cs["id"])
        if new:
            written.append({"id": bundle_id, "kind": plan["kind"],
                            "review_ids": [json.loads(l)["row"]["id"] for l in plan["lines"]
                                           if json.loads(l)["table"] == "reviews"],
                            "changeset": cs["id"] if cs else None,
                            "by": _by(cs) if cs else who,
                            "intent": cs.get("label") if cs else None,
                            "rows": plan["rows"], "reviews": plan["reviews"],
                            "kept_local": plan["kept_local"], "signed": bool(key),
                            "withheld": sum(not c["shared"] for c in plan["listing"])})
    return {"dataset": str(path), "written": written, "skipped": skipped, "sealed": sealed}


def _by(cs: dict) -> str | None:
    if not cs.get("contributor"):
        return None
    return cs["contributor"] + (f"/{cs['agent']}" if cs.get("agent") else "")


def render_export(result: dict) -> str:
    if not result["written"]:
        lines = ["nothing new: the dataset already holds every changeset and decision."]
    else:
        lines = []
        for b in result["written"]:
            if b["kind"] == "decisions":
                lines.append(f"{b['id']}  decisions  {b['reviews']} review(s) made since "
                             f"their rows were exported")
                continue
            intent = f"  “{b['intent']}”" if b.get("intent") else ""
            withheld = f", {b['withheld']} reading(s) not shared" if b["withheld"] else ""
            if b.get("kept_local"):
                withheld += f", {b['kept_local']} kept local"
            lines.append(f"{b['id']}  {b['changeset']}  {b['by'] or 'before slice 21'}"
                         f"{intent}  ({b['rows']} rows, {b['reviews']} reviews{withheld})")
    for s in result["skipped"]:
        lines.append(f"skipped {s['changeset']}: {s['why']}")
    if result["sealed"]:
        lines.append(f"sealed {len(result['sealed'])} changeset(s): exported work takes no "
                     f"more writes; your next write opens a new one (D47c)")
    return "\n".join(lines)


# ---------------------------------------------------------------- rebuild


def _signer(manifest: dict) -> str | None:
    """The handle whose key signed the bundle: the exporter, without an agent."""
    by = manifest.get("exported_by") or ""
    return by.split("/", 1)[0] or None


def decides(registry, manifest: dict) -> bool:
    """Do this bundle's decisions count? Only a maintainer's do (D47h). With no
    contributors listed, the dataset is one person's and everyone decides."""
    return registry is None or registry.is_maintainer(_signer(manifest))


def load_bundles(store: Store, path: Path, bundles: list[tuple[Path, dict]],
                 registry=None) -> dict:
    """Put what these bundles carry into a graph — an empty one (rebuild) or a
    working one (pull). A row already present is left alone; sources are matched
    by URL; a non-maintainer's rows arrive staged, and their own decisions are
    not applied (D47c, D47h, D47j)."""
    db = store.db
    have = lambda table, id_: db.execute(                               # noqa: E731
        f"SELECT 1 FROM {table} WHERE id=?", (id_,)).fetchone() is not None
    by_url = {r["url"]: r["id"] for r in db.execute("SELECT id, url FROM sources")}
    changesets: dict[str, dict] = {}
    sources: dict[str, dict] = {}
    remap: dict[str, str] = {}
    captures: dict[tuple[str, str], dict] = {}
    staged: dict[str, dict[str, dict]] = {t: {} for t in STAGED_TABLES}
    logs: dict[str, dict[str, dict]] = {t: {} for t in LOG_TABLES}
    reviews: dict[str, dict] = {}
    shared_snapshots: set[str] = set()
    proposals: set[str] = set()             # changesets whose decisions do not count

    for bundle_dir, m in bundles:
        counts = decides(registry, m)
        if m["kind"] == "decisions" and not counts:
            continue                        # only a maintainer's decisions travel
        for c in m.get("captures") or []:
            if c.get("snapshot") and c["shared"]:
                shared_snapshots.add(c["sha"])
        for item in _read_rows(bundle_dir, m):
            table, row = item["table"], item["row"]
            if table == "changesets":
                if not counts:
                    proposals.add(row["id"])
                    row = {**row, "status": "sealed", "closed_at": None}
                changesets[row["id"]] = row            # the latest state wins
            elif table == "sources":
                url = normalise_url(row["url"])
                if url in by_url:
                    remap[row["id"]] = by_url[url]
                else:
                    kept = sources.setdefault(url, row)
                    remap[row["id"]] = kept["id"]
            elif table == "captures":
                kept = remap.get(row["source_id"], row["source_id"])
                captures.setdefault((kept, row["sha"]), row)
            elif table == "reviews":
                if counts:
                    reviews[row["id"]] = row
            elif table in LOG_TABLES:
                # where someone looked, whoever they are: nothing to decide (D47m)
                logs[table][row["id"]] = row
            else:
                if not counts:
                    row = {**row, "status": "staged", "merged_at": None}
                staged[table][row["id"]] = row

    db.commit()
    db.execute("PRAGMA foreign_keys = OFF")
    added: dict[str, int] = {}
    withheld = 0
    try:
        def put(table: str, row: dict) -> None:
            cols = ", ".join(row)
            db.execute(f"INSERT INTO {table}({cols}) VALUES ({', '.join('?' for _ in row)})",
                       tuple(row.values()))
            added[table] = added.get(table, 0) + 1

        for row in sorted(changesets.values(), key=lambda r: (r["opened_at"], r["id"])):
            if have("changesets", row["id"]):
                db.execute("UPDATE changesets SET status=?, closed_at=?, label=? WHERE id=?",
                           (row["status"], row.get("closed_at"), row.get("label"), row["id"]))
            else:
                put("changesets", row)
        for row in sorted(sources.values(), key=lambda r: (r["created_at"], r["id"])):
            row = dict(row)
            text = _capture_text(path, row.get("snapshot_sha")) \
                if row.get("snapshot_sha") in shared_snapshots else None
            row["snapshot"] = zlib.compress(text.encode()) if text is not None else None
            put("sources", row)
        for (src_id, sha), row in sorted(captures.items(),
                                         key=lambda kv: (kv[1]["captured_at"], kv[1]["sha"])):
            text = None if row.get("withheld") else _capture_text(path, sha)
            held = db.execute("SELECT id, withheld FROM captures WHERE source_id=? AND sha=?",
                              (src_id, sha)).fetchone()
            if held:
                if held["withheld"] and text is not None:     # a reading we can now fill
                    db.execute("UPDATE captures SET body=?, withheld=0 WHERE id=?",
                               (zlib.compress(text.encode()), held["id"]))
                continue
            if text is None:
                withheld += 1
            put("captures", {**row, "source_id": src_id, "withheld": 0 if text else 1,
                             "body": zlib.compress((text or "").encode())})
        for table in STAGED_TABLES:
            for row in sorted(staged[table].values(), key=lambda r: (r["created_at"], r["id"])):
                if have(table, row["id"]):
                    continue
                if table == "events":
                    row = {**row, "source_id": remap.get(row["source_id"], row["source_id"])}
                put(table, row)
        for table in LOG_TABLES:
            for row in sorted(logs[table].values(), key=lambda r: (r["created_at"], r["id"])):
                if not have(table, row["id"]):
                    put(table, row)
        fresh = [r for r in sorted(reviews.values(), key=lambda r: (r["created_at"], r["id"]))
                 if not have("reviews", r["id"])]
        for row in fresh:
            put("reviews", row)
        # A row's status is what its last decision made it, stamped with that
        # decision's time — exactly as set_status wrote it (D44, D47c).
        for r in fresh:
            if r["target_table"] in STAGED_TABLES:
                db.execute(f"UPDATE {r['target_table']} SET status=?, merged_at=? WHERE id=?",
                           (r["action"], r["created_at"] if r["action"] == "merged" else None,
                            r["target_id"]))
        dangling = _dangling(db)
        if dangling:
            raise BundleError("the dataset refers to rows no bundle carries:\n  "
                              + "\n  ".join(dangling[:20])
                              + (f"\n  … and {len(dangling) - 20} more" if len(dangling) > 20 else ""))
        now = utcnow()
        for bundle_dir, m in bundles:
            if have("bundles", m["id"]):
                continue
            db.execute("INSERT INTO bundles(id, kind, changeset_id, instance_id, exported_by, "
                       "exported_at, path, rebuilt_at, base) VALUES (?,?,?,?,?,?,?,?,?)",
                       (m["id"], m["kind"], (m.get("changeset") or {}).get("id"),
                        m.get("instance_id"), m.get("exported_by"), m.get("exported_at"),
                        str(bundle_dir.relative_to(path)), now, m.get("base")))
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.execute("PRAGMA foreign_keys = ON")
    return {"added": added, "withheld": withheld, "proposals": sorted(proposals)}


def rebuild(dataset: Path | str, into: Path | str, schema: Schema, *,
            force: bool = False, strict: bool = True) -> dict:
    """Build a new graph from a dataset. Never writes over a graph unless told to.

    With contributors listed, every bundle must still pass its own checks —
    signed by whoever it says (D47i). A dataset's main line only ever holds work
    that passed; one that does not is refused, not quietly loaded. `verify`
    rebuilds with `strict=False`, to judge the rules separately from identity.
    """
    from .contributors import Registry
    path = _dataset(dataset)
    into = Path(into)
    if into.exists():
        if not force:
            raise BundleError(f"{into} exists. Rebuild writes a new graph; pass --force to "
                              f"move the old one to {into.name}.bak first")
        shutil.move(str(into), str(into) + ".bak")
    check_packs(path, schema)
    bundles = _manifests(path)
    registry = Registry.load(path)
    if strict and registry is not None:
        from .verify import check_bundle
        bad = [r for r in (check_bundle(path, registry, d, m) for d, m in bundles)
               if r["errors"]]
        if bad:
            raise BundleError("bundles that fail their own checks:\n  " + "\n  ".join(
                f"{r['id']} by {r['by']}: {'; '.join(r['errors'])}" for r in bad))
    store = open_store(into)
    try:
        loaded = load_bundles(store, path, bundles, registry)
        from .scopes import load_scope_files
        scopes = load_scope_files(store, path)
    except BaseException:
        store.close()
        into.unlink(missing_ok=True)
        raise
    db = store.db
    scope_problems = _scope_dangling(db)
    counts = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ROW_ORDER}
    store.close()
    return {"into": str(into), "bundles": len(bundles), "rows": counts,
            "captures": {"held": counts["captures"] - loaded["withheld"],
                         "withheld": loaded["withheld"]},
            "proposals": loaded["proposals"], "scopes": [x["scope"] for x in scopes],
            "scope_problems": scope_problems}


def pull(store: Store, schema: Schema, dataset: Path | str | None, *,
         git: bool = True, stage_dupes: bool = False) -> dict:
    """Bring the dataset's news into this working graph (D47j).

    Unlike a rebuild, this keeps everything the graph holds that the dataset
    does not: rows kept local, scopes and sweeps, and work not yet exported.
    Each bundle not seen before is checked on its own first; one that fails is
    left out and named. A non-maintainer's work arrives staged, for a
    maintainer to decide.
    """
    import subprocess
    from .contributors import Registry
    from .verify import check_bundle
    path = _dataset(dataset)
    check_packs(path, schema)
    fetched = None
    if git and (path / ".git").exists():
        r = subprocess.run(["git", "-C", str(path), "pull", "--ff-only", "-q"],
                           capture_output=True, text=True, check=False)
        if r.returncode:
            raise BundleError(f"git pull failed in {path}: {r.stderr.strip() or r.stdout.strip()}")
        fetched = True
    registry = Registry.load(path)
    seen = {r[0] for r in store.db.execute("SELECT id FROM bundles")}
    new = [(d, m) for d, m in _manifests(path) if m["id"] not in seen]
    good, refused = [], []
    for d, m in new:
        rep = check_bundle(path, registry, d, m)
        if rep["errors"] and registry is not None:
            refused.append(rep)
        else:
            good.append((d, m))
    before = {r[0] for r in store.db.execute("SELECT id FROM entities")}
    started = utcnow()
    loaded = load_bundles(store, path, good, registry)
    from .scopes import load_scope_files
    scopes = [x for x in load_scope_files(store, path) if x["changed"]]
    arrived = [r[0] for r in store.db.execute("SELECT id FROM entities") if r[0] not in before]
    from .resolve import dupes
    pairs = [p for p in dupes(store, schema, since=started)
             if p.a in arrived or p.b in arrived]
    if stage_dupes and pairs:
        from .identity import merge_entities
        for p in pairs:
            merge_entities(store, merged_away=p.a, kept=p.b, from_event=None,
                           why=f"pull: {p.layer}, {'; '.join(p.reasons)}")
    summary = []
    for d, m in good:
        cs = m.get("changeset") or {}
        waiting = sum(store.db.execute(f"SELECT COUNT(*) FROM {t} WHERE changeset_id=? "
                                       "AND status='staged'", (cs.get("id"),)).fetchone()[0]
                      for t in STAGED_TABLES) if cs.get("id") else 0
        summary.append({"id": m["id"], "kind": m["kind"], "by": m.get("exported_by"),
                        "changeset": cs.get("id"), "intent": cs.get("label"),
                        "decides": decides(registry, m), "staged": waiting,
                        "rows": sum(v for k, v in m["counts"].items() if k in STAGED_TABLES),
                        "log": {k: v for k, v in m["counts"].items() if k in LOG_TABLES and v},
                        "yours": m.get("instance_id") == store.instance_id()})
    return {"dataset": str(path), "fetched": fetched, "pulled": summary,
            "refused": refused, "added": loaded["added"], "arrived": arrived,
            "dupes": [{"a": p.a, "a_name": p.a_name, "b": p.b, "b_name": p.b_name,
                       "layer": p.layer, "reasons": p.reasons} for p in pairs],
            "staged_dupes": bool(stage_dupes and pairs), "scopes": scopes}


def render_pull(r: dict) -> str:
    lines = []
    for x in r.get("scopes") or []:
        how = {"new": "new here", "shared": "changed in the dataset",
               "replaced": "the dataset's definition replaces yours"}[x["was"]]
        lines.append(f"scope {x['scope']}: {how} ({x['channels']} shared channel(s)"
                     + (f", {x['dropped_channels']} dropped" if x["dropped_channels"] else "")
                     + ")")
    if not r["pulled"] and not r["refused"]:
        return "\n".join(lines + ["up to date: nothing in the dataset this graph has "
                                   "not seen."])
    for b in r["pulled"]:
        if b["yours"]:
            lines.append(f"{b['id']}  yours — recorded")
            continue
        if b["kind"] == "decisions":
            lines.append(f"{b['id']}  decisions by {b['by']}")
            continue
        log = b.get("log") or {}
        looked = ", ".join(f"{n} {t}" for t, n in sorted(log.items()))
        if not b["rows"] and log:
            how = "where they looked, taken as it is (D47m)"
        elif not b["decides"]:
            how = "arrives staged: a maintainer decides"
        elif b["staged"]:
            how = f"{b['staged']} staged, waiting for review"
        else:
            how = "already decided"
        intent = f"  “{b['intent']}”" if b.get("intent") else ""
        size = "; ".join(x for x in (f"{b['rows']} rows" if b["rows"] or not log else "",
                                     looked) if x)
        lines.append(f"{b['id']}  {b['by']}{intent}  ({size}) — {how}")
    for rep in r["refused"]:
        lines.append(f"REFUSED {rep['id']} by {rep['by']}:")
        lines += [f"    ✗ {e}" for e in rep["errors"]]
    added = r["added"]
    if added:
        lines.append("added: " + ", ".join(f"{n} {t}" for t, n in sorted(added.items())
                                           if t != "bundles"))
    for p in r["dupes"]:
        lines.append(f"  ⚠ possible duplicate: {p['a_name']!r} ({p['a']}) ~ {p['b_name']!r} "
                     f"({p['b']}) — {p['layer']}"
                     + ("  (staged for a person to confirm)" if r["staged_dupes"] else ""))
    if any((not b["decides"] or b["staged"]) and b["rows"] and not b["yours"]
           for b in r["pulled"]):
        lines.append("`analects review` shows what waits; `analects merge --from <who>` decides a "
                     "contributor's work under the policy.")
    return "\n".join(lines)


def _capture_text(path: Path, sha: str | None) -> str | None:
    f = path / "captures" / f"{sha}.txt.gz"
    return gzip.decompress(f.read_bytes()).decode() if sha and f.exists() else None


def _dangling(db) -> list[str]:
    out = [f"{r[0]} row {r[1]} → {r[2]} (missing)"
           for r in db.execute("PRAGMA foreign_key_check")]
    for (cid, value) in db.execute("SELECT id, value FROM claims "
                                   "WHERE json_extract(value, '$.ref') = 1"):
        target = json.loads(value)["value"]
        if not db.execute("SELECT 1 FROM entities WHERE id=?", (target,)).fetchone():
            out.append(f"claims {cid} → entity {target} (missing)")
    for (cid, inputs) in db.execute("SELECT id, inputs FROM claims WHERE inputs IS NOT NULL"):
        for i in json.loads(inputs) or []:
            if not db.execute("SELECT 1 FROM claims WHERE id=?", (i,)).fetchone():
                out.append(f"claims {cid} → input claim {i} (missing)")
    for (did, eid) in db.execute("SELECT id, entity_id FROM dismissals"):
        if not db.execute("SELECT 1 FROM entities WHERE id=?", (eid,)).fetchone():
            out.append(f"dismissals {did} → entity {eid} (missing)")
    for (aid, eid) in db.execute("SELECT id, entity_id FROM attempts"):
        if not db.execute("SELECT 1 FROM entities WHERE id=?", (eid,)).fetchone():
            out.append(f"attempts {aid} → entity {eid} (missing)")
    for (jid, table, tid) in db.execute("SELECT id, target_table, target_id FROM judgements"):
        if table in STAGED_TABLES and not db.execute(
                f"SELECT 1 FROM {table} WHERE id=?", (tid,)).fetchone():
            out.append(f"judgements {jid} → {table} {tid} (missing)")
    for (did, eid) in db.execute("SELECT id, entity_id FROM dispositions "
                                 "WHERE entity_id IS NOT NULL"):
        if not db.execute("SELECT 1 FROM entities WHERE id=?", (eid,)).fetchone():
            out.append(f"dispositions {did} → entity {eid} (missing)")
    return out


def _scope_dangling(db) -> list[str]:
    """A shared scope that names an entity no bundle carries."""
    out = []
    for w in db.execute("SELECT name, anchor, ids FROM watchlists WHERE shared=1"):
        for eid in [w["anchor"], *json.loads(w["ids"] or "[]")]:
            if eid and not db.execute("SELECT 1 FROM entities WHERE id=?", (eid,)).fetchone():
                out.append(f"scope {w['name']} → entity {eid} (missing)")
    return out


def render_rebuild(r: dict) -> str:
    rows = r["rows"]
    graph = sum(rows[t] for t in STAGED_TABLES)
    return (f"rebuilt {r['into']} from {r['bundles']} bundle(s): {graph} rows "
            f"({rows['claims']} claims, {rows['entities']} entities, {rows['events']} events), "
            f"{rows['reviews']} reviews, {rows['sources']} sources; captures: "
            f"{r['captures']['held']} held, {r['captures']['withheld']} not shared"
            + (f"\nscopes: {', '.join(r['scopes'])}" if r.get("scopes") else "")
            + "".join(f"\n  ⚠ {p}" for p in r.get("scope_problems") or []))


# ------------------------------------------------------------ list and show


def bundle_list(dataset: Path | str | None) -> list[dict]:
    path = _dataset(dataset)
    out = []
    for bundle_dir, m in _manifests(path):
        cs = m.get("changeset") or {}
        out.append({"id": m["id"], "kind": m["kind"], "changeset": cs.get("id"),
                    "by": _by(cs) if cs else m.get("exported_by"),
                    "intent": cs.get("label"), "exported_by": m.get("exported_by"),
                    "exported_at": m.get("exported_at"), "counts": m["counts"],
                    "withheld": sum(not c["shared"] for c in m["captures"]),
                    "path": str(bundle_dir.relative_to(path))})
    return out


def render_list(rows: list[dict]) -> str:
    if not rows:
        return "no bundles."
    lines = []
    for b in rows:
        n = sum(v for k, v in b["counts"].items() if k in STAGED_TABLES)
        what = (f"{b['changeset']}  {b['by'] or 'before slice 21'}"
                + (f"  “{b['intent']}”" if b.get("intent") else "")
                if b["kind"] == "changeset"
                else f"decisions by {b['by']}")
        lines.append(f"{b['id']}  {what}  ({n} rows, {b['counts'].get('reviews', 0)} reviews"
                     + (f", {b['withheld']} not shared" if b["withheld"] else "") + ")")
    return "\n".join(lines)


def bundle_show(dataset: Path | str | None, ref: str) -> dict:
    path = _dataset(dataset)
    for bundle_dir, m in _manifests(path):
        if m["id"] == ref or m["id"].startswith(ref) or bundle_dir.name == ref:
            return {**m, "path": str(bundle_dir.relative_to(path))}
    raise BundleError(f"no bundle {ref!r} in {path}")


def render_show(m: dict) -> str:
    cs = m.get("changeset") or {}
    head = (f"{m['id']}  {m['kind']}  exported {m['exported_at'][:19]} by {m['exported_by']} "
            f"from {m['instance_id']}")
    lines = [head]
    if cs:
        lines.append(f"changeset {cs['id']}  {_by(cs) or 'before slice 21'}"
                     + (f" ({cs['mode']})" if cs.get("mode") else "")
                     + (f"  “{cs['label']}”" if cs.get("label") else "")
                     + (f"  [scope {cs['scope']}]" if cs.get("scope") else "")
                     + f"  {cs['status']}")
    lines.append("rows: " + ", ".join(f"{n} {t}" for t, n in sorted(m["counts"].items())))
    withheld = [c for c in m["captures"] if not c["shared"]]
    if m["captures"]:
        lines.append(f"captures: {len(m['captures']) - len(withheld)} shared, "
                     f"{len(withheld)} not shared")
        for c in withheld:
            lines.append(f"  not shared  {c['source_url']}  sha {c['sha'][:10]}")
    lines.append(f"packs: {', '.join(m['packs'])}")
    return "\n".join(lines)
