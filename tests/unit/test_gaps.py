"""Slice 25: gaps — what a set lacks, counted per rule; coverage; dismissals that
come back (D48, D48b, D48c). Invented names throughout (D29b)."""

from __future__ import annotations

from datetime import date

import pytest
import yaml
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core.brief import build_brief, watch_members
from analects.core.bundles import _manifests, dataset_init, export, keep_local, pull
from analects.core.config import load_config
from analects.core.gaps import (coverage, dismiss, gap_report, members_of, render_report,
                          report_ids, rules_of)
from analects.core.relations import add_relation
from analects.core.sources import add_event
from analects.core.store import SCHEMA_VERSION, Store, open_store
from analects.core.writes import WriteError, add_claim, add_entity, merge
from analects.mcp.server import handle_read, handle_write
from analects.packs.loader import PackError, load_schema

TODAY = date(2026, 9, 25)
TEXT = ("Kilbrae Compute builds campuses in Texas and Missouri. The Cedar campus is "
        "planned at 90,000 MW. Old news from January.")


def ev(store, schema, quote="Kilbrae Compute builds campuses in Texas and Missouri.",
       published="2026-09-01"):
    e, _, _ = add_event(store, schema.source_types, url=f"https://k.example/{published}",
                        source_type="press_release", locator="p.1", quote=quote,
                        text=TEXT, published_at=published)
    return e.id


@pytest.fixture
def org(store, schema):
    o = add_entity(store, schema, type_name="organisation",
                   fields={"name": "Kilbrae Compute", "type": "company"},
                   from_event=ev(store, schema), rejected_candidates="none").id
    merge(store, all_=True)
    return o


_made: list[str] = []


def site(store, schema, org, name, *, edges=True, published="2026-09-01", **fields):
    e = ev(store, schema, published=published)
    known = [r["id"] for r in store.db.execute("SELECT id FROM entities WHERE type='data_center'")]
    s = add_entity(store, schema, type_name="data_center",
                   fields={"name": name, "country": "US", "region": "TX", **fields},
                   edges={"developer": org} if edges else {}, from_event=e,
                   rejected_candidates=",".join(known) or "none").id
    merge(store, all_=True, confirm=["entity"], schema=schema)
    return s


def report(store, schema, ids, **kw):
    return gap_report(store, schema, ids, label="t", on=TODAY, **kw)


def rules_found(r):
    return {x["rule"]: x["count"] for x in r["rules"]}


# --------------------------------------------------------------- the rules


def test_a_county_is_expected_once_a_us_site_is_permitted(store, schema, org):
    building = site(store, schema, org, "Birch", status="construction")
    planned = site(store, schema, org, "Oak", status="announced")
    abroad = site(store, schema, org, "Cedar", status="construction", country="CA",
                  region="AB")
    r = report(store, schema, [building, planned, abroad], rules=["expect.required_when"])
    assert [e["name"] for e in r["entities"]] == ["Birch"]


def test_somebody_must_be_named_as_responsible(store, schema, org):
    s = site(store, schema, org, "Elm", edges=False, status="permitted", county="Ward County")
    r = report(store, schema, [s], rules=["expect.requires_edge"])
    assert rules_found(r) == {"expect.requires_edge": 1}
    add_relation(store, schema, subject=s, edge="owner", object_=org,
                 from_event=ev(store, schema))
    merge(store, all_=True)
    assert not report(store, schema, [s], rules=["expect.requires_edge"])["rules"]


def test_a_value_out_of_range_is_serious(store, schema, org):
    s = site(store, schema, org, "Cedar", status="announced", county="Pecos County",
             it_power_mw="90000")
    [x] = report(store, schema, [s], rules=["expect.range"])["rules"]
    assert x["severity"] == 3 and "90,000 MW is outside 1–5000" in x["entities"][0]["text"]


def test_freshness_depends_on_the_status(store, schema, org):
    old_op = site(store, schema, org, "Pine", status="operational", county="A County",
                  published="2026-01-10")
    old_ann = site(store, schema, org, "Fir", status="announced", county="B County",
                   published="2026-01-10")
    r = report(store, schema, [old_op, old_ann], rules=["expect.status_freshness", "stale.max_age"])
    # 258 days: fine for an operating site (365), stale for an announced one (180);
    # the status's own max_age (120) gives way to the limit for its status
    assert [e["name"] for e in r["entities"]] == ["Fir"]
    assert rules_found(r) == {"expect.status_freshness": 1}


def test_a_required_property_is_a_gap(store, schema, org):
    s = site(store, schema, org, "Nameless")         # no status
    assert rules_found(report(store, schema, [s], rules=["expect.required"])) == \
        {"expect.required": 1}


def test_completeness_counts_peers(store, schema, org):
    ids = [site(store, schema, org, n, status="construction", county="X County",
                locality=f"{n}ville") for n in ("A1", "B2", "C3", "D4")]
    lacking = site(store, schema, org, "E5", status="construction", county="X County")
    r = report(store, schema, ids + [lacking], rules=["completeness"])
    [x] = r["rules"]
    assert x["count"] == 1 and "locality (80%)" in x["entities"][0]["text"]
    # under five peers, "most of them have it" means nothing
    assert not report(store, schema, ids[:3] + [lacking], rules=["completeness"])["rules"]


def test_the_brief_shows_gaps_and_ranks_by_them(store, schema, org):
    s = site(store, schema, org, "Cedar", status="announced", county="Pecos County",
             it_power_mw="90000")
    b = build_brief(store, schema, s, on=TODAY)
    assert [f.rule for f in b.gaps] == ["expect.range"] and b.attention >= 3


# ------------------------------------------------------------------ loader


@pytest.mark.parametrize("rule,message", [
    ({"rule": "must_be_nice"}, "not built in"),
    ({"rule": "required_when", "property": "moon"}, "unknown property"),
    ({"rule": "required_when", "property": "county", "status": ["dreaming"]}, "not a status"),
    ({"rule": "range", "property": "name", "min": 1}, "number"),
    ({"rule": "requires_edge", "any_of": ["landlord"]}, "unknown edge"),
    ({"rule": "required_when", "property": "county", "where": "planet=Mars"}, "unknown field"),
    ({"rule": "range", "property": "it_power_mw", "min": 1, "severity": 7}, "severity"),
])
def test_the_loader_refuses_a_bad_rule(tmp_path, packs_dir, rule, message):
    import shutil
    copy = tmp_path / "packs"
    shutil.copytree(packs_dir, copy)
    f = copy / "datacenter@0.1" / "pack.yaml"
    doc = yaml.safe_load(f.read_text())
    doc["entities"]["data_center"]["expectations"] = [rule]
    f.write_text(yaml.safe_dump(doc, sort_keys=False))
    with pytest.raises(PackError, match=message):
        load_schema(copy)


def test_rules_are_listed_per_type(schema):
    [t] = rules_of(schema, "data_center")
    assert {"expect.range", "expect.requires_edge", "expect.required"} <= {r["rule"] for r in t["rules"]}


# ----------------------------------------------------------------- coverage


def test_coverage_by_a_property_and_by_an_edge(store, schema, org):
    a = site(store, schema, org, "Alder", status="construction", county="Loma County")
    b = site(store, schema, org, "Birch", status="construction", region="MO")
    c = site(store, schema, org, "Elm", edges=False, status="permitted", county="Ward County")
    by_region = coverage(store, schema, [a, b, c], "region", props=["county"])
    rows = {r["group"]: r["cells"]["county"] for r in by_region["rows"]}
    assert rows["TX"]["have"] == 2 and rows["MO"]["missing"] == [b]
    by_dev = coverage(store, schema, [a, b, c], "developer", props=["county"])
    assert [r["group"] for r in by_dev["rows"]] == ["Kilbrae Compute", "(unknown)"]


# --------------------------------------------------------------- dismissals


def test_a_dismissal_hides_a_gap_until_the_entity_changes(store, schema, org):
    b = site(store, schema, org, "Birch", status="construction", region="MO")
    with pytest.raises(WriteError, match="say why"):
        dismiss(store, schema, b, "expect.required_when", prop="county", why=" ")
    with pytest.raises(WriteError, match="no expect.range finding"):
        dismiss(store, schema, b, "expect.range", why="pre-empting")
    dismiss(store, schema, b, "expect.required_when", prop="county", why="not public yet")
    r = report(store, schema, [b], rules=["expect.required_when"])
    assert not r["rules"] and len(r["dismissed"]) == 1
    shown = report(store, schema, [b], rules=["expect.required_when"], include_dismissed=True)
    assert shown["rules"] and "shown although dismissed" in render_report(shown)
    add_claim(store, schema, entity_id=b, prop="locality", raw="Warrensburg",
              from_event=ev(store, schema, published="2026-09-20"))
    merge(store, all_=True)
    back = report(store, schema, [b], rules=["expect.required_when"])
    assert back["returned"] and "the entity has changed since" in render_report(back)


def test_a_dismissal_travels_and_stays_home_with_a_kept_entity(store, schema, org, tmp_path,
                                                                monkeypatch):
    b = site(store, schema, org, "Birch", status="construction", region="MO")
    kept = site(store, schema, org, "Secret", status="construction", region="MO")
    dismiss(store, schema, b, "expect.required_when", prop="county", why="not public yet")
    dismiss(store, schema, kept, "expect.required_when", prop="county", why="private")
    keep_local(store, [kept], "a private site")
    ds = tmp_path / "ds"
    dataset_init(ds, schema, load_config())
    export(store, schema, ds)
    rows = "".join((d / "rows.jsonl").read_text() for d, _ in _manifests(ds))
    assert "not public yet" in rows and "private" not in rows.replace("private site", "")
    other = open_store(tmp_path / "other.db")
    pull(other, schema, ds, git=False)
    r = gap_report(other, schema, [b], on=TODAY, rules=["expect.required_when"])
    assert not r["rules"] and r["dismissed"][0]["dismissal"]["why"] == "not public yet"
    other.close()


# ------------------------------------------------------------ worklists


def test_a_report_saves_as_a_watchlist(store, schema, org):
    ids = [site(store, schema, org, "Birch", status="construction", region="MO"),
           site(store, schema, org, "Alder", status="construction", county="Loma County")]
    r = report(store, schema, ids, rules=["expect"])
    out = CliRunner().invoke(app, ["gaps", "--type", "data_center", "--rule", "expect",
                                   "--save", "fix-first"])
    assert out.exit_code == 0, out.output
    members, _ = watch_members(store, schema, "fix-first")
    assert members == report_ids(r)


def test_every_surface_agrees(store, schema, org):
    site(store, schema, org, "Cedar", status="announced", county="Pecos County",
         it_power_mw="90000")
    cli = CliRunner().invoke(app, ["gaps", "--type", "data_center", "--json"])
    import json
    mcp = handle_read("gaps", type="data_center")
    assert json.loads(cli.output)["rules"] == mcp["rules"]
    grid = handle_read("coverage", type="data_center", by="region")
    assert grid["ok"] and grid["rows"][0]["group"] == "TX"
    assert "expect.range" in handle_read("gap_rules", type="data_center")["text"]
    r = handle_write("gap_dismiss", entity="Cedar", rule="expect.range",
                     why="a typo in the release, reported to them")
    assert r["ok"], r
    cov = CliRunner().invoke(app, ["gaps", "coverage", "--type", "data_center", "--by", "region"])
    assert cov.exit_code == 0 and "TX" in cov.output


# --------------------------------------------------------------- migration


def test_a_schema_9_graph_gains_dismissals(store):
    path = store.path
    store.db.execute("DROP TABLE dismissals")
    store.db.commit()
    store.close()
    again = Store(path)
    assert again.db.execute("SELECT value FROM meta WHERE key='schema_version'"
                            ).fetchone()[0] == str(SCHEMA_VERSION)
    assert again.db.execute("SELECT COUNT(*) FROM dismissals").fetchone()[0] == 0
    again.close()


def test_the_brief_leaves_out_a_dismissed_gap_until_the_entity_changes(store, schema, org):
    from analects.core.brief import render_brief
    s = site(store, schema, org, "Cedar", status="announced", county="Pecos County",
             it_power_mw="90000")
    dismiss(store, schema, s, "expect.range", why="a unit slip in the release, reported")
    b = build_brief(store, schema, s, on=TODAY)
    assert not b.gaps and b.dismissed == 1
    assert "dismissed: 1 finding(s), until it changes" in render_brief(b, schema)
    add_claim(store, schema, entity_id=s, prop="locality", raw="Fort Stockton",
              from_event=ev(store, schema, published="2026-09-20"))
    merge(store, all_=True)
    assert [f.rule for f in build_brief(store, schema, s, on=TODAY).gaps] == ["expect.range"]
