"""Slice 14: the archive has to be able to produce the words it quotes.

Found by probing, not by a test. Two NESO queries hit one API endpoint, so both
were readings of one source — and `upsert_source` kept only the first, verified
the second's quotes against text it then discarded, and left two events quoting
words that were nowhere in the archive. `analects audit` is the check that would have
caught it, and captures are the fix.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from analects.core.importers import run_import
from analects.core.sources import (SourceError, add_event, audit_sources, capture_text,
                             captures, render_audit, store_capture, text_sha)
from analects.core.writes import merge

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "sources"
NESO = GOLDEN / "neso"

FIRST = "The Abilene campus will reach 200 MW in 2026. Crusoe operates it."
SECOND = ("The Abilene campus will reach 200 MW in 2026. Crusoe operates it. "
          "Oracle became a tenant in March.")
URL = "https://sec.gov/edgar/example-10k"


def event(store, schema, quote, text=None, locator="p.1", url=URL):
    return add_event(store, schema.source_types, url=url,
                     source_type="primary_filing", locator=locator, quote=quote,
                     text=text, published_at="2026-01-10")


# ------------------------------------------------------------ the bug itself


def test_a_second_reading_is_kept_not_discarded(store, schema):
    """The defect in one test. Before captures, the second text was verified
    against and then thrown away, because the URL already had a snapshot."""
    event(store, schema, "Crusoe operates it", text=FIRST)
    ev, _, warnings = event(store, schema, "Oracle became a tenant",
                            text=SECOND, locator="p.2")
    assert len(captures(store, ev.source_id)) == 2
    assert "Oracle became a tenant" in capture_text(store, ev.source_id,
                                                    ev.get("capture_sha"))
    assert any("already had 1 different capture" in w for w in warnings)


def test_an_event_remembers_which_reading_it_was_checked_against(store, schema):
    first, _, _ = event(store, schema, "Crusoe operates it", text=FIRST)
    second, _, _ = event(store, schema, "Oracle became a tenant", text=SECOND,
                         locator="p.2")
    assert first.get("capture_sha") == text_sha(FIRST)
    assert second.get("capture_sha") == text_sha(SECOND)
    assert first.get("capture_sha") != second.get("capture_sha")


def test_the_same_text_twice_is_one_capture(store, schema):
    ev, _, warnings = event(store, schema, "Crusoe operates it", text=FIRST)
    again, _, more = event(store, schema, "will reach 200 MW", text=FIRST,
                           locator="p.3")
    assert len(captures(store, ev.source_id)) == 1
    assert not [w for w in more if "different capture" in w]


def test_a_quote_from_an_older_reading_still_verifies(store, schema):
    """A page that changed does not invalidate a quote taken before it changed."""
    changed = "The Abilene campus is now 300 MW. Crusoe operates it."
    event(store, schema, "will reach 200 MW", text=FIRST)
    event(store, schema, "is now 300 MW", text=changed, locator="p.2")
    # no text this time: the engine finds the reading that holds these words
    ev, _, _ = event(store, schema, "will reach 200 MW", locator="p.4")
    assert ev.quote_verified
    assert ev.get("capture_sha") == text_sha(FIRST)


def test_hard_rule_6_still_bites_across_every_capture(store, schema):
    event(store, schema, "Crusoe operates it", text=FIRST)
    event(store, schema, "Oracle became a tenant", text=SECOND, locator="p.2")
    with pytest.raises(SourceError, match="quote not found"):
        event(store, schema, "Lancium became a tenant", locator="p.9")


# ------------------------------------------------------------- the real case


def test_the_two_neso_queries_are_both_producible(store, schema):
    """The instance that started the slice: two queries, one endpoint."""
    for name in ("tec-apatura.json", "tec-newarthill.json"):
        run_import(store, schema, "neso-tec", str(NESO / name),
                   published_at="2026-09-22")
    merge(store, all_=True, policy="auto")
    audits = audit_sources(store)
    neso = [a for a in audits if "neso.energy" in a.source.url]
    assert len(neso) == 1, "both queries are readings of one register"
    assert len(neso[0].captures) == 2
    assert neso[0].unsupported == [], "every quote is in a capture we hold"


# ----------------------------------------------------------------- the audit


def test_an_archive_that_cannot_produce_a_quote_is_reported(store, schema):
    """A database written before captures: one snapshot, and an event whose
    quote is only in a reading that was thrown away."""
    ev, _, _ = event(store, schema, "Crusoe operates it", text=FIRST)
    # forge the legacy shape: drop the captures, leave only the first snapshot,
    # and point the event at words that reading does not contain
    store.db.execute("DELETE FROM captures")
    store.db.execute("UPDATE events SET quote=?, capture_sha=NULL WHERE id=?",
                     ("Oracle became a tenant", ev.id))
    store.commit()

    audits = audit_sources(store)
    bad = [a for a in audits if a.unsupported]
    assert len(bad) == 1 and len(bad[0].unsupported) == 1
    text = render_audit(audits)
    assert "CANNOT BE PRODUCED" in text
    assert "Oracle became a tenant" in text


def test_a_clean_graph_says_so(store, schema):
    event(store, schema, "Crusoe operates it", text=FIRST)
    assert "every quote is still present" in render_audit(audit_sources(store))


def test_the_audit_counts_what_it_checked(store, schema):
    event(store, schema, "Crusoe operates it", text=FIRST)
    event(store, schema, "will reach 200 MW", text=FIRST, locator="p.2")
    audits = audit_sources(store)
    assert sum(a.events for a in audits) == 2
    assert "2 events" in render_audit(audits)


def test_an_unverified_event_is_reported_separately_not_as_a_failure(store, schema):
    """No text was ever supplied, so there is nothing to re-check. That is a
    known weakness, already priced in by scoring — not a broken archive."""
    ev, _, _ = event(store, schema, "something nobody checked", url="https://x.test/a")
    assert not ev.quote_verified
    audits = audit_sources(store)
    assert not any(a.unsupported for a in audits)
    assert sum(a.unverified for a in audits) == 1
    assert "nothing to re-check" in render_audit(audits)


def test_a_source_read_twice_is_reported_as_information(store, schema):
    event(store, schema, "Crusoe operates it", text=FIRST)
    event(store, schema, "Oracle became a tenant", text=SECOND, locator="p.2")
    text = render_audit(audit_sources(store))
    assert "readings differ" in text and "2 captures" in text
    assert "CANNOT BE PRODUCED" not in text


def test_a_rejected_event_is_not_audited(store, schema):
    ev, _, _ = event(store, schema, "Crusoe operates it", text=FIRST)
    store.db.execute("UPDATE events SET status='rejected' WHERE id=?", (ev.id,))
    store.commit()
    assert sum(a.events for a in audit_sources(store)) == 0


# ------------------------------------------------------------------ plumbing


def test_a_capture_round_trips(store, schema):
    ev, _, _ = event(store, schema, "Crusoe operates it", text=FIRST)
    sha = store_capture(store, ev.source_id, FIRST)
    assert sha == text_sha(FIRST)
    assert capture_text(store, ev.source_id, sha) == FIRST
    assert capture_text(store, ev.source_id, None) is None
    assert capture_text(store, ev.source_id, "nosuchsha") is None


def test_captures_survive_a_reopened_database(store, schema, tmp_path):
    from analects.core.store import open_store
    ev, _, _ = event(store, schema, "Crusoe operates it", text=FIRST)
    store.commit()
    again = open_store(store.path)
    assert capture_text(again, ev.source_id, text_sha(FIRST)) == FIRST
    again.close()
