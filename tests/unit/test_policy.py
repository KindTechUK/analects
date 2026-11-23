"""Slice 6: which staged rows land on their own, and which wait (D5, D33)."""

from __future__ import annotations

from analects.core.config import Config, DEFAULT_CONFIG
from analects.core.policy import (ALWAYS_CONFIRM, WAITING_ON_ENTITY, decide, held_reasons,
                            policy_for, why_held)
from analects.core.relations import add_relation
from analects.core.sources import add_event
from analects.core.writes import add_claim, add_entity, merge

DOC = ("Crusoe's filing records that the Abilene campus will reach 200 MW in 2026 "
       "and that it is under construction.")


def confirm_cfg(**over):
    return Config({**DEFAULT_CONFIG, "write_policy": "confirm", **over})


def auto_cfg():
    return Config({**DEFAULT_CONFIG, "write_policy": "auto"})


def event(store, schema, quote=None, text=DOC, published="2026-02-01"):
    ev, _, _ = add_event(store, schema.source_types, url=f"https://s.test/{quote}",
                         source_type="primary_filing", locator="p.4",
                         quote=quote or "the Abilene campus will reach 200 MW in 2026",
                         text=text, published_at=published)
    return ev.id


def site(store, schema, cfg, name="Abilene", **fields):
    e = event(store, schema, f"{name} is under construction",
              text=f"{name} is under construction.")
    entity = add_entity(store, schema, type_name="data_center",
                        fields={"name": name, "country": "US", "region": "TX",
                                "status": "construction", **fields},
                        from_event=e, rejected_candidates="none").id
    merge(store, all_=True, schema=schema, policy="auto")
    return entity


def verdicts(store, schema, cfg, **kw):
    return decide(store, schema, store.staged(None), cfg, **kw)


# ------------------------------------------------------------ the policy itself


def test_confirm_lets_evidence_land_and_holds_judgements():
    cfg = confirm_cfg()
    assert policy_for("event", cfg) == "auto"
    assert policy_for("claim", cfg) == "auto"
    assert policy_for("entity", cfg) == "confirm"
    assert policy_for("truth", cfg) == "confirm"


def test_auto_means_auto():
    cfg = auto_cfg()
    for op in ("event", "claim", "entity", "truth", "closure"):
        assert policy_for(op, cfg) == "auto", op


def test_a_per_operation_rule_wins():
    cfg = confirm_cfg(policy={"event": "confirm", "entity": "auto"})
    assert policy_for("event", cfg) == "confirm"
    assert policy_for("entity", cfg) == "auto"


def test_an_entity_merge_is_beyond_any_setting():
    """D5: two things no setting overrides."""
    for op in ALWAYS_CONFIRM:
        assert policy_for(op, auto_cfg()) == "confirm"
        assert policy_for(op, confirm_cfg(policy={op: "auto"})) == "confirm"


# -------------------------------------------------------------- escalations


def test_a_claim_that_disagrees_waits(store, schema):
    cfg = confirm_cfg()
    entity = site(store, schema, cfg)
    add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw="260",
              from_event=event(store, schema, "now drawing 260 MW",
                               "It is now drawing 260 MW."))
    v = verdicts(store, schema, cfg)
    held = [x for x in v.values() if x.action != "auto" and x.table == "claims"]
    assert not held, "nothing to disagree with yet"

    add_claim(store, schema, entity_id=entity, prop="status", raw="operational",
              from_event=event(store, schema, "it is operational now",
                               "It is operational now."))
    v = verdicts(store, schema, cfg)
    reasons = [r for x in v.values() for r in x.reasons if "disagrees" in r]
    assert any("status is construction" in r for r in reasons), reasons


def test_a_claim_that_agrees_lands(store, schema):
    cfg = confirm_cfg()
    entity = site(store, schema, cfg)
    result = add_claim(store, schema, entity_id=entity, prop="status",
                       raw="construction",
                       from_event=event(store, schema, "still under construction",
                                        "Still under construction."))
    v = verdicts(store, schema, cfg)[result.id]
    assert v.action == "auto"
    assert "corroborates" in v.diff


def test_a_rumour_or_projection_never_needs_permission(store, schema):
    """Neither can displace a stated value (D7), so neither changes a belief."""
    cfg = confirm_cfg()
    entity = site(store, schema, cfg)
    for kind in ("rumoured", "projection"):
        result = add_claim(store, schema, entity_id=entity, prop="status",
                           raw="operational", kind=kind,
                           from_event=event(store, schema, f"{kind} operational",
                                            f"Reportedly {kind} operational."),
                           valid_from="2026-09-01")
        v = verdicts(store, schema, cfg)[result.id]
        assert v.action == "auto", (kind, v.reasons)
        assert "current stays construction" in v.diff


def test_an_unchecked_quote_waits(store, schema):
    cfg = confirm_cfg()
    ev, _, _ = add_event(store, schema.source_types, url="https://x.test/a",
                         source_type="reporting", locator="p.1",
                         quote="something nobody checked")
    v = verdicts(store, schema, cfg)[ev.id]
    assert v.action == "confirm"
    assert "never checked" in v.reasons[0]


def test_escalations_never_override_auto(store, schema):
    """D5: under `auto`, only a fuzzy match and an entity merge still wait."""
    entity = site(store, schema, auto_cfg())
    add_claim(store, schema, entity_id=entity, prop="status", raw="operational",
              from_event=event(store, schema, "it is operational",
                               "It is operational."))
    add_event(store, schema.source_types, url="https://x.test/b",
              source_type="reporting", locator="p.1", quote="unchecked")
    v = verdicts(store, schema, auto_cfg())
    assert all(x.action == "auto" for x in v.values()), held_reasons(v)


# ------------------------------------------- a claim cannot outrun its entity


def test_a_claim_waits_for_the_entity_it_describes(store, schema):
    """D33d: a merged claim hanging off an unmerged entity is not a graph."""
    cfg = confirm_cfg()
    e = event(store, schema)
    entity = add_entity(store, schema, type_name="data_center",
                        fields={"name": "New Site", "country": "US"},
                        from_event=e, rejected_candidates="none").id
    v = verdicts(store, schema, cfg)
    assert v[entity].action == "confirm"
    claims = [x for x in v.values() if x.table == "claims"]
    assert claims and all(x.reasons == [WAITING_ON_ENTITY] for x in claims)


def test_confirming_the_entity_brings_its_claims(store, schema):
    cfg = confirm_cfg()
    e = event(store, schema)
    entity = add_entity(store, schema, type_name="data_center",
                        fields={"name": "New Site", "country": "US"},
                        from_event=e, rejected_candidates="none").id
    merge(store, all_=True, schema=schema, cfg=cfg)
    assert store.get("entities", entity).status == "staged"
    assert store.query("SELECT * FROM claims WHERE status='merged'") == []

    merge(store, [entity], schema=schema, cfg=cfg)
    assert store.get("entities", entity).status == "merged"
    assert len(store.query("SELECT * FROM claims WHERE status='merged'")) == 2


def test_confirm_accepts_a_whole_kind_at_once(store, schema):
    """D33d: how a person accepts eighty new sites without naming eighty ids."""
    cfg = confirm_cfg()
    for n, name in enumerate(["Abilene", "Denton", "Midlothian"]):
        add_entity(store, schema, type_name="data_center",
                   fields={"name": name, "country": "US", "region": f"T{n}"},
                   from_event=event(store, schema, f"{name} exists", f"{name} exists."),
                   rejected_candidates="none")
    counts = merge(store, all_=True, schema=schema, cfg=cfg, confirm=["entity"])
    assert counts.get("entities") == 3
    assert "held for review" not in counts
    assert not store.query("SELECT * FROM claims WHERE status='staged'")


# ---------------------------------------------------- pack hints, at review


def test_pack_hints_are_read_at_review_not_at_write(store, schema):
    """D33b: at the moment of creation an entity is always incomplete."""
    cfg = confirm_cfg()
    result = add_entity(store, schema, type_name="data_center",
                        fields={"name": "Mystery"}, from_event=event(store, schema),
                        rejected_candidates="none")
    assert result.warnings == []
    reasons = why_held(verdicts(store, schema, cfg)[result.id])
    assert any("thin creation" in r for r in reasons)
    assert any("required propert" in r for r in reasons)


def test_a_field_written_later_in_the_changeset_counts(store, schema):
    """The whole point: the operator arrives three writes after the entity."""
    cfg = confirm_cfg()
    e = event(store, schema)
    org = add_entity(store, schema, type_name="organisation",
                     fields={"name": "Crusoe", "type": "company"},
                     from_event=e, rejected_candidates="none").id
    entity = add_entity(store, schema, type_name="data_center",
                        fields={"name": "Abilene", "country": "US"},
                        from_event=e, rejected_candidates="none").id
    before = why_held(verdicts(store, schema, cfg)[entity])
    assert any("thin creation" in r for r in before)

    add_relation(store, schema, subject=entity, edge="operator", object_=org,
                 from_event=e)
    after = why_held(verdicts(store, schema, cfg)[entity])
    assert not any("thin creation" in r for r in after), after


def test_a_typo_in_the_escalate_block_is_visible(store, schema):
    """A misspelt escalation would otherwise silently do nothing."""
    from analects.core.policy import unknown_escalations
    assert unknown_escalations(confirm_cfg()) == []
    bad = confirm_cfg(escalate={"contradicts_current": True, "contradicts": True})
    assert unknown_escalations(bad) == ["contradicts"]


def test_held_reasons_counts_them(store, schema):
    cfg = confirm_cfg()
    for name in ("One", "Two"):
        add_entity(store, schema, type_name="data_center",
                   fields={"name": name, "country": "US", "region": "TX",
                           "status": "construction", "epoch_id": f"ep_{name}"},
                   from_event=event(store, schema, f"{name} exists", f"{name} exists."),
                   rejected_candidates="none")
    counts = held_reasons(verdicts(store, schema, cfg))
    assert counts["your policy confirms every entity"] == 2
