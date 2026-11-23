"""Sources, events and hard rule 6 (a quote must be in the source text)."""

from __future__ import annotations

import pytest

from analects.core.sources import (SourceError, add_event, normalise_url, snapshot_text,
                             upsert_source, verify_quote)

TEXT = ("Crusoe today announced that the Abilene, Texas data center campus "
        "has begun operations at its first two buildings.")


def stage_event(store, schema, **kw):
    defaults = dict(url="https://crusoe.ai/news/abilene", source_type="press_release",
                    locator="para 1", quote="has begun operations", text=TEXT)
    return add_event(store, schema.source_types, **{**defaults, **kw})


@pytest.mark.parametrize("url,expected", [
    ("http://www.Example.com/a/", "https://example.com/a"),
    ("https://example.com/a?utm_source=x&id=7", "https://example.com/a?id=7"),
    ("https://example.com/a#section", "https://example.com/a"),
])
def test_url_normalisation(url, expected):
    assert normalise_url(url) == expected


@pytest.mark.parametrize("quote", [
    "has begun operations",
    "HAS BEGUN operations",                 # case
    "has  begun   operations",              # whitespace
    "“has begun operations”".strip("“”"),
])
def test_quote_matching_folds_meaningless_differences(quote):
    assert verify_quote(quote, TEXT)


def test_quote_not_in_text_is_refused(store, schema):
    with pytest.raises(SourceError, match="hard rule 6"):
        stage_event(store, schema, quote="will reach 3 GW by 2027")


def test_missing_text_warns_but_writes(store, schema):
    event, reused, warnings = stage_event(store, schema, text=None)
    assert event.quote_verified == 0
    assert any("not verified" in w for w in warnings)


def test_verified_quote_is_flagged(store, schema):
    event, _, warnings = stage_event(store, schema)
    assert event.quote_verified == 1
    assert warnings == []


def test_same_source_locator_quote_is_reused(store, schema):
    first, reused_a, _ = stage_event(store, schema)
    second, reused_b, _ = stage_event(
        store, schema, url="https://www.crusoe.ai/news/abilene/?utm_medium=x",
        quote="Has begun   operations")
    assert reused_a is False and reused_b is True
    assert first.id == second.id


def test_different_locator_is_a_new_event(store, schema):
    first, _, _ = stage_event(store, schema)
    second, reused, _ = stage_event(store, schema, locator="para 2")
    assert reused is False and first.id != second.id


def test_unknown_source_type_is_refused(store, schema):
    with pytest.raises(SourceError, match="unknown source type"):
        stage_event(store, schema, source_type="a_blog_i_like")


def test_empty_locator_is_refused(store, schema):
    with pytest.raises(SourceError, match="locator"):
        stage_event(store, schema, locator="  ")


def test_vague_locator_warns(store, schema):
    _, _, warnings = stage_event(store, schema, locator="page")
    assert any("vague" in w for w in warnings)


def test_snapshot_is_stored_and_readable(store, schema):
    stage_event(store, schema)
    src = store.query("SELECT * FROM sources")[0]
    assert snapshot_text(src) == TEXT


def test_snapshot_backfills_on_a_later_event(store, schema):
    stage_event(store, schema, text=None)
    stage_event(store, schema, locator="para 2", quote="Crusoe today announced")
    src = store.query("SELECT * FROM sources")[0]
    assert snapshot_text(src) == TEXT


def test_one_source_row_per_document(store, schema):
    stage_event(store, schema)
    stage_event(store, schema, locator="para 2", quote="Crusoe today announced")
    assert len(store.query("SELECT * FROM sources")) == 1


def test_publication_date_is_kept_for_recency(store, schema):
    upsert_source(store, url="https://x.test/a", source_type="reporting",
                  published_at="2026-03-10")
    src = store.query("SELECT * FROM sources")[0]
    assert src.published_at == "2026-03-10"
