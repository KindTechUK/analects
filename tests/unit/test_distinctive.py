"""Slice 15: a quote has to point at a passage.

Hard rule 6 asks whether the words are in the document. That is necessary and,
on its own, weak: "the" is in every document ever written, so a claim quoting it
passes a check that proved nothing.

The thresholds here were chosen against the corpus, not invented: the shortest
quote anywhere in the repo is 18 characters, every imported quote is at least
101, and not one of the 428 quotes the repo holds is both short and repeated.
`test_the_rule_refuses_nothing_the_repo_already_holds` is what keeps that true.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analects.core.importers import run_import
from analects.core.sources import (DISTINCTIVE_CHARS, DISTINCTIVE_OCCURRENCES,
                             SourceError, add_event, audit_sources, normalise_text,
                             occurrences, quote_locates, render_audit)
from analects.core.writes import merge

GOLDEN = Path(__file__).resolve().parents[1] / "golden"
SOURCES = GOLDEN / "sources"
MORTENSON = SOURCES / "mortenson" / "abilene-data-center-development.txt"

PAGE = ("The Abilene campus will reach 421 MW. The site is in Texas. "
        "The operator is Crusoe. The tenant is Oracle. The build is under way.")


def event(store, schema, quote, text=PAGE, locator="p.1"):
    return add_event(store, schema.source_types, url="https://x.test/page",
                     source_type="reporting", locator=locator, quote=quote,
                     text=text, published_at="2026-01-10")


# --------------------------------------------------------------- the rule


def test_a_word_that_is_in_every_document_is_not_evidence(store, schema):
    with pytest.raises(SourceError, match="does not say where the value came from"):
        event(store, schema, "The")


def test_the_refusal_says_how_many_times_it_appears(store, schema):
    with pytest.raises(SourceError) as exc:
        event(store, schema, "The")
    assert f"appears {occurrences('The', PAGE)} times" in str(exc.value)
    assert "Quote the span that actually states the value" in str(exc.value)


def test_a_short_quote_that_pinpoints_is_good_evidence(store, schema):
    """"421 MW" is six characters and it is exactly the right quote."""
    ev, _, _ = event(store, schema, "421 MW")
    assert ev.quote_verified
    assert quote_locates("421 MW", PAGE) == (True, 1)
    # a quote that is not there at all locates nothing, however long
    assert quote_locates("purchasing ten units of the largest invented machine", PAGE) == (False, 0)


def test_a_name_mentioned_twice_still_narrows_to_two_places(store, schema):
    """The headroom is deliberate: the bar is "nearly pinpoints", not "unique"."""
    text = PAGE + " Crusoe declined to comment."
    ev, _, _ = event(store, schema, "Crusoe", text=text)
    assert ev.quote_verified
    assert occurrences("Crusoe", text) == DISTINCTIVE_OCCURRENCES


def test_a_third_appearance_tips_it_over(store, schema):
    text = PAGE + " Crusoe declined to comment. Crusoe said nothing further."
    with pytest.raises(SourceError, match="appears 3 times"):
        event(store, schema, "Crusoe", text=text)


def test_length_buys_you_repetition(store, schema):
    """A long quote may repeat: it is still the source's own sentence, and the
    locator says which occurrence. Only SHORT quotes have to be distinctive."""
    long_line = "The Abilene campus will reach 421 MW in the first phase."
    text = long_line + " Filler. " + long_line
    assert len(normalise_text(long_line)) >= DISTINCTIVE_CHARS
    ev, _, _ = event(store, schema, long_line, text=text)
    assert ev.quote_verified


def test_hard_rule_6_runs_first(store, schema):
    """A quote that is not there at all is "not found", not "does not locate"."""
    with pytest.raises(SourceError, match="quote not found"):
        event(store, schema, "the campus will reach 900 MW")


def test_the_rule_does_not_apply_when_there_is_no_text(store, schema):
    """Nothing to count against. The event is stored unverified, as before."""
    ev, _, warnings = add_event(
        store, schema.source_types, url="https://x.test/unchecked",
        source_type="reporting", locator="p.1", quote="the")
    assert not ev.quote_verified
    assert any("not verified" in w for w in warnings)


# ------------------------------------------------- against the real sources


@pytest.mark.parametrize("quote,refused", [
    ("the", True),
    ("data center", True),
    ("Abilene", True),
    ("MW", True),
    ("1 GW", True),
    ("Mortenson", True),
    ("in coordination with AEP", False),
    ("power delivery EPC contractor", False),
    ("a 12.5-acre, 1 GW, 345 kV greenfield substation", False),
])
def test_against_the_page_that_motivated_this(quote, refused):
    """The Mortenson page: 1,800 characters of menu before a word of content,
    which is why a bare word from it locates nothing (D39b, D42)."""
    page = MORTENSON.read_text()
    locates, _ = quote_locates(quote, page)
    assert locates is not refused, f"{quote!r} {occurrences(quote, page)}x"


def test_the_rule_refuses_nothing_the_repo_already_holds(store, schema):
    """The regression that matters. Every quote in every captured source, and
    every quote written by hand into a golden session, must still pass.

    If a future change to the thresholds breaks a real quote, this says so
    before it reaches anybody's graph.
    """
    for name, path, published in [
            ("companies-house", "companies-house/basic-subset.csv", "2026-09-01"),
            ("neso-tec", "neso/tec-apatura.json", "2026-09-22"),
            ("epoch-data-centers", "epoch", "2026-09-21"),
            ("hansard", "hansard/data-centres-spoken.json", "2026-09-22"),
            ("parliament-votes", "commonsvotes-api/division-2417.json", "2026-09-22"),
            ("parliament-member", "members-api/4030.json", "2026-09-21"),
            ("parliament-interests", "interests-api/4030-interests.json", "2026-09-21")]:
        run_import(store, schema, name, str(SOURCES / path), published_at=published)
    merge(store, all_=True, policy="auto")

    audits = audit_sources(store)
    vague = [(a.source.url, e.quote[:60], n) for a in audits for e, n in a.vague]
    assert vague == [], f"the rule would have refused real quotes: {vague}"
    assert sum(a.events for a in audits) > 250, "the corpus should be substantial"


def test_every_hand_written_golden_quote_still_passes():
    """The golden sessions are the human-written half of the corpus.

    Ops marked `expect_error` are excluded: those are the sessions deliberately
    demonstrating a refusal, and slice 15's own golden is full of them.
    """
    offenders = []
    for session in sorted(GOLDEN.glob("*.json")):
        body = json.loads(session.read_text())
        docs = {n: ((GOLDEN / d["file"]).read_text() if isinstance(d, dict) else d)
                for n, d in (body.get("documents") or {}).items()}

        def check(quote, text, where):
            if not quote or not text:
                return
            # a quote that is absent is a refusal the session demonstrates (hard
            # rule 6); this asks only whether a quote that IS there is too vague
            if occurrences(quote, text) and quote_locates(quote, text)[0] is False:
                offenders.append((where, quote, occurrences(quote, text)))

        for key in ("ops", "then"):
            for op in body.get(key) or []:
                if op.get("expect_error"):
                    continue
                check(op.get("quote"), docs.get(op.get("document")) or op.get("text"),
                      session.stem)
        for key in ("read", "read_after"):
            for op in body.get(key) or []:
                doc = ((GOLDEN / op["file"]).read_text() if op.get("file")
                       else docs.get(op.get("document")))
                for mention in op.get("mentions") or []:
                    check(mention.get("quote"), doc, session.stem)
    assert offenders == [], offenders


# ---------------------------------------------------------------- the audit


def test_the_audit_finds_a_vague_quote_written_before_the_rule(store, schema):
    ev, _, _ = event(store, schema, "421 MW")
    store.db.execute("UPDATE events SET quote='The' WHERE id=?", (ev.id,))
    store.commit()

    audits = audit_sources(store)
    assert [n for a in audits for _, n in a.vague] == [occurrences("The", PAGE)]
    text = render_audit(audits)
    assert "DOES NOT LOCATE" in text and "appears 5 times" in text


def test_a_clean_graph_says_both_things(store, schema):
    event(store, schema, "421 MW")
    text = render_audit(audit_sources(store))
    assert "points at a passage" in text
    assert "DOES NOT LOCATE" not in text


def test_a_vague_quote_is_not_counted_as_unproducible(store, schema):
    """Two different faults, reported separately: the archive HAS these words."""
    ev, _, _ = event(store, schema, "421 MW")
    store.db.execute("UPDATE events SET quote='The' WHERE id=?", (ev.id,))
    store.commit()
    audits = audit_sources(store)
    assert not any(a.unsupported for a in audits)
    assert any(a.vague for a in audits)


def test_the_audit_can_be_scoped_to_one_source(store, schema):
    event(store, schema, "421 MW")
    add_event(store, schema.source_types, url="https://other.test/x",
              source_type="reporting", locator="p.1",
              quote="a different document entirely",
              text="This is a different document entirely.")
    assert len(audit_sources(store)) == 2
    assert len(audit_sources(store, "https://x.test/page")) == 1
    with pytest.raises(SourceError, match="no source stored"):
        audit_sources(store, "https://nobody.test/nothing")


# ------------------------------------------------- the surfaces must agree


def test_check_refuses_what_a_write_would_refuse(store, schema):
    """Found by the slice-15 sweep, not by a test: `analects check` verified the quote
    with `verify_quote` alone, so it returned `corroborates` for a quote that
    `add event` then refused. A triage that hands back ops the write rejects is
    worse than no triage.
    """
    from analects.core.check import check

    page = MORTENSON.read_text()
    url = "https://www.mortenson.com/projects/abilene-data-center-development"
    run_import(store, schema, "epoch-data-centers", str(SOURCES / "epoch"),
               published_at="2026-09-21")
    merge(store, all_=True, policy="auto")

    def triage(quote):
        result = check(store, schema, text=page, url=url,
                       source_type="management_statement",
                       published_at="2026-09-22", mentions=[
                           {"entity_text": "OpenAI Stargate Abilene",
                            "type": "data_center", "property": "locality",
                            "value": "Abilene", "locator": "Project Overview",
                            "quote": quote}])
        return result.items[0]

    vague = triage("Abilene")
    assert vague.verdict == "refused"
    assert "appears 11 times" in vague.detail

    good = triage("hyperscale AI data center campus in Abilene, Texas since 2022")
    assert good.verdict != "refused", good.detail
