"""Slice 12: reading a page the graph had only ever been told about.

No test here touches the network. `fetch()` takes the reader as an argument for
exactly that reason; the live path is exercised in the end-to-end sweep, against
the real page Epoch cites.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from analects.core.config import Config, DEFAULT_CONFIG
from analects.core.fetch import FetchError, fetch, fetch_allowed, to_text
from analects.core.importers import run_import
from analects.core.importers.epoch import _cited
from analects.core.notes import open_deferred
from analects.core.ops import run_ops
from analects.core.read import get_entity
from analects.core.writes import resolve_ref

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "sources"
EPOCH = GOLDEN / "epoch"
CITED = GOLDEN / "mortenson" / "abilene-data-center-development.txt"
URL = "https://www.mortenson.com/projects/abilene-data-center-development"


def on(**over):
    return Config({**DEFAULT_CONFIG, "fetch": "on", "write_policy": "auto", **over})


def off():
    return Config({**DEFAULT_CONFIG, "write_policy": "auto"})


def page(body):
    return lambda url, timeout, max_bytes: body


# ------------------------------------------------------------------ the gate


def test_fetching_is_off_unless_the_config_says_otherwise():
    """D39: the engine making outbound requests is the user's decision."""
    assert not fetch_allowed(off())
    assert fetch_allowed(on())
    assert fetch_allowed(Config({**DEFAULT_CONFIG, "fetch": {"mode": "on"}}))


def test_the_refusal_names_the_setting_and_the_alternative():
    with pytest.raises(FetchError) as exc:
        fetch(URL, off(), reader=page("<p>hello</p>"))
    assert "fetch: on" in str(exc.value) and "--text-file" in str(exc.value)


def test_a_non_url_is_refused_before_anything_is_opened():
    with pytest.raises(FetchError, match="not a URL"):
        fetch("/etc/passwd", on(), reader=page("x"))


def test_a_page_that_is_all_markup_is_refused(store):
    with pytest.raises(FetchError, match="came back empty"):
        fetch(URL, on(), reader=page("<html><head><style>a{}</style></head></html>"))


# -------------------------------------------------------------- html to text


def test_markup_becomes_the_words_a_reader_would_see():
    assert to_text("<p>Hello <b>there</b></p>") == "Hello there"
    assert to_text("plain text") == "plain text"


def test_the_furniture_is_dropped():
    body = ("<nav>Home About Contact</nav><script>var x=1</script>"
            "<p>The campus will reach 200 MW.</p><footer>© 2026</footer>")
    text = to_text(body)
    assert "The campus will reach 200 MW." in text
    assert "var x" not in text and "© 2026" not in text and "Contact" not in text


def test_entities_are_unescaped():
    assert "Lancium's" in to_text("<p>Lancium&#39;s campus</p>")


# ------------------------------------------- what a fetch is and is not for


def test_a_fetched_page_is_checked_against_like_any_other_text(store, schema):
    """Hard rule 6 does not soften because the text arrived over a wire.

    The page here is the one the live sweep fetches, replayed from the capture;
    what matters is that it reaches `add_event` as text and is checked.
    """
    from analects.core.ops import OpsError
    body = CITED.read_text()
    run_ops(store, schema, [
        {"op": "event", "as": "$e", "source": URL, "type": "management_statement",
         "locator": "Project Overview", "text": body,
         "quote": "in coordination with AEP"}])
    assert store.query("SELECT * FROM events")
    with pytest.raises(OpsError, match="quote not found"):
        run_ops(store, schema, [
            {"op": "event", "source": URL, "type": "management_statement",
             "locator": "p.1", "text": body, "quote": "a sentence nobody wrote"}])


def test_the_ops_dispatcher_refuses_to_fetch_when_fetching_is_off(store, schema):
    """One gate, reached the same way from every surface (D39)."""
    from analects.core.ops import OpsError
    with pytest.raises((OpsError, FetchError), match="fetching is off"):
        run_ops(store, schema, [
            {"op": "event", "source": URL, "type": "management_statement",
             "locator": "p.1", "quote": "x", "fetch": True, "cfg": off()}])


def test_a_fetch_that_fails_says_what_to_do_instead():
    def boom(url, timeout, max_bytes):
        raise FetchError("https://x.test returned 403. Many sources refuse "
                         "automated requests; open it yourself and pass the text "
                         "with --text-file.")
    with pytest.raises(FetchError, match="--text-file"):
        fetch("https://x.test", on(), reader=boom)


# ------------------------------------------- the citation that started this


def test_epoch_citations_are_parsed_from_its_markdown():
    text = ("- [WSJ profile](https://www.wsj.com/tech/x)\n"
            "- [Air permit](https://drive.google.com/file/d/1/view)")
    assert _cited(text) == ["WSJ profile — https://www.wsj.com/tech/x",
                            "Air permit — https://drive.google.com/file/d/1/view"]
    assert _cited("") == [] and _cited(None) == []


def test_every_imported_site_says_what_it_cites_and_has_not_read(store, schema):
    """D39c: the link used to be dropped, which is why every value sat one
    source deep with a URL nobody followed."""
    run_import(store, schema, "epoch-data-centers", str(EPOCH),
               published_at="2026-09-21")
    site = resolve_ref(store, schema, "OpenAI Stargate Abilene")
    notes = open_deferred(store, site)
    assert len(notes) == 1
    assert notes[0].reason == "unread_source"
    # Epoch misspells the builder in its own link title ("Mortensen's profile"),
    # which is exactly why the URL is what gets stored beside it.
    assert "mortenson.com/projects/abilene" in notes[0].text
    assert notes[0].text.count("http") == 3


def test_reading_one_of_them_moves_the_confidence(store, schema):
    """The whole point of the slice, in numbers."""
    from analects.core.check import check
    from analects.core.writes import merge
    run_import(store, schema, "epoch-data-centers", str(EPOCH),
               published_at="2026-09-21")
    site = resolve_ref(store, schema, "OpenAI Stargate Abilene")
    before = get_entity(store, schema, site).state["locality"]
    assert before.current.independent_sources == 1
    assert before.needs_verifying

    result = check(store, schema, text=CITED.read_text(), url=URL,
                   source_type="management_statement", cfg=on(),
                   published_at="2026-09-22", mentions=[
                       {"entity_text": "OpenAI Stargate Abilene",
                        "type": "data_center", "property": "locality",
                        "value": "Abilene", "locator": "Project Overview",
                        "quote": "hyperscale AI data center campus in Abilene, "
                                 "Texas since 2022"}])
    assert [i.verdict for i in result.items] == ["corroborates"]
    run_ops(store, schema, result.ops)
    merge(store, all_=True, policy="auto")

    after = get_entity(store, schema, site).state["locality"]
    assert after.current.independent_sources == 2
    assert after.current.score > before.current.score
    assert not after.needs_verifying
