"""Staging, values, merge and reject cascades."""

from __future__ import annotations

import pytest

from analects.core.read import get_entity
from analects.core.sources import add_event
from analects.core.values import parse_date, parse_money, parse_value, render_value
from analects.core.writes import (WriteError, add_claim, add_entity, merge, reject, resolve_ref)

TEXT = ("The Abilene campus has begun operations. It is designed for 1.2 GW "
        "of IT capacity, at a cost of $3.4bn, with first delivery in H2 2026.")


@pytest.fixture
def event(store, schema):
    ev, _, _ = add_event(store, schema.source_types,
                         url="https://crusoe.ai/news/abilene",
                         source_type="press_release", locator="para 1",
                         quote="has begun operations", text=TEXT,
                         published_at="2026-03-10")
    return ev


@pytest.fixture
def site(store, schema, event):
    return add_entity(store, schema, type_name="data_center",
                      fields={"name": "Crusoe Abilene", "country": "US",
                              "region": "TX", "status": "operational"},
                      from_event=event.id, rejected_candidates="none").id


# ------------------------------------------------------------------ values


@pytest.mark.parametrize("text,expected,precision", [
    ("2026", "2026", "year"),
    ("2026-H2", "2026-H2", "half"),
    ("2026-Q3", "2026-Q3", "quarter"),
    ("2026-06", "2026-06", "month"),
    ("2026-06-14", "2026-06-14", "day"),
])
def test_partial_dates(text, expected, precision):
    assert parse_date(text) == (expected, precision)


def test_a_vague_date_is_refused_with_the_allowed_forms():
    with pytest.raises(ValueError, match="2026-H2"):
        parse_date("mid 2026")


@pytest.mark.parametrize("text,amount,currency", [
    ("$3.4bn", 3_400_000_000, "USD"),
    ("USD 3400000000", 3_400_000_000, "USD"),
    ("£25,000", 25_000, "GBP"),
    ("2.5m EUR", 2_500_000, "EUR"),
])
def test_money_keeps_its_currency(text, amount, currency):
    assert parse_money(text) == (amount, currency)


def test_money_without_a_currency_is_refused():
    """D19: money is never converted, so it must say which currency it is."""
    with pytest.raises(ValueError, match="never converted"):
        parse_money("3400000000")


def test_enum_value_is_checked(schema):
    spec = schema.entity("data_center").prop("status")
    with pytest.raises(ValueError, match="Allowed"):
        parse_value(spec, "status", "under_construction")


def test_number_keeps_its_unit(schema):
    spec = schema.entity("data_center").prop("it_power_mw")
    stored = parse_value(spec, "it_power_mw", "1,200")
    assert stored["value"] == 1200 and stored["unit"] == "MW"
    assert render_value(stored) == "1,200 MW"


# ----------------------------------------------------------------- staging


def test_nothing_reaches_the_graph_before_merge(store, schema, site):
    view = get_entity(store, schema, site)
    assert view.state == {}
    assert view.pending["claims"]


def test_merge_makes_it_current(store, schema, site):
    merge(store, all_=True)
    view = get_entity(store, schema, site)
    assert set(view.state) == {"name", "country", "region", "status"}


def test_all_is_never_narrowed_to_one_changeset(store, schema, site):
    """`--all` is the whole graph: with --changeset it is refused, not widened (D33g)."""
    cs = store.get("entities", site).changeset_id
    with pytest.raises(WriteError, match="drop --all"):
        merge(store, all_=True, changeset_id=cs)
    assert get_entity(store, schema, site).state == {}
    merge(store, changeset_id=cs)
    assert "status" in get_entity(store, schema, site).state


def test_staged_ids_are_usable_immediately(store, schema, event, site):
    """D4: a staged claim cites a staged event; ids never change."""
    claim = add_claim(store, schema, entity_id=site, prop="it_power_mw", raw="1200",
                      from_event=event.id)
    row = store.get("claims", claim.id)
    assert row.status == "staged" and row.event_id == event.id


def test_one_changeset_per_session(store, schema, site):
    changesets = {r.changeset_id for r in store.query("SELECT * FROM claims")}
    assert len(changesets) == 1


def test_claim_records_the_source_publication_date(store, schema, site):
    """max_age counts from when the source was published, not when we merged (D18)."""
    claim = store.query("SELECT * FROM claims LIMIT 1")[0]
    assert claim.recorded_at == "2026-03-10"


# --------------------------------------------------------------- hard rules


def test_a_claim_needs_an_event(store, schema, site):
    with pytest.raises(WriteError, match="hard rule 1"):
        add_claim(store, schema, entity_id=site, prop="it_power_mw", raw="1200",
                  from_event="ev_00000000000000000000000000")


def test_unknown_property_lists_the_known_ones(store, schema, site, event):
    with pytest.raises(WriteError, match="Known:"):
        add_claim(store, schema, entity_id=site, prop="megawatts", raw="12",
                  from_event=event.id)


def test_an_edge_is_not_a_property(store, schema, site, event):
    with pytest.raises(WriteError, match="slice 2"):
        add_claim(store, schema, entity_id=site, prop="operator", raw="Crusoe",
                  from_event=event.id)


def test_derived_claims_must_show_their_working(store, schema, site, event):
    with pytest.raises(WriteError, match="--method"):
        add_claim(store, schema, entity_id=site, prop="it_power_mw", raw="1200",
                  from_event=event.id, kind="derived")


def test_guessing_is_not_a_claim_kind(store, schema, site, event):
    """D7: there is no `estimate` kind — guesses go to defer."""
    with pytest.raises(WriteError, match="unknown claim kind"):
        add_claim(store, schema, entity_id=site, prop="it_power_mw", raw="1200",
                  from_event=event.id, kind="estimate")


def test_static_property_takes_no_valid_range(store, schema, site, event):
    with pytest.raises(WriteError, match="static"):
        add_claim(store, schema, entity_id=site, prop="name", raw="X",
                  from_event=event.id, valid_from="2026-01-01")


# ------------------------------------------------------- creation warnings


def _held(store, schema, row_id):
    """Why review holds a staged row (D33b: pack hints are read at review)."""
    from analects.core.policy import decide, why_held
    verdict = decide(store, schema, store.staged(None))[row_id]
    return why_held(verdict) if verdict.action != "auto" else []


def test_thin_creation_warns_but_is_allowed(store, schema, event):
    """D13b: pack hints warn; only the six engine rules refuse.

    The warning is raised at review, not at write: at the moment of creation an
    entity is always incomplete (D33b).
    """
    result = add_entity(store, schema, type_name="data_center",
                        fields={"name": "Mystery Site"}, from_event=event.id,
                        rejected_candidates="none")
    assert result.id
    reasons = _held(store, schema, result.id)
    assert any("thin creation" in r for r in reasons), reasons
    assert any("country" in r for r in reasons)


def test_external_id_alone_satisfies_creation(store, schema, event):
    result = add_entity(store, schema, type_name="data_center",
                        fields={"name": "Known Site", "epoch_id": "ep_12"},
                        from_event=event.id, rejected_candidates="none")
    assert not any("thin creation" in r for r in _held(store, schema, result.id))


def test_unknown_field_at_creation_is_refused(store, schema, event):
    with pytest.raises(WriteError, match="no propert"):
        add_entity(store, schema, type_name="data_center",
                   fields={"name": "X", "megawatts": "9"}, from_event=event.id)


# -------------------------------------------------------- merge and reject


def test_merging_a_claim_pulls_its_event_and_entity(store, schema, site, event):
    claim = add_claim(store, schema, entity_id=site, prop="it_power_mw", raw="1200",
                      from_event=event.id)
    merge(store, [claim.id])
    assert store.get("events", event.id).status == "merged"
    assert store.get("entities", site).status == "merged"
    assert store.get("claims", claim.id).status == "merged"


def test_rejecting_an_event_takes_its_claims_with_it(store, schema, site, event):
    reject(store, event.id, why="wrong site")
    assert store.get("entities", site).status == "rejected"
    claims = store.query("SELECT * FROM claims")
    assert all(c.status == "rejected" for c in claims)


def test_rejected_rows_are_kept_not_deleted(store, schema, site, event):
    reject(store, event.id)
    assert store.get("events", event.id) is not None


def test_a_rejected_event_cannot_support_new_claims(store, schema, site, event):
    reject(store, event.id)
    with pytest.raises(WriteError, match="rejected"):
        add_claim(store, schema, entity_id=site, prop="acreage", raw="900",
                  from_event=event.id)


def test_merge_needs_a_target(store, schema, site):
    with pytest.raises(WriteError, match="an id, --changeset"):
        merge(store)


# ------------------------------------------------------------- resolve_ref


def test_name_resolves_to_an_id(store, schema, site):
    merge(store, all_=True)
    assert resolve_ref(store, schema, "crusoe abilene") == site


def test_ambiguous_name_asks_for_the_id(store, schema, site, event):
    # creating a second "Crusoe Abilene" means explicitly rejecting the first (D13g)
    add_entity(store, schema, type_name="data_center",
               fields={"name": "Crusoe Abilene", "country": "US", "region": "TX"},
               from_event=event.id, rejected_candidates=site)
    merge(store, all_=True)
    with pytest.raises(WriteError, match="ambiguous"):
        resolve_ref(store, schema, "Crusoe Abilene")


def test_unknown_name_suggests_creating_it(store, schema):
    with pytest.raises(WriteError, match="analects add entity"):
        resolve_ref(store, schema, "Nowhere DC")


# ------------------------------------------------------------- hard rule 5


def test_creating_a_known_entity_is_refused(store, schema, site, event):
    """D13g: creation runs the resolver; a match must be used or named."""
    merge(store, all_=True)
    with pytest.raises(WriteError, match="hard rule 5"):
        add_entity(store, schema, type_name="data_center",
                   fields={"name": "Crusoe Abilene Data Center", "country": "US",
                           "region": "TX"},
                   from_event=event.id, rejected_candidates="none")


def test_a_named_rejection_lets_it_through(store, schema, site, event):
    merge(store, all_=True)
    result = add_entity(store, schema, type_name="data_center",
                        fields={"name": "Crusoe Abilene", "country": "US", "region": "TX"},
                        from_event=event.id, rejected_candidates=site)
    assert result.id != site


def test_a_staged_duplicate_is_caught_too(store, schema, event):
    """Two creations in one session, before anything is merged."""
    add_entity(store, schema, type_name="data_center",
               fields={"name": "Lancium Abilene", "country": "US", "region": "TX"},
               from_event=event.id, rejected_candidates="none")
    with pytest.raises(WriteError, match="hard rule 5"):
        add_entity(store, schema, type_name="data_center",
                   fields={"name": "Lancium Abilene", "country": "US", "region": "TX"},
                   from_event=event.id, rejected_candidates="none")


def test_a_near_miss_need_not_be_named(store, schema, event):
    add_entity(store, schema, type_name="data_center",
               fields={"name": "Abilene North", "country": "US", "region": "TX"},
               from_event=event.id, rejected_candidates="none")
    merge(store, all_=True)
    add_entity(store, schema, type_name="data_center",
               fields={"name": "Midland South", "country": "US", "region": "TX"},
               from_event=event.id)          # no candidates strong enough to name
