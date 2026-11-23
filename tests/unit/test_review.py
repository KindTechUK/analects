"""Slice 6: the review view — grouped by entity, with what each row would change."""

from __future__ import annotations

from analects.core.config import Config, DEFAULT_CONFIG
from analects.core.review import build_review, flag_duplicates, render_review
from analects.core.sources import add_event
from analects.core.writes import add_claim, add_entity, merge

DOC = "Crusoe's filing records that the Abilene campus will reach 200 MW in 2026."


def cfg():
    return Config({**DEFAULT_CONFIG, "write_policy": "confirm"})


def event(store, schema, quote="the Abilene campus will reach 200 MW in 2026",
          text=DOC, source="https://crusoe.test/filing"):
    ev, _, _ = add_event(store, schema.source_types, url=source,
                         source_type="primary_filing", locator="p.4", quote=quote,
                         text=text, published_at="2026-02-01")
    return ev.id


def site(store, schema, name="Abilene", merge_it=True, **fields):
    e = event(store, schema, f"{name} will reach 200 MW", f"{name} will reach 200 MW.")
    entity = add_entity(store, schema, type_name="data_center",
                        fields={"name": name, "country": "US", "region": "TX",
                                "status": "construction", "it_power_mw": "200",
                                **fields},
                        from_event=e, rejected_candidates="none").id
    if merge_it:
        merge(store, all_=True, schema=schema, policy="auto")
    return entity


def one(store, schema, **kw):
    reviews = build_review(store, schema, cfg=cfg(), **kw)
    assert len(reviews) == 1, [r.changeset_id for r in reviews]
    return reviews[0]


def test_rows_are_grouped_under_the_entity_they_concern(store, schema):
    entity = site(store, schema)
    add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw="260",
              from_event=event(store, schema, "now 260 MW", "Now 260 MW."))
    review = one(store, schema)
    assert [g.name for g in review.groups] == ["Abilene"]
    assert review.groups[0].type_name == "data_center"
    assert not review.groups[0].is_new


def test_a_claim_is_shown_against_what_we_hold(store, schema):
    entity = site(store, schema)
    result = add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw="260",
                       from_event=event(store, schema, "now 260 MW", "Now 260 MW."))
    text = render_review(store, [one(store, schema)])
    assert "it_power_mw: 200 MW → 260 MW" in text
    assert review_diff(one(store, schema), result.id) == "it_power_mw: 200 MW → 260 MW"


def review_diff(review, row_id):
    return review.verdicts[row_id].diff


def test_the_reason_a_row_waits_is_shown(store, schema):
    entity = site(store, schema)
    add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw="260",
              from_event=event(store, schema, "now 260 MW", "Now 260 MW."))
    text = render_review(store, [one(store, schema)])
    assert "← disagrees with what we hold: it_power_mw is 200 MW" in text
    assert "1 row(s) wait for you" in text


def test_evidence_is_counted_not_listed(store, schema):
    """Twelve rows of one CSV is one fact about where this came from (D33c)."""
    entity = site(store, schema)
    for n in range(6):
        add_claim(store, schema, entity_id=entity, prop="buildings", raw=str(n + 1),
                  from_event=event(store, schema, f"building {n + 1} is done",
                                   f"Building {n + 1} is done.",
                                   f"https://crusoe.test/b{n}"),
                  valid_from=f"2026-0{n + 1}-01")
    text = render_review(store, [one(store, schema)])
    assert "6 event(s) from crusoe.test" in text
    assert text.count("event  crusoe.test") == 0


def test_a_new_entitys_own_fields_are_not_listed_twice(store, schema):
    site(store, schema, merge_it=False)
    text = render_review(store, [one(store, schema)])
    assert "new data_center" in text
    assert "name=Abilene" in text
    assert text.count("claim") <= 1, text


def test_a_clean_changeset_says_so(store, schema):
    entity = site(store, schema)
    add_claim(store, schema, entity_id=entity, prop="status", raw="construction",
              from_event=event(store, schema, "still building", "Still building."))
    text = render_review(store, [one(store, schema)])
    assert "all clear" in text
    assert "nothing needs you" in text


def test_nothing_staged_says_nothing_staged(store, schema):
    assert render_review(store, build_review(store, schema, cfg=cfg())) == "nothing staged."


def test_two_sources_proposing_one_change_are_one_question(store, schema):
    """D33c: a person is asked about the change, not about each source."""
    entity = site(store, schema)
    for host in ("a", "b"):
        add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw="260",
                  from_event=event(store, schema, "it draws 260 MW",
                                   "It draws 260 MW.", f"https://{host}.test/x"))
    text = render_review(store, [one(store, schema)])
    assert text.count("it_power_mw: 200 MW → 260 MW") == 1
    assert "(2 sources say so)" in text


def test_the_diff_view_reads_merged_rows(store, schema):
    """D33c: the same shape, answering what a session already changed."""
    entity = site(store, schema)
    add_claim(store, schema, entity_id=entity, prop="it_power_mw", raw="260",
              from_event=event(store, schema, "now 260 MW", "Now 260 MW."))
    merge(store, all_=True, schema=schema, policy="auto")
    reviews = build_review(store, schema, cfg=cfg(), merged=True)
    text = render_review(store, reviews, merged=True)
    assert "Abilene" in text
    assert "wait for you" not in text


def test_a_second_new_entity_that_looks_like_the_first_is_flagged(store, schema):
    """D33c: creation ran the resolver, but the twin appeared after it (D31g)."""
    e = event(store, schema, "Crusoe Abilene and Crusoe Denton both appear",
              "Crusoe Abilene and Crusoe Denton both appear.")
    first = add_entity(store, schema, type_name="data_center",
                       fields={"name": "Crusoe Abilene", "country": "US",
                               "region": "TX", "locality": "Abilene"},
                       from_event=e, rejected_candidates="none").id
    # the agent says this is a different site; review still puts the pair to a
    # person, because the resolver only saw the twin after the first was written
    add_entity(store, schema, type_name="data_center",
               fields={"name": "Crusoe Abilene 2", "country": "US",
                       "region": "TX", "locality": "Abilene"},
               from_event=e, rejected_candidates=first)
    review = one(store, schema)
    flag_duplicates(store, schema, review)
    flagged = [g for g in review.groups if g.duplicates]
    assert flagged, [g.name for g in review.groups]
    assert "may already be" in render_review(store, [review])
