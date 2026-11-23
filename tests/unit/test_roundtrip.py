"""The proof of slice 22: a graph written out as bundles and rebuilt reads the same.

Every golden session — both packs, every shape of data the build has met — is
replayed, exported to a dataset, and rebuilt into a new database. The two graphs
must render identically: every entity's page, full brief and trace; the review
of what is staged; what each changeset changed; the audit; the changeset list
(D47c); and, with every scope shared, each scope's sweep plan and the log of who
contributed what (D47l, D47m, D47p), and the review queue (D49c). With the default capture rule, the only
difference allowed is that a reading the dataset did not share is reported as
not held (D47d).
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
import yaml

from analects.core.brief import build_brief, render_brief
from analects.core.bundles import dataset_init, export, rebuild
from analects.core.config import load_config
from analects.core.read import get_entity, render_entity
from analects.core.gaps import gap_report, members_of, render_report
from analects.core.log import build_log, render_log
from analects.core import views
from analects.core.queue import build_queue, render_queue
from analects.core.review import build_review, render_review
from analects.core.scopes import render_sweep_plan, scope_share, sweep_plan
from analects.core.sources import audit_sources, render_audit
from analects.core.store import open_store
from analects.core.trace import render_trace, trace
from analects.core.who import render_changesets
from analects.packs.loader import load_schema
from tests.golden.test_golden import SESSIONS, run_session


def reads(db: Path, schema, on: date) -> dict[str, str]:
    """Everything a person can read from a graph, rendered."""
    store = open_store(db)
    out: dict[str, str] = {}
    for (eid,) in store.db.execute("SELECT id FROM entities ORDER BY created_at, id"):
        out[f"get {eid}"] = render_entity(get_entity(store, schema, eid, on=on), schema)
        out[f"brief {eid}"] = render_brief(build_brief(store, schema, eid, on=on), schema,
                                           full=True)
        out[f"trace {eid}"] = render_trace(trace(store, schema, eid))
    out["review"] = render_review(store, build_review(store, schema))
    for (cs,) in store.db.execute("SELECT id FROM changesets ORDER BY opened_at, id"):
        out[f"diff {cs}"] = render_review(store, build_review(store, schema, cs, merged=True),
                                          merged=True)
    out["audit"] = render_audit(audit_sources(store))
    out["changesets"] = render_changesets(store.changeset_list())
    for (name,) in store.db.execute("SELECT name FROM watchlists ORDER BY name"):
        out[f"sweep plan {name}"] = render_sweep_plan(sweep_plan(store, schema, name, on=on))
    # every gap per type, dismissals included: they travel too (D48c)
    for (type_name,) in store.db.execute("SELECT DISTINCT type FROM entities ORDER BY type"):
        label, ids = members_of(store, schema, type_name=type_name)
        out[f"gaps {type_name}"] = render_report(gap_report(
            store, schema, ids, label=label, include_dismissed=True, on=on), detail=True)
    out["log"] = render_log(build_log(store))
    # the review queue, with each proposal's support: a checker's judgements travel
    # with its changeset, and a refresh's "nothing newer" marks the gaps (D49, D49b)
    out["queue"] = render_queue(build_queue(store, schema, on=on))
    # and every question a pack ships gets the same answer from the rebuilt graph;
    # a query saved in one graph stays there, like its watchlists (D50b)
    for q in views.queries(store, schema):
        if q["from"] != "pack":
            continue
        out[f"query {q['name']}"] = views.render_rows(views.query_run(
            store, schema, q["name"], on=on, limit=None))
    store.close()
    return out


def replay(path: Path, tmp_path: Path, monkeypatch, packs_dir) -> tuple[Path, date]:
    session = json.loads(path.read_text())
    config = tmp_path / "analects.yaml"
    config.write_text("write_policy: " + session.get("write_policy", "auto") + "\n"
                      + (f"fetch: {session['fetch']}\n" if session.get("fetch") else ""))
    monkeypatch.setenv("ANALECTS_CONFIG", str(config))
    monkeypatch.setenv("ANALECTS_NOW", session.get("today", "2026-03-20") + "T12:00:00+00:00")
    monkeypatch.setenv("ANALECTS_AS", session.get("as", "analyst"))
    monkeypatch.delenv("ANALECTS_DATASET", raising=False)
    db = tmp_path / "graph.db"
    run_session(session, db)
    return db, date.fromisoformat(session.get("today", "2026-03-20"))


def share(dataset: Path, *, everything: bool, schema) -> None:
    doc = yaml.safe_load((dataset / "dataset.yaml").read_text())
    if everything:
        doc["captures"] = {"share_source_types": list(schema.source_types),
                           "share_domains": []}
    (dataset / "dataset.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))


def share_scopes(store, schema, dataset: Path) -> None:
    """Every scope and watchlist into the dataset, so its sweep log travels (D47l).

    Two things never travel, by design, and are set aside before the graphs are
    compared: a lease, which says who is sweeping a channel in THIS graph right
    now (D47n), and a local-only channel with what it turned up (D47l)."""
    for (name,) in store.db.execute("SELECT name FROM watchlists").fetchall():
        scope_share(store, schema, name, dataset)
    store.db.execute("DELETE FROM leases")
    store.db.execute("DELETE FROM channels WHERE local_only=1")
    # what a local-only channel turned up, and a changeset that held only that
    q = store.db.execute
    held = {r[0] for r in q("SELECT changeset_id FROM sweeps WHERE local_only=1 UNION "
                            "SELECT changeset_id FROM candidates WHERE local_only=1")}
    q("DELETE FROM dispositions WHERE candidate_id IN "
      "(SELECT id FROM candidates WHERE local_only=1)")
    q("DELETE FROM candidates WHERE local_only=1")
    q("DELETE FROM sweeps WHERE local_only=1")
    from analects.core.store import LOG_TABLES, STAGED_TABLES
    for cs in held:
        if not any(q(f"SELECT 1 FROM {t} WHERE changeset_id=? LIMIT 1", (cs,)).fetchone()
                   for t in (*STAGED_TABLES, *LOG_TABLES)):
            q("DELETE FROM changesets WHERE id=?", (cs,))
    store.db.commit()


@pytest.mark.parametrize("path", SESSIONS, ids=lambda p: p.stem)
def test_a_rebuilt_graph_reads_the_same(path, tmp_path, monkeypatch, packs_dir):
    schema = load_schema(packs_dir)
    db, on = replay(path, tmp_path, monkeypatch, packs_dir)
    dataset = tmp_path / "proof-dataset"
    dataset_init(dataset, schema, load_config())
    share(dataset, everything=True, schema=schema)

    store = open_store(db)
    share_scopes(store, schema, dataset)
    first = export(store, schema, dataset)
    store.close()
    assert first["written"], "a replayed session has changesets to export"
    before = reads(db, schema, on)

    rebuilt = tmp_path / "proof-rebuilt.db"
    rebuild(dataset, rebuilt, schema)
    after = reads(rebuilt, schema, on)

    assert after.keys() == before.keys()
    for key in before:
        assert after[key] == before[key], f"{path.stem}: {key} reads differently"

    # and exporting again writes nothing: the dataset already holds it all
    store = open_store(db)
    assert export(store, schema, dataset)["written"] == []
    store.close()


@pytest.mark.parametrize("name", ["slice17a_decisions", "politics_real_members"])
def test_with_the_default_rule_only_unshared_readings_differ(
        name, tmp_path, monkeypatch, packs_dir):
    """Press pages are not shared, official records are; the rebuilt audit says
    which quotes it cannot re-check here, and nothing else changes."""
    schema = load_schema(packs_dir)
    path = next(p for p in SESSIONS if p.stem == name)
    db, on = replay(path, tmp_path, monkeypatch, packs_dir)
    dataset = tmp_path / "proof-dataset"
    dataset_init(dataset, schema, load_config())
    store = open_store(db)
    share_scopes(store, schema, dataset)
    export(store, schema, dataset)
    store.close()
    before = reads(db, schema, on)
    rebuilt = tmp_path / "proof-rebuilt.db"
    rebuild(dataset, rebuilt, schema)
    after = reads(rebuilt, schema, on)
    changed = {k for k in before if before[k] != after[k]}
    assert changed <= {"audit"} | {k for k in before if k.startswith("trace ")}
    if name.startswith("politics_real"):
        assert not changed, "Parliament's records are shared, so nothing differs"
    else:
        assert "NOT HELD HERE" in after["audit"] and "CANNOT BE PRODUCED" not in after["audit"]
