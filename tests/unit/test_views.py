"""Slice 27: what we believe, as a table — it must say exactly what `analects get` says,
cite the claims behind every row, rebuild when it is stale and never travel
(D50). Invented names (D29b)."""

from __future__ import annotations

import json
from datetime import date

import pytest

from analects.core import views
from analects.core.bundles import dataset_init, export
from analects.core.read import get_entity
from analects.core.sources import add_event
from analects.core.store import SCHEMA_VERSION, open_store
from analects.core.writes import add_claim, add_entity, merge
from analects.packs.loader import load_schema
from tests.golden.test_golden import GOLDEN_DIR, run_session

TEXT = ("Kilbrae Compute is building the Alder campus in Loma County, Texas, at 300 MW. "
        "Kilbrae Compute runs the Alder campus. A blog says Alder is at 500 MW.")

#: sessions that between them hold every shape: multi-valued fields, periods,
#: event edges, contested and unverified values, rumours, projections, merges
SESSIONS = ["slice1_contested", "slice3_brief", "slice4_resolver", "slice13_path",
            "politics_s8_division", "politics_real_members", "slice26_refresh"]


def ev(store, schema, quote, url="https://kilbrae.example/a", source_type="press_release"):
    e, _, _ = add_event(store, schema.source_types, url=url, source_type=source_type,
                        locator="p.1", quote=quote, text=TEXT, published_at="2026-09-01")
    return e.id


@pytest.fixture
def alder(store, schema):
    e = ev(store, schema, "Kilbrae Compute runs the Alder campus.")
    org = add_entity(store, schema, type_name="organisation",
                     fields={"name": "Kilbrae Compute", "type": "company"}, from_event=e,
                     rejected_candidates="none").id
    site = add_entity(store, schema, type_name="data_center",
                      fields={"name": "Alder Campus", "country": "US", "region": "TX",
                              "county": "Loma County", "status": "construction",
                              "it_power_mw": "300"},
                      edges={"operator": org}, from_event=e, rejected_candidates="none").id
    merge(store, all_=True, confirm=["entity"], schema=schema)
    return site, org


def rows(store, where="1=1"):
    return store.query(f"SELECT * FROM current_values WHERE {where} "
                       "ORDER BY entity_id, kind, property, standing, value")


def test_every_row_names_its_claims(store, schema, alder):
    site, org = alder
    views.build(store, schema)
    power = rows(store, f"entity_id='{site}' AND property='it_power_mw'")
    assert len(power) == 1 and power[0].value_num == 300 and power[0].unit == "MW"
    assert power[0].standing == "current" and json.loads(power[0].claim_ids)
    op = rows(store, f"entity_id='{site}' AND kind='relation'")[0]
    assert (op.property, op.object_id, op.object_name) == ("operator", org, "Kilbrae Compute")
    back = rows(store, f"entity_id='{org}' AND kind='relation_in'")[0]
    assert back.object_id == site
    for r in rows(store):
        assert json.loads(r.claim_ids), r.data


def test_a_value_we_do_not_believe_is_its_own_row(store, schema, alder):
    site, _ = alder
    e = ev(store, schema, "A blog says Alder is at 500 MW.", url="https://blog.example/x",
           source_type="reporting")
    add_claim(store, schema, entity_id=site, prop="it_power_mw", raw="500", from_event=e)
    merge(store, all_=True, schema=schema, policy="auto")
    views.build(store, schema)
    got = {(r.standing, r.value_num) for r in
           rows(store, f"entity_id='{site}' AND property='it_power_mw'")}
    assert ("current", 300) in got
    assert any(standing in ("unverified_update", "contested") and v == 500
               for standing, v in got), got


def test_the_table_rebuilds_only_when_stale(store, schema, alder):
    site, _ = alder
    assert views.ensure(store, schema) is True
    assert views.ensure(store, schema) is False
    e = ev(store, schema, "Kilbrae Compute runs the Alder campus.")
    add_claim(store, schema, entity_id=site, prop="locality", raw="Lomaville", from_event=e)
    assert views.ensure(store, schema) is False          # staged: nothing we believe changed
    merge(store, all_=True, schema=schema, policy="auto")
    assert views.ensure(store, schema) is True
    assert rows(store, f"property='locality'")[0].value == "Lomaville"
    assert views.ensure(store, schema, on=date(2030, 1, 1)) is True   # another day


def test_the_table_never_travels(store, schema, alder, tmp_path):
    views.build(store, schema)
    ds = tmp_path / "ds"
    dataset_init(ds, schema)
    export(store, schema, ds)
    text = "".join(f.read_text(errors="ignore") for f in ds.rglob("*.jsonl"))
    assert "current_values" not in text and "built_at" not in text


def test_a_graph_migrates_to_this_schema(tmp_path, packs_dir):
    db = tmp_path / "old.db"
    s = open_store(db)
    s.db.execute("DROP TABLE current_values")
    s.db.execute("DROP TABLE saved_queries")
    s.db.execute("UPDATE meta SET value='11' WHERE key='schema_version'")
    s.db.commit()
    s.close()
    s = open_store(db)
    assert s.db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0] \
        == str(SCHEMA_VERSION)
    assert s.db.execute("SELECT COUNT(*) FROM current_values").fetchone()[0] == 0


@pytest.mark.parametrize("name", SESSIONS)
def test_the_table_says_what_get_says(name, tmp_path, monkeypatch, packs_dir):
    session = json.loads((GOLDEN_DIR / f"{name}.json").read_text())
    config = tmp_path / "analects.yaml"
    config.write_text("write_policy: " + session.get("write_policy", "auto") + "\n")
    monkeypatch.setenv("ANALECTS_CONFIG", str(config))
    monkeypatch.setenv("ANALECTS_NOW", session.get("today", "2026-03-20") + "T12:00:00+00:00")
    monkeypatch.setenv("ANALECTS_AS", "analyst")
    db = tmp_path / "graph.db"
    run_session(session, db)
    on = date.fromisoformat(session.get("today", "2026-03-20"))
    schema = load_schema(packs_dir)
    store = open_store(db)
    views.build(store, schema, on=on)
    for r in rows(store, "standing='current' AND kind='property'"):
        view = get_entity(store, schema, r.entity_id, on=on)
        st = view.state[r.property]
        believed = (st.values if st.spec.multi else [st.current] if st.current else []) \
            + list(st.events) + list(st.periods.values())
        ids = [sorted(e.claim.id for e in sv.evidence) for sv in believed]
        assert json.loads(r.claim_ids) in ids, (name, r.data)
    for eid in [r[0] for r in store.db.execute("SELECT DISTINCT entity_id FROM current_values")]:
        view = get_entity(store, schema, eid, on=on)
        for prop, st in view.state.items():
            if st.current and not st.spec.multi:
                assert rows(store, f"entity_id='{eid}' AND property='{prop}' "
                                   "AND standing='current' AND kind='property'"), (name, prop)
    store.close()


def test_an_incoming_relation_is_named_by_its_edge(store, schema, alder):
    site, org = alder
    views.build(store, schema)
    back = rows(store, f"entity_id='{org}' AND kind='relation_in'")[0]
    assert back.property == "operator" and back.object_type == "data_center"
    assert back.label == "← data_center.operator"
    view = store.db.execute("SELECT name FROM sqlite_master WHERE type='view' "
                            "AND name='v_data_center'").fetchone()
    assert view, "the type views are kept in the file, for Datasette"
