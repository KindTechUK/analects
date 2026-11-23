"""Slice 10: the company register, and the join it does and does not support.

Run against a 67-company subset of Companies House's free bulk product, chosen
to include twenty companies that share the Apatura group's registered office and
have nothing else to do with it — because that is the finding this slice is
about, and a fixture that left them out would prove the opposite.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from analects.core.brief import query
from analects.core.importers import ImportFailed, run_import
from analects.core.read import get_entity
from analects.core.resolve import dupes, find
from analects.core.writes import resolve_ref

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "sources"
REGISTER = GOLDEN / "companies-house" / "basic-subset.csv"
TEC = GOLDEN / "neso" / "tec-apatura.json"
INTERESTS = GOLDEN / "interests-api" / "4030-interests.json"
MEMBER = GOLDEN / "members-api" / "4030.json"


def register(store, schema, **kw):
    kw.setdefault("published_at", "2026-09-01")
    return run_import(store, schema, "companies-house", str(REGISTER), **kw)


def view(store, schema, entity, **kw):
    return get_entity(store, schema, resolve_ref(store, schema, entity), **kw)


def value(store, schema, entity, prop):
    state = view(store, schema, entity).state.get(prop)
    return state.current.stored.get("value") if state and state.current else None


def names(views):
    return {v.name() for v in views}


# ------------------------------------------------------------- the register


def test_a_row_becomes_a_company(store, schema):
    result = register(store, schema)
    assert {o.outcome for o in result.records} == {"created"}
    assert len(result.records) == 67
    assert value(store, schema, "APATURA LTD", "companies_house_id") == "13948114"
    assert value(store, schema, "APATURA LTD", "company_status") == "Active"


def test_the_register_writes_its_dates_the_other_way_round(store, schema):
    """`28/10/2024` is a date, not the 28th month of 10."""
    register(store, schema)
    assert value(store, schema, "APATURA DC PROJECT 1 LTD", "incorporated_at") \
        == "2024-10-28"


def test_a_previous_name_becomes_an_alias(store, schema):
    """A renamed company is the same company, and the register says so."""
    register(store, schema)
    result = find(store, schema, "GPC Battery Ltd", "organisation")
    assert result.candidates[0].status == "match"
    assert result.candidates[0].name == "APATURA BATTERY LTD"


def test_the_renaming_is_visible_as_a_group(store, schema):
    """Apatura Ltd was Green Power Consultants Holding Ltd. The register dated
    every rename; we inferred none of it."""
    register(store, schema)
    assert "GREEN POWER CONSULTANTS HOLDING LTD" in \
        {v.stored["value"] for v in view(store, schema, "APATURA LTD").state["aliases"].values}
    grouped = names(query(store, schema, "organisation", ["aliases ~ GPC"]))
    assert "APATURA BATTERY LTD" in grouped and len(grouped) == 6


def test_importing_the_register_twice_changes_nothing(store, schema):
    register(store, schema)
    assert {o.outcome for o in register(store, schema).records} == {"unchanged"}


def test_a_file_that_is_not_the_bulk_product_says_so(store, schema, tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("a,b,c\n1,2,3\n")
    with pytest.raises(ImportFailed, match="not a BasicCompanyData file"):
        run_import(store, schema, "companies-house", str(bad))


# --------------------------------------------------------- the false friend


def test_the_registered_office_is_shared_by_unrelated_companies(store, schema):
    """D37b: the obvious way to group SPVs is the address, and it is a trap.

    Sixty-one of these sixty-seven share one Altrincham postcode, twenty of them
    put in the subset precisely because they are nothing to do with Apatura.
    """
    register(store, schema)
    sharing = names(query(store, schema, "organisation",
                          ["registered_office ~ WA14 2DT"]))
    assert len(sharing) == 61
    assert "ABBOTTS ESTATE AGENTS LTD" in sharing        # an estate agent
    assert "APATURA BATTERY LTD" in sharing              # and a grid developer


def test_a_shared_address_never_merges_anything(store, schema):
    register(store, schema)
    assert not dupes(store, schema, "organisation")


def test_the_address_is_not_a_discriminator(store, schema):
    """It must not veto either: two records of one company may give different
    addresses, and the register itself is only current as of its snapshot."""
    assert "registered_office" not in schema.entity("organisation").identity.discriminators


# ------------------------------------------------------ what the join is for


def test_a_grid_customer_resolves_to_a_registered_company(store, schema):
    """The point of the register: a name in somebody else's document becomes a
    node with a number on it."""
    register(store, schema)
    before = len(store.query("SELECT * FROM entities WHERE type='organisation'"))
    run_import(store, schema, "neso-tec", str(TEC), published_at="2026-09-22")
    after = len(store.query("SELECT * FROM entities WHERE type='organisation'"))
    assert after == before, "every customer name already had a company"
    company = view(store, schema, "APATURA BATTERY LTD")
    held = company.in_edges["← interconnection_request.customer"]
    assert len(held.values) == 13, "every battery connection hangs off the company"


def test_a_declared_donor_and_a_company_record_are_one_node(store, schema):
    """Across packs, on two registers that have never heard of each other."""
    register(store, schema)
    run_import(store, schema, "parliament-member", str(MEMBER),
               published_at="2026-09-21")
    run_import(store, schema, "parliament-interests", str(INTERESTS),
               published_at="2026-09-21")
    donor = view(store, schema, "NEIL HUDGELL LIMITED")
    assert donor.state["companies_house_id"].current.independent_sources == 2
    assert "← interest.donor" in donor.in_edges


def test_a_company_that_only_one_source_names_is_still_created(store, schema):
    """The register is not a gate: the queue may name a company it has not got."""
    run_import(store, schema, "neso-tec", str(TEC), published_at="2026-09-22")
    assert resolve_ref(store, schema, "Apatura Battery Ltd")
