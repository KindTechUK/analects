"""Slice 17a: `analects trace` — where every value came from, and who let it in (D44b).

Built after an audit of Project Flash needed `analects history` once per property and
raw SQL, and still could not say who merged anything or why.
"""

from __future__ import annotations

import json

from typer.testing import CliRunner

from analects.cli.main import app
from analects.core.sources import add_event
from analects.core.trace import render_trace, trace
from analects.core.writes import add_claim, add_entity, merge, reject
from analects.mcp.server import handle_read

PAGE = ("FRANKLIN COUNTY, Va. (WDBJ) - A proposed AI data center near Rocky Mount has "
        "been dropped, following months of opposition to what was known internally as "
        "Project Flash. Documents showed talks of a 50- to 100-megawatt AI data center.")
TALKS = "Documents showed talks of a 50- to 100-megawatt AI data center"


def event(store, schema, quote=TALKS):
    ev, _, _ = add_event(store, schema.source_types, url="https://news.test/flash",
                         source_type="reporting", locator="para. 4", quote=quote,
                         text=PAGE, published_at="2026-08-17")
    return ev.id


def flash(store, schema):
    """The shape that motivated D44c: every creation field cites one quote."""
    e = event(store, schema)
    entity = add_entity(store, schema, type_name="data_center",
                        fields={"name": "Project Flash", "country": "US", "region": "VA",
                                "county": "Franklin County", "status": "rumoured"},
                        from_event=e, rejected_candidates="none").id
    add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw="50-100",
              from_event=e, kind="projection")
    merge(store, all_=True, schema=schema, policy="auto")
    return entity, e


def by_prop(t, prop):
    return [c for c in t["claims"] if c["property"] == prop]


# ------------------------------------------------------------------- the flag


def test_a_name_its_quote_does_not_contain_is_flagged(store, schema):
    entity, _ = flash(store, schema)
    t = trace(store, schema, entity)
    assert by_prop(t, "county")[0]["quote_lacks_value"] == "Franklin County"
    assert by_prop(t, "name")[0]["quote_lacks_value"] == "Project Flash"


def test_codes_numbers_and_enums_are_not_flagged(store, schema):
    """US and VA are codes a source spells out; 50–100 MW has units; "rumoured"
    is a judgement about the text. Flagging them would bury the real ones."""
    entity, _ = flash(store, schema)
    t = trace(store, schema, entity)
    for prop in ("country", "region", "it_power_mw", "status"):
        assert "quote_lacks_value" not in by_prop(t, prop)[0], prop


def test_a_quote_that_states_the_value_clears_the_flag(store, schema):
    entity, _ = flash(store, schema)
    e = event(store, schema, "FRANKLIN COUNTY, Va. (WDBJ) - A proposed AI data center")
    add_claim(store, schema, entity_id=entity, prop="county", raw="Franklin County",
              from_event=e)
    merge(store, all_=True, schema=schema, policy="auto")
    flags = [c.get("quote_lacks_value") for c in by_prop(trace(store, schema, entity),
                                                          "county")]
    assert flags == ["Franklin County", None]       # both generations are shown


# --------------------------------------------------------------- the trail


def test_a_rejected_claim_stays_in_the_trace_with_its_reason(store, schema):
    entity, e = flash(store, schema)
    bad = add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw="900",
                    from_event=e).id
    reject(store, bad, "900 MW is another site's power plant", actor="user",
           surface="cli")
    t = trace(store, schema, entity, "it_power_mw")
    [row] = [c for c in t["claims"] if c["claim_id"] == bad]
    assert row["status"] == "rejected"
    assert row["decisions"][0]["why"] == "900 MW is another site's power plant"
    text = render_trace(t)
    assert "rejected" in text and "by tester (user) via cli" in text
    assert "another site's power plant" in text


def test_every_claim_carries_its_evidence(store, schema):
    entity, _ = flash(store, schema)
    for c in trace(store, schema, entity)["claims"]:
        ev = c["evidence"]
        assert ev["quote"] and ev["locator"] and ev["url"] == "https://news.test/flash"
        assert ev["quote_verified"] and ev["capture_sha"]


def test_the_property_filter_narrows_to_one_property(store, schema):
    entity, _ = flash(store, schema)
    t = trace(store, schema, entity, "county")
    assert {c["property"] for c in t["claims"]} == {"county"}
    assert "incoming" not in t


def test_the_footer_says_actors_are_declared(store, schema):
    entity, _ = flash(store, schema)
    assert "declared by whoever ran the command, not verified" in render_trace(
        trace(store, schema, entity))


# -------------------------------------------------------- the surfaces agree


def test_cli_json_mcp_and_text_agree(store, schema):
    entity, _ = flash(store, schema)
    core = trace(store, schema, entity)
    cli = CliRunner().invoke(app, ["trace", entity, "--json"])
    assert cli.exit_code == 0, cli.output
    assert json.loads(cli.output) == json.loads(json.dumps(core))
    mcp = handle_read("trace", entity=entity)
    assert mcp["ok"] and mcp["text"] == render_trace(core)
    assert mcp["claims"] == json.loads(json.dumps(core["claims"]))
    text = CliRunner().invoke(app, ["trace", "Project Flash"])
    assert text.output.strip() == render_trace(core).strip()
