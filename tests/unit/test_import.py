"""Slice 5: importers — one event per record, no duplicates, and re-runnable (D22)."""

from __future__ import annotations

from pathlib import Path

import pytest

from analects.core.claims import entity_state
from analects.core.config import Config, DEFAULT_CONFIG
from analects.core.importers import ImportFailed, importers, run_import
from analects.core.importers.epoch import _place, _tagged
from analects.core.importers.parliament import _split_name
from analects.core.notes import open_deferred
from analects.core.resolve import dupes
from analects.core.sources import snapshot_text, verify_quote
from analects.core.writes import resolve_ref

GOLDEN = Path(__file__).resolve().parents[1] / "golden"
EPOCH = GOLDEN / "sources" / "epoch"
MEMBER = GOLDEN / "sources" / "members-api" / "4795.json"
PEER = GOLDEN / "sources" / "members-api" / "1467.json"
PUBLISHED = "2026-09-21"


@pytest.fixture
def cfg():
    return Config(dict(DEFAULT_CONFIG))


def epoch(store, schema, **kw):
    kw.setdefault("published_at", PUBLISHED)
    return run_import(store, schema, "epoch-data-centers", str(EPOCH), **kw)


# ----------------------------------------------------------------- the registry


def test_importers_describe_themselves():
    assert set(importers()) == {"epoch-data-centers", "parliament-member",
                                "parliament-interests", "parliament-votes",
                                "neso-tec", "companies-house", "companies-house-api", "hansard",
                                "planning", "holyrood", "areas", "councillors",
                                "committee-votes"}
    assert all(i.description for i in importers().values())


def test_an_importer_keeps_the_name_it_had():
    """D64: the planning importer read only Scotland until slice 38; the name
    the channels and runs already use still reaches it."""
    from analects.core.importers import get_importer
    assert get_importer("scottish-planning") is get_importer("planning")


def test_an_unknown_importer_lists_the_known_ones(store, schema):
    with pytest.raises(ImportFailed, match="Known: areas, committee-votes, companies-house"):
        run_import(store, schema, "nope", None)


def test_a_missing_file_says_so(store, schema):
    with pytest.raises(ImportFailed, match="does not exist"):
        run_import(store, schema, "epoch-data-centers", "/nowhere/at/all")


def test_the_parliament_importer_wants_the_biography_beside_it(store, schema, tmp_path):
    lonely = tmp_path / "4795.json"
    lonely.write_text(MEMBER.read_text())
    with pytest.raises(ImportFailed, match="biography is missing"):
        run_import(store, schema, "parliament-member", str(lonely))


# --------------------------------------------------------------------- epoch


def test_epoch_import_creates_sites_with_their_timelines(store, schema, cfg):
    result = epoch(store, schema)
    assert result.counts()["created"] == 7      # every site in the subset
    site = resolve_ref(store, schema, "Colossus 2")
    state = entity_state(store, schema.entity("data_center"), site, cfg)
    assert state["it_power_mw"].current.stored["value"] == 946
    assert state["country"].current.stored["value"] == "US"
    assert state["region"].current.stored["value"] == "TN"


def test_one_event_per_record_not_per_value(store, schema):
    """D25a: a row supports many claims and is quoted once."""
    epoch(store, schema)
    events = len(store.query("SELECT * FROM events"))
    claims = len(store.query("SELECT * FROM claims"))
    assert events < claims / 3, (events, claims)
    # and every claim from a record cites that record's event
    per_event = store.query(
        "SELECT event_id, COUNT(*) n FROM claims GROUP BY 1 ORDER BY n DESC")
    assert per_event[0].n > 1


def test_every_quote_is_checked_against_the_source(store, schema):
    """Hard rule 6 is not waived for machine-readable records (D31c)."""
    epoch(store, schema)
    assert not store.query("SELECT * FROM events WHERE quote_verified=0")
    source = store.query("SELECT * FROM sources")[0]
    text = snapshot_text(source)
    for event in store.query("SELECT * FROM events LIMIT 20"):
        assert verify_quote(event.quote, text), event.locator


def test_a_future_row_is_a_projection(store, schema, cfg):
    """D31e: rows dated after publication are Epoch's forecast, not facts."""
    epoch(store, schema)
    site = resolve_ref(store, schema, "Colossus 2")
    state = entity_state(store, schema.entity("data_center"), site, cfg)
    assert state["it_power_mw"].current.stored["value"] == 946
    assert [p.stored["value"] for p in state["it_power_mw"].projections] == [1531]


def test_an_observation_ends_where_the_next_begins(store, schema, cfg):
    """D31f: left open-ended, a site would dispute every figure with itself."""
    epoch(store, schema)
    site = resolve_ref(store, schema, "Colossus 2")
    state = entity_state(store, schema.entity("data_center"), site, cfg)
    assert not state["it_power_mw"].is_contested
    earlier = entity_state(store, schema.entity("data_center"), site, cfg,
                           as_of="2025-12-01")
    assert earlier["it_power_mw"].current.stored["value"] == 239


def test_a_speculative_tag_becomes_a_rumour(store, schema, cfg):
    """Epoch marks some users #speculative; those must not read as fact."""
    from analects.core.claims import relation_state
    epoch(store, schema)
    site = resolve_ref(store, schema, "Amazon Ridgeland")
    out, _ = relation_state(store, schema, site, "data_center", cfg)
    assert out["owner"].current.stored["label"] == "Amazon"
    assert [r.stored["label"] for r in out["tenant"].rumours] == ["Anthropic"]
    assert out["tenant"].current is None


def test_an_edge_with_only_a_rumour_still_shows_its_name(store, schema, cfg):
    """D31h: without the label, a speculative tenant read as a speculative owner."""
    from analects.core.read import get_entity, render_entity
    epoch(store, schema)
    site = resolve_ref(store, schema, "Amazon Ridgeland")
    text = render_entity(get_entity(store, schema, site), schema)
    lines = [ln for ln in text.splitlines() if "Anthropic" in ln or "tenant" in ln]
    assert any(ln.strip().startswith("tenant") for ln in lines), lines


def test_status_is_derived_from_the_building_count(store, schema, cfg):
    epoch(store, schema)
    site = resolve_ref(store, schema, "Colossus 2")
    state = entity_state(store, schema.entity("data_center"), site, cfg)
    current = state["status"].current
    assert current.stored["value"] == "operational"
    assert current.evidence[0].claim.kind == "derived"
    # D7d: scored at its input, not at its input times its own source again
    assert current.score == pytest.approx(0.4)


def test_nothing_is_invented_for_a_site_we_cannot_place(store, schema, cfg):
    """A non-US address has no state to parse, so region is simply absent."""
    epoch(store, schema)
    site = resolve_ref(store, schema, "Huawei Horinger")
    state = entity_state(store, schema.entity("data_center"), site, cfg)
    assert state["country"].current.stored["value"] == "CN"
    assert "region" not in state and "locality" not in state


# ------------------------------------------------------------- doing it twice


def test_importing_the_same_file_again_changes_nothing(store, schema):
    epoch(store, schema)
    before = {t: len(store.query(f"SELECT * FROM {t}"))
              for t in ("events", "entities", "claims", "deferred")}
    result = epoch(store, schema)
    after = {t: len(store.query(f"SELECT * FROM {t}")) for t in before}
    assert after == before
    assert set(result.counts()) <= {"unchanged", "deferred", "skipped"}


def test_a_second_import_does_not_ask_the_same_question_twice(store, schema):
    """D31g: the question is about two entities, not about the row that hit it."""
    epoch(store, schema)
    asked = len(open_deferred(store, unattached=True))
    epoch(store, schema)
    assert len(open_deferred(store, unattached=True)) == asked


# ---------------------------------------------------- what it refuses to decide


def test_two_sites_numbered_differently_are_two_sites(store, schema):
    """D36b: Colossus 1 and Colossus 2 used to be a question for a person.

    They are one character apart, so the resolver proposed them as each other
    and the import stopped to ask — taking thirteen of Colossus 1's timeline
    rows down with it. A bare number in a name numbers the thing it names.
    """
    result = epoch(store, schema)
    assert resolve_ref(store, schema, "Colossus 1")
    assert resolve_ref(store, schema, "Colossus 2")
    assert not [r for r in result.records
                if r.outcome in ("deferred", "skipped") and "Colossus" in r.subject]


def a_rival_name(store, schema, name="Colossus"):
    """Seed an entity whose name is a genuine near miss for an imported one.

    Not numbered: only one side carries a bare number, so the numbering rule has
    nothing to compare and the close call stands — which is the point, since the
    deferral machinery still has to work for the calls that are really close.
    """
    from analects.core.ops import run_ops
    from analects.core.writes import merge
    run_ops(store, schema, [
        {"op": "event", "as": "$e", "source": "https://rival.test/a",
         "type": "reporting", "locator": "p.1", "quote": f"{name} exists",
         "text": f"{name} exists."},
        {"op": "entity", "as": "$x", "type": "data_center", "from": "$e",
         "fields": {"name": name, "country": "US", "region": "TN"},
         "rejected_candidates": "none"}])
    merge(store, all_=True, policy="auto")


def test_a_close_call_is_deferred_not_guessed(store, schema):
    """An importer never decides this (D22)."""
    a_rival_name(store, schema)
    result = epoch(store, schema)
    deferred = {r.subject for r in result.records if r.outcome == "deferred"}
    assert deferred == {"Colossus 1", "Colossus 2"}, deferred
    texts = [d.text for d in open_deferred(store, unattached=True)]
    assert any("Colossus 1" in t and "'Colossus'" in t for t in texts)


def test_the_timelines_of_a_deferred_site_are_one_line_not_thirteen(store, schema):
    """D31g: one decision outstanding, not thirteen failures."""
    a_rival_name(store, schema)
    result = epoch(store, schema)
    skipped = [r for r in result.records if r.outcome == "skipped"]
    assert skipped and all("was not imported (deferred)" in r.detail for r in skipped)
    assert all("Colossus" in r.detail for r in skipped)


def test_accept_new_lets_a_person_answer_it(store, schema, cfg):
    a_rival_name(store, schema)
    epoch(store, schema)
    result = epoch(store, schema, accept_new=["Colossus 1"])
    assert result.counts()["created"] == 1
    site = resolve_ref(store, schema, "Colossus 1")
    state = entity_state(store, schema.entity("data_center"), site, cfg)
    assert state["it_power_mw"].current is not None


def test_an_ambiguous_supporting_entity_does_not_block_the_site(store, schema):
    """Epoch names an owner `Google` and a user `Google DeepMind` (D31g).

    The site itself is not in doubt, so it is imported and the question about
    the two companies is left for a person.
    """
    result = epoch(store, schema)
    waltham = next(r for r in result.records
                   if r.subject == "Google Waltham Cross")
    assert waltham.outcome == "created"
    assert "Google DeepMind" in (waltham.detail or "")
    assert resolve_ref(store, schema, "Google Waltham Cross")


def test_a_name_we_matched_by_does_not_become_a_rival_name(store, schema, cfg):
    """D31j: found in the slice-5 sweep.

    Epoch calls Google's lab "Google DeepMind". Once a person records that as an
    alias of Google, the next import resolves it — and used to write it back as a
    second `name`, so the company started rendering under its own alias.
    """
    from analects.core.ops import run_ops
    from analects.core.writes import merge
    epoch(store, schema)
    google = resolve_ref(store, schema, "Google")
    run_ops(store, schema, [
        {"op": "event", "as": "$e", "source": "https://blog.google/deepmind",
         "type": "press_release", "locator": "¶1",
         "quote": "Google DeepMind is our AI research lab",
         "text": "Google DeepMind is our AI research lab, part of Google.",
         "published_at": "2026-09-21"},
        {"op": "claim", "entity": google, "property": "aliases",
         "value": "Google DeepMind", "from": "$e"}])
    merge(store, all_=True)

    epoch(store, schema)
    state = entity_state(store, schema.entity("organisation"), google, cfg)
    assert state["name"].current.stored["value"] == "Google"
    assert not state["name"].is_contested
    assert "Google DeepMind" in {v.stored["value"] for v in state["aliases"].values}


def test_a_name_already_on_record_is_not_written_again(store, schema):
    """Re-importing a site does not restate the name it was matched by."""
    epoch(store, schema)
    before = len(store.query("SELECT * FROM claims WHERE property='name'"))
    epoch(store, schema)
    assert len(store.query("SELECT * FROM claims WHERE property='name'")) == before


def test_dry_run_writes_nothing(store, schema):
    result = epoch(store, schema, dry_run=True)
    assert result.counts()["created"] == 7      # nothing is deferred: nothing exists
    assert store.query("SELECT * FROM entities") == []


def test_stage_leaves_it_for_review(store, schema):
    result = epoch(store, schema, merge_after=False)
    assert result.staged and not result.merged
    assert store.query("SELECT * FROM entities WHERE status='merged'") == []


def test_limit_stops_early(store, schema):
    result = epoch(store, schema, limit=2)
    assert result.counts()["created"] == 2


# ---------------------------------------------------------------- parliament


def test_a_party_change_arrives_as_two_ranges(store, schema, cfg):
    run_import(store, schema, "parliament-member", str(MEMBER),
               published_at="2026-09-18")
    person = resolve_ref(store, schema, "Mrs Natalie Elphicke")
    spec = schema.entity("person")
    assert entity_state(store, spec, person, cfg,
                        as_of="2022-01-01")["party"].current.stored["value"] \
        == "Conservative"
    assert entity_state(store, spec, person, cfg,
                        as_of="2024-05-20")["party"].current.stored["value"] == "Labour"
    # and today she is neither: the seat ended at the 2024 dissolution
    now = entity_state(store, spec, person, cfg)
    assert now["party"].current is None
    assert now["status"].current.stored["value"] == "former"


def test_the_json_quote_check_survives_pretty_printing(store, schema):
    """D31c: a nested record quotes itself; whitespace folding does the rest."""
    run_import(store, schema, "parliament-member", str(MEMBER),
               published_at="2026-09-18")
    assert not store.query("SELECT * FROM events WHERE quote_verified=0")


def test_a_peer_gets_no_invented_surname(store, schema, cfg):
    """D31i: in the Lords `nameListAs` is a title and an initial, not a name."""
    result = run_import(store, schema, "parliament-member", str(PEER),
                        published_at="2026-09-18")
    person = resolve_ref(store, schema, "Lord Cameron of Chipping Norton")
    state = entity_state(store, schema.entity("person"), person, cfg)
    assert "surname" not in state and "given_name" not in state
    # the missing required property is reported at review, which an import
    # reports as what a stricter policy would have asked about (D33b, D33e)
    assert any("surname" in r for r in result.would_hold)


def test_split_name_only_trusts_the_commons_form():
    assert _split_name("Elphicke, Mrs Natalie", "commons") == {
        "surname": "Elphicke", "given_name": "Natalie"}
    assert _split_name("Cameron of Chipping Norton, L.", "lords") == {}
    assert _split_name("Cameron of Chipping Norton, L.", "commons") == {
        "surname": "Cameron of Chipping Norton"}      # an initial is not a name
    assert _split_name("Nobody", "commons") == {}


def test_two_members_do_not_collide(store, schema):
    run_import(store, schema, "parliament-member", str(MEMBER),
               published_at="2026-09-18")
    run_import(store, schema, "parliament-member", str(PEER),
               published_at="2026-09-18")
    assert not dupes(store, schema, "person")
    assert resolve_ref(store, schema, "Elphicke, Mrs Natalie") == \
        resolve_ref(store, schema, "Mrs Natalie Elphicke")


# ------------------------------------------------------------- small readers


def test_tagged_splits_names_from_epochs_confidence_marks():
    assert _tagged("Anthropic #confident, Cursor #likely, X #speculative") == [
        ("Anthropic", "stated"), ("Cursor", "stated"), ("X", "rumoured")]
    assert _tagged("") == []
    assert _tagged("Plain Name") == [("Plain Name", "stated")]


def test_place_reads_a_us_address_and_nothing_else():
    assert _place("5420 Tulane Rd, Memphis, TN 38109") == {
        "region": "TN", "locality": "Memphis"}
    assert _place("Horinger, Inner Mongolia") == {}
    assert _place("") == {}
