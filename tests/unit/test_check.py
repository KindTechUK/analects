"""Slice 7: `analects check` — a document in, triaged ops out, nothing written (D16, D34)."""

from __future__ import annotations

from analects.core.check import CheckError, check, load_mentions, render_check
from analects.core.config import Config, DEFAULT_CONFIG
from analects.core.ops import run_ops
from analects.core.sources import add_event
from analects.core.writes import add_claim, add_entity, merge

DOC = ("Crusoe said the Abilene campus will reach 200 MW in 2026. "
       "It is under construction, and Crusoe operates it. "
       "A second phase is expected to bring the site to eight buildings.")
URL = "https://crusoe.test/abilene"


def cfg():
    return Config({**DEFAULT_CONFIG, "write_policy": "auto"})


def mention(**over):
    base = {"entity_text": "Abilene", "type": "data_center",
            "property": "it_power_mw", "value": "200",
            "quote": "the Abilene campus will reach 200 MW in 2026",
            "locator": "¶1"}
    base.update(over)
    return base


def run(store, schema, *mentions, text=DOC, url=URL, **kw):
    return check(store, schema, text=text, url=url, source_type="press_release",
                 mentions=list(mentions), cfg=cfg(), **kw)


def seed(store, schema, **fields):
    ev, _, _ = add_event(store, schema.source_types, url="https://epoch.test/x",
                         source_type="aggregator", locator="row 1",
                         quote="Abilene exists", text="Abilene exists.",
                         published_at="2026-01-01")
    entity = add_entity(store, schema, type_name="data_center",
                        fields={"name": "Abilene", "country": "US", "region": "TX",
                                **fields},
                        from_event=ev.id, rejected_candidates="none").id
    merge(store, all_=True, policy="auto")
    return entity


def verdicts(result):
    return [i.verdict for i in result.items]


# ------------------------------------------------------- hard rule 6 first


def test_a_quote_that_is_not_in_the_document_is_refused(store, schema):
    result = run(store, schema, mention(quote="Crusoe confirmed a cost of $12bn"))
    assert verdicts(result) == ["refused"]
    assert "not in the document" in result.items[0].detail
    assert result.ops == []


def test_the_quote_is_checked_before_anything_else(store, schema):
    """A hallucinated quote about an unknown property is refused for the quote."""
    result = run(store, schema, mention(quote="invented", property="nonsense"))
    assert "not in the document" in result.items[0].detail


def test_a_value_that_does_not_parse_is_refused(store, schema):
    result = run(store, schema, mention(property="cooling_type", value="hyperbolic"))
    assert verdicts(result) == ["refused"]
    assert "not a value of cooling_type" in result.items[0].detail


def test_an_unknown_property_names_the_known_ones(store, schema):
    result = run(store, schema, mention(property="wingspan"))
    assert "has no property 'wingspan'" in result.items[0].detail
    assert "it_power_mw" in result.items[0].detail


def test_an_unknown_field_in_the_mention_is_refused(store, schema):
    result = run(store, schema, mention(colour="blue"))
    assert "unknown field(s) colour" in result.items[0].detail


def test_edge_is_not_a_property_and_not_both(store, schema):
    """The brief's shape once read `"property": "… OR edge"`, and researchers wrote
    `"property": "edge"`."""
    result = run(store, schema, mention(property="edge", value="Kilbrae"))
    assert "\"edge\" is not a property" in result.items[0].detail
    result = run(store, schema, mention(edge="developer"))
    assert result.items[0].detail.endswith("not both")


def test_a_mention_without_a_locator_is_refused(store, schema):
    result = run(store, schema, mention(locator=""))
    assert result.items[0].detail.endswith("no locator")


# ------------------------------------------------------------- resolution


def test_an_exact_match_is_used(store, schema):
    entity = seed(store, schema)
    result = run(store, schema, mention())
    assert result.items[0].entity_id == entity


def test_a_close_call_is_never_decided_here(store, schema):
    seed(store, schema)
    result = run(store, schema, mention(entity_text="Abilene North"))
    assert verdicts(result) == ["unmatchable"]
    assert "a person decides" in result.items[0].detail
    assert result.items[0].candidates
    assert result.ops == []


def test_a_name_nothing_matches_becomes_an_entity_op(store, schema):
    result = run(store, schema, mention(entity_text="Wholly New Site"))
    assert verdicts(result) == ["new"]
    ops = result.ops
    assert [o["op"] for o in ops] == ["event", "entity", "claim"]
    assert ops[1]["fields"] == {"name": "Wholly New Site"}
    assert ops[2]["entity"] == ops[1]["as"]


def test_one_new_entity_is_created_once_however_often_it_is_named(store, schema):
    result = run(store, schema,
                 mention(entity_text="Wholly New Site"),
                 mention(entity_text="Wholly New Site", property="status",
                         value="construction", quote="It is under construction"))
    assert [o["op"] for o in result.ops].count("entity") == 1


# -------------------------------------------------------------------- diff


def test_a_different_value_is_stale(store, schema):
    seed(store, schema, it_power_mw="421")
    result = run(store, schema, mention())
    assert verdicts(result) == ["stale"]
    assert "we hold it_power_mw = 421 MW" in result.items[0].detail


def test_a_property_we_hold_nothing_for_is_missing(store, schema):
    seed(store, schema)
    result = run(store, schema, mention())
    assert verdicts(result) == ["missing"]


def test_the_same_value_from_a_new_source_corroborates(store, schema):
    seed(store, schema, it_power_mw="200")
    result = run(store, schema, mention())
    assert verdicts(result) == ["corroborates"]
    assert result.ops, "a second source is worth storing"


def test_the_same_value_from_this_same_document_is_unchanged(store, schema):
    """D34c: a second quote from one page cannot raise confidence, so no op."""
    entity = seed(store, schema)
    run_ops(store, schema, [
        {"op": "event", "as": "$e", "source": URL, "type": "press_release",
         "locator": "¶1", "quote": "the Abilene campus will reach 200 MW in 2026",
         "text": DOC},
        {"op": "claim", "entity": entity, "property": "it_power_mw", "value": "200",
         "from": "$e"}])
    merge(store, all_=True, policy="auto")
    result = run(store, schema, mention(locator="¶7"))
    assert verdicts(result) == ["unchanged"]
    assert result.ops == []


def test_a_dated_mention_is_checked_against_that_date(store, schema):
    """D34d: a claim about 2024 is not "missing" because it ended since."""
    entity = seed(store, schema)
    ev, _, _ = add_event(store, schema.source_types, url="https://epoch.test/y",
                         source_type="aggregator", locator="row 9",
                         quote="it ran at 200 MW through 2025",
                         text="It ran at 200 MW through 2025.",
                         published_at="2026-01-01")
    add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw="200",
              from_event=ev.id, valid_from="2025-01-01", valid_to="2025-12-31")
    merge(store, all_=True, policy="auto")

    # asked about today, we hold nothing: that range has ended
    assert verdicts(run(store, schema, mention())) == ["missing"]
    # asked about 2025, we hold exactly this
    dated = run(store, schema, mention(valid_from="2025-06-01"))
    assert verdicts(dated) == ["corroborates"]
    assert "as of 2025-06-01" in dated.items[0].detail


def test_a_second_document_from_one_publisher_changes_nothing(store, schema):
    """D34c: independence is by domain, so another page of the same site
    cannot raise confidence by a single point."""
    entity = seed(store, schema)
    run_ops(store, schema, [
        {"op": "event", "as": "$e", "source": "https://crusoe.test/other-page",
         "type": "press_release", "locator": "p.1",
         "quote": "the Abilene campus will reach 200 MW in 2026", "text": DOC},
        {"op": "claim", "entity": entity, "property": "it_power_mw", "value": "200",
         "from": "$e"}])
    merge(store, all_=True, policy="auto")
    result = run(store, schema, mention())        # a DIFFERENT url, same domain
    assert verdicts(result) == ["unchanged"]
    assert "same publisher" in result.items[0].detail
    assert result.ops == []


def test_a_forecast_sits_alongside_what_we_hold(store, schema):
    """A projection never displaces a stated value (D7), so it is not a dispute."""
    seed(store, schema, it_power_mw="421")
    result = run(store, schema, mention(kind="projection", valid_from="2026-06-01"))
    assert verdicts(result) == ["alongside"]
    assert "does not displace it" in result.items[0].detail
    assert result.ops


# ---------------------------------------------------------------- relations


def test_an_edge_resolves_both_ends(store, schema):
    entity = seed(store, schema)
    ev, _, _ = add_event(store, schema.source_types, url="https://epoch.test/o",
                         source_type="aggregator", locator="row 2",
                         quote="Crusoe exists", text="Crusoe exists.")
    org = add_entity(store, schema, type_name="organisation",
                     fields={"name": "Crusoe", "type": "company"},
                     from_event=ev.id, rejected_candidates="none").id
    merge(store, all_=True, policy="auto")
    result = run(store, schema,
                 mention(edge="operator", value="Crusoe", property=None,
                         quote="Crusoe operates it"))
    relation = [o for o in result.ops if o["op"] == "relation"][0]
    assert relation["subject"] == entity and relation["object"] == org


def test_a_property_named_after_a_relation_is_read_as_that_relation(store, schema):
    """Researchers wrote `"property": "developer"`; it was refused outright, and
    the relation the quote states was lost."""
    entity = seed(store, schema)
    ev, _, _ = add_event(store, schema.source_types, url="https://epoch.test/o",
                         source_type="aggregator", locator="row 2",
                         quote="Crusoe exists", text="Crusoe exists.")
    org = add_entity(store, schema, type_name="organisation",
                     fields={"name": "Crusoe", "type": "company"},
                     from_event=ev.id, rejected_candidates="none").id
    merge(store, all_=True, policy="auto")
    result = run(store, schema,
                 mention(property="operator", value="Crusoe", quote="Crusoe operates it"))
    (relation,) = [o for o in result.ops if o["op"] == "relation"]
    assert (relation["subject"], relation["edge"], relation["object"]) == (
        entity, "operator", org)
    assert "read as the operator relation" in result.items[0].detail


def test_a_new_site_is_still_created_after_its_first_relation_stalls(store, schema):
    """A researcher's report named a new site's developer ambiguously, then
    gave the site's status: `check` crashed instead of proposing the site."""
    ev, _, _ = add_event(store, schema.source_types, url="https://epoch.test/o",
                         source_type="aggregator", locator="row 2",
                         quote="Crusoe Energy exists", text="Crusoe Energy exists.")
    add_entity(store, schema, type_name="organisation",
               fields={"name": "Crusoe Energy Holdings", "type": "company"},
               from_event=ev.id, rejected_candidates="none")
    merge(store, all_=True, policy="auto")
    result = run(store, schema,
                 mention(edge="operator", value="Crusoe", property=None,
                         quote="Crusoe operates it"),
                 mention())
    assert verdicts(result) == ["unmatchable", "new"]
    created = [o for o in result.ops if o["op"] == "entity"]
    assert [(o["type"], o["fields"]) for o in created] == [
        ("data_center", {"name": "Abilene"})]


def test_an_unresolvable_target_stops_the_relation(store, schema):
    seed(store, schema)
    ev, _, _ = add_event(store, schema.source_types, url="https://epoch.test/o",
                         source_type="aggregator", locator="row 2",
                         quote="Crusoe Energy exists", text="Crusoe Energy exists.")
    add_entity(store, schema, type_name="organisation",
               fields={"name": "Crusoe Energy Holdings", "type": "company"},
               from_event=ev.id, rejected_candidates="none")
    merge(store, all_=True, policy="auto")
    result = run(store, schema,
                 mention(edge="operator", value="Crusoe", property=None,
                         quote="Crusoe operates it"))
    assert verdicts(result) == ["unmatchable"]
    assert result.items[0].detail.startswith("the operator")


# --------------------------------------------------------------------- ops


def test_one_event_per_quote_however_many_claims_cite_it(store, schema):
    seed(store, schema)
    quote = "It is under construction, and Crusoe operates it"
    result = run(store, schema,
                 mention(property="status", value="construction", quote=quote),
                 mention(property="it_power_mw", value="200", quote=quote))
    assert [o["op"] for o in result.ops].count("event") == 1


def test_only_the_first_event_carries_the_document(store, schema):
    """`add_event` snapshots it once; the rest read it back (D31c)."""
    seed(store, schema)
    result = run(store, schema,
                 mention(property="status", value="construction",
                         quote="It is under construction"),
                 mention(locator="¶2"))
    events = [o for o in result.ops if o["op"] == "event"]
    assert len(events) == 2
    assert "text" in events[0] and "text" not in events[1]


def test_the_ops_actually_stage(store, schema):
    seed(store, schema, it_power_mw="421")
    result = run(store, schema, mention())
    run_ops(store, schema, result.ops)
    merge(store, all_=True, policy="auto")
    rows = store.query("SELECT * FROM claims WHERE property='it_power_mw' "
                       "AND status='merged'")
    assert len(rows) == 2


def test_check_writes_nothing(store, schema):
    before = {t: len(store.query(f"SELECT * FROM {t}"))
              for t in ("sources", "events", "entities", "claims", "changesets")}
    run(store, schema, mention(), mention(entity_text="Wholly New Site"),
        mention(quote="invented"))
    after = {t: len(store.query(f"SELECT * FROM {t}")) for t in before}
    assert after == before


# ------------------------------------------------------------ the whole call


def test_an_unknown_source_type_is_a_whole_call_error(store, schema):
    try:
        check(store, schema, text=DOC, url=URL, source_type="hearsay",
              mentions=[mention()], cfg=cfg())
    except CheckError as exc:
        assert "unknown source type" in str(exc)
    else:
        raise AssertionError("expected a CheckError")


def test_an_empty_document_is_a_whole_call_error(store, schema):
    try:
        run(store, schema, mention(), text="   ")
    except CheckError as exc:
        assert "document is empty" in str(exc)
    else:
        raise AssertionError("expected a CheckError")


def test_load_mentions_takes_either_shape(tmp_path):
    import json
    bare, wrapped = tmp_path / "a.json", tmp_path / "b.json"
    bare.write_text(json.dumps([mention()]))
    wrapped.write_text(json.dumps({"mentions": [mention()]}))
    assert load_mentions(str(bare)) == load_mentions(str(wrapped))


def test_the_rendering_says_what_each_verdict_means(store, schema):
    seed(store, schema, it_power_mw="421")
    text = render_check(run(store, schema, mention(), mention(quote="invented")))
    assert "refused — not staged" in text
    assert "stale — disagrees with what we hold" in text
    assert "`analects write --ops" in text
