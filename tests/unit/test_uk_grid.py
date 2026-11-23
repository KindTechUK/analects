"""Slice 9: the GB connection queue, and two names that differ by a number.

Everything here runs against a captured real response from NESO's Transmission
Entry Capacity register, published under the Open Government Licence.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analects.core.importers import ImportFailed, run_import
from analects.core.read import get_entity
from analects.core.resolve import counters, find, veto
from analects.core.writes import resolve_ref

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "sources"
APATURA = GOLDEN / "neso" / "tec-apatura.json"
NEWARTHILL = GOLDEN / "neso" / "tec-newarthill.json"
PUBLISHED = "2026-09-22"


def run(store, schema, path=APATURA, **kw):
    kw.setdefault("published_at", PUBLISHED)
    return run_import(store, schema, "neso-tec", str(path), **kw)


def view(store, schema, entity, **kw):
    return get_entity(store, schema, resolve_ref(store, schema, entity), **kw)


def value(store, schema, entity, prop):
    state = view(store, schema, entity).state.get(prop)
    return state.current.stored.get("value") if state and state.current else None


def values(store, schema, entity, prop):
    state = view(store, schema, entity).state.get(prop)
    return {v.stored.get("value") for v in state.values} if state else set()


# ------------------------------------------------------------- the register


def test_a_row_becomes_a_connection(store, schema):
    result = run(store, schema)
    assert {o.outcome for o in result.records} == {"created"}
    assert len(result.records) == 18
    assert value(store, schema, "Craigneuk 250MW BESS", "requested_mw") == 250
    assert value(store, schema, "Craigneuk 250MW BESS", "expected_in_service") \
        == "2034-10-31"


def test_the_host_transmission_owner_is_named_in_full(store, schema):
    """`SPT` on its own is not something a reader can act on."""
    run(store, schema)
    assert value(store, schema, "Craigneuk 250MW BESS", "iso_or_utility") \
        == "SP Transmission"


def test_the_registers_own_stages_are_kept_apart(store, schema):
    """A project awaiting consents holds an agreement; one scoping does not.
    Collapsing five register values into two of ours would lose that."""
    run(store, schema)
    assert value(store, schema, "Craigneuk 250MW BESS", "status") == "queued"


def test_plant_type_is_split_into_one_claim_per_part(store, schema):
    """D36: `Demand;Energy Storage System` is a load AND a battery, and a graph
    that stored the string could not be asked which rows are loads."""
    run(store, schema)
    assert values(store, schema, "Craigneuk 250MW BESS", "plant_type") \
        == {"Demand", "Energy Storage System"}
    assert values(store, schema, "Bendsmoor BESS", "plant_type") \
        == {"Energy Storage System"}


def test_the_loads_are_the_ones_worth_looking_at(store, schema):
    """The closest the register comes to naming a data center."""
    from analects.core.brief import query
    run(store, schema)
    loads = {v.name() for v in query(store, schema, "interconnection_request",
                                     ["plant_type ~ Demand"])}
    assert loads == {"Auldhouse 200MW BESS", "Bankhead BESS", "Craigneuk 250MW BESS"}


def test_the_company_holding_the_connection_is_an_entity(store, schema):
    run(store, schema)
    assert "customer" in view(store, schema, "Craigneuk 250MW BESS").out_edges
    assert resolve_ref(store, schema, "Apatura Project 23 Ltd")


def test_the_importer_never_guesses_which_site_a_connection_serves(store, schema):
    """Nothing in the register says so, so no `for` edge is ever written."""
    run(store, schema)
    assert "for" not in view(store, schema, "Craigneuk 250MW BESS").out_edges


def test_importing_the_register_twice_changes_nothing(store, schema):
    run(store, schema)
    assert {o.outcome for o in run(store, schema).records} == {"unchanged"}


def test_a_file_that_is_not_a_datastore_response_says_so(store, schema, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text('{"hello": "world"}')
    with pytest.raises(ImportFailed, match="not a datastore_search response"):
        run(store, schema, bad)


def test_two_captures_of_the_same_register_agree(store, schema):
    """Different searches, overlapping rows: the queue id is the identity."""
    run(store, schema)
    before = len(store.query("SELECT * FROM entities"))
    run(store, schema, NEWARTHILL)
    assert len(store.query("SELECT * FROM entities")) == before + 4   # 2 rows, 2 firms


# -------------------------------------------------- a number that numbers a thing


def test_bare_numbers_are_counters_and_measurements_are_not(store, schema):
    assert counters(["Apatura Project 21 Ltd"]) == {"21"}
    assert counters(["Colossus 1"]) == {"1"}
    assert counters(["Auldhouse 200MW BESS"]) == set()
    assert counters(["Craigneuk 250MW BESS 275kV Substation"]) == set()


def test_names_numbered_differently_are_vetoed(store, schema):
    """D36b: found in both packs — Colossus 1 against Colossus 2, and four
    Apatura SPVs one character apart."""
    from analects.core.resolve import Record
    spec = schema.entity("organisation")
    a = Record(entity_id=None, names=["Apatura Project 21 Ltd"])
    b = Record(entity_id=None, names=["Apatura Project 29 Ltd"])
    assert "numbered differently" in (veto(spec, a, b) or "")


def test_a_name_with_no_number_is_not_vetoed(store, schema):
    """Only one side numbered means nothing to compare: still a close call."""
    from analects.core.resolve import Record
    spec = schema.entity("organisation")
    a = Record(entity_id=None, names=["Apatura Project 21 Ltd"])
    b = Record(entity_id=None, names=["Apatura Battery Ltd"])
    assert veto(spec, a, b) is None


def test_a_revised_capacity_does_not_split_a_project(store, schema):
    """The guard that makes the rule safe: 200MW and 250MW are the same site
    with a new number, and vetoing on those would invent a second one."""
    from analects.core.resolve import Record
    spec = schema.entity("interconnection_request")
    a = Record(entity_id=None, names=["Auldhouse 200MW BESS"])
    b = Record(entity_id=None, names=["Auldhouse 250MW BESS"])
    assert veto(spec, a, b) is None


def test_the_spvs_stay_apart_through_a_real_import(store, schema):
    run(store, schema)
    result = find(store, schema, "Apatura Project 21 Ltd", "organisation")
    assert result.candidates[0].status == "match"
    assert [w for _, _, w in result.vetoed], "the other SPVs must be vetoed, not proposed"
    assert all("numbered differently" in w for _, _, w in result.vetoed)


def test_nothing_is_deferred_that_a_number_already_settles(store, schema):
    result = run(store, schema)
    assert not [r for r in result.records if r.outcome in ("deferred", "skipped")]
