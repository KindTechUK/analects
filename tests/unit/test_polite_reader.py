"""The one polite reader every web importer shares (D63).

`Visit.read` is the whole courtesy in one call: a reading kept within the window
is reused, and only when it was kept for the same question; a server that
refused is not asked; each page of a listing is logged once; a missing page can
read as empty; and what is kept of a page is only the rows read.
"""

from __future__ import annotations

import json

import pytest

from analects.core import fetch as fetching
from analects.core.fetch import FetchError
from analects.core.polite import NOTHING, Visit, rows_text, text_rows


def serve(pages: dict[str, str], asked: list[str]):
    def read(url, t, m):
        asked.append(url)
        if url not in pages:
            raise FetchError(f"{url} returned 404")
        body = pages[url]
        if body.startswith("RAISE "):
            raise FetchError(body[len("RAISE "):].format(url=url))
        if body.startswith("STATUS "):
            raise FetchError(f"{url} returned {body.split()[1]}")
        return body
    return read


@pytest.fixture
def web(monkeypatch, tmp_path, store):
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    asked: list[str] = []
    pages: dict[str, str] = {}
    monkeypatch.setattr(fetching, "READER", serve(pages, asked))
    return {"pages": pages, "asked": asked}


def reads(store, url: str) -> list:
    return store.query("SELECT url, ok, kept FROM reads WHERE url LIKE ?", (url + "%",))


def test_rows_are_kept_as_text_and_read_back():
    rows = [("Reference", "26/0001/PPP"), ("Status", "Refused")]
    assert text_rows(rows_text(rows)) == rows
    assert rows_text([]) == NOTHING and text_rows(NOTHING) == []
    # a reading kept by an earlier reader, in its own words for nothing, is empty
    assert text_rows("(nothing on this page to read)") == []


def test_a_reading_is_reused_within_the_window_and_counted(store, web):
    web["pages"]["https://a.example/p"] = "<table><tr><th>A</th><td>1</td></tr></table>"
    reduce = lambda page: [("A", "1")]                                     # noqa: E731
    first = Visit(store)
    assert first.read("https://a.example/p", reduce)[0] == [("A", "1")]
    again = Visit(store)
    assert again.read("https://a.example/p", reduce)[0] == [("A", "1")]
    assert web["asked"] == ["https://a.example/p"] and again.reused == 1


def test_a_reading_kept_for_another_question_is_neither_reused_nor_counted(store, web):
    web["pages"]["https://a.example/data"] = json.dumps([{"k": 1}, {"k": 2}])
    Visit(store).read("https://a.example/data", lambda b: [r for r in b if r["k"] == 1],
                      parse="json", keep="json", sig="k=1")
    other = Visit(store)
    got = other.read("https://a.example/data", lambda b: [r for r in b if r["k"] == 2],
                     parse="json", keep="json", sig="k=2")
    assert got[0] == [{"k": 2}]
    assert other.reused == 0 and len(web["asked"]) == 2


def test_a_listing_logs_every_page_once_and_says_when_it_was_cut(store, web):
    base = "https://a.example/list"
    for n in range(1, 4):
        nxt = f"{base}?page={n + 1}" if n < 3 else None
        web["pages"][base if n == 1 else f"{base}?page={n}"] = json.dumps(
            {"results": [n], "next": nxt})
    visit = Visit(store)
    rows, _ = visit.read(base, lambda b: b["results"], parse="json", keep="json",
                         next_page=lambda b: b.get("next"), pages=2)
    assert rows == [1, 2]
    logged = [r.url for r in reads(store, base)]
    assert sorted(logged) == sorted([base, f"{base}?page=2"])        # each page once
    assert any("cut there" in why for why in visit.unread)


def test_a_missing_page_reads_as_empty_when_asked_to(store, web):
    got = Visit(store).read("https://a.example/gone", lambda b: [("x", "y")],
                            missing="empty")
    assert got is not None and got[0] == []
    [row] = reads(store, "https://a.example/gone")
    assert row.ok == 1 and row.kept == NOTHING
    assert Visit(store).read("https://a.example/gone", lambda b: [])[0] == []


def test_a_missing_page_otherwise_is_unread(store, web):
    visit = Visit(store)
    assert visit.read("https://a.example/gone", lambda b: []) is None
    assert visit.unread and "404" in visit.unread[0]


def test_a_status_named_fatal_is_raised_for_the_reader_to_explain(store, web):
    web["pages"]["https://a.example/key"] = "STATUS 401"
    with pytest.raises(FetchError, match="401"):
        Visit(store).read("https://a.example/key", lambda b: [], fatal=("401",))


def test_a_page_read_and_never_kept(store, web):
    web["pages"]["https://a.example/minute"] = "Present: Councillors A and B."
    got = Visit(store).read("https://a.example/minute", lambda text: [text], keep=None,
                            raw=False)
    assert got[0] == ["Present: Councillors A and B."]
    [row] = reads(store, "https://a.example/minute")
    assert row.kept is None


# ------------------------------------------------------------------ when to ask again (D66)


def at(monkeypatch, when: str) -> None:
    monkeypatch.setenv("ANALECTS_NOW", when)


def test_a_server_that_says_when_to_come_back_is_asked_again_then(store, web, monkeypatch):
    url = "https://slow.example/p"
    web["pages"][url] = "RAISE {url} returned 429 and asks to be asked again in 3600 s"
    at(monkeypatch, "2026-10-01T10:00:00+00:00")
    assert Visit(store).read(url, lambda b: []) is None
    # within the hour it asked for, it is not asked
    at(monkeypatch, "2026-10-01T10:30:00+00:00")
    visit = Visit(store)
    assert visit.read(url, lambda b: []) is None
    assert "to be left until 2026-10-01 11:00 UTC" in visit.unread[0]
    assert len(web["asked"]) == 1
    # after it, it is asked, not twenty hours on
    web["pages"][url] = "<p>back</p>"
    at(monkeypatch, "2026-10-01T11:01:00+00:00")
    assert Visit(store).read(url, lambda b: [("Page", "back")])[0] == [("Page", "back")]
    assert len(web["asked"]) == 2


def test_a_server_that_did_not_answer_in_time_is_asked_again_after_an_hour(store, web,
                                                                          monkeypatch):
    url = "https://slow.example/q"
    web["pages"][url] = "RAISE could not fetch {url}: The read operation timed out"
    at(monkeypatch, "2026-10-01T10:00:00+00:00")
    assert Visit(store).read(url, lambda b: []) is None
    at(monkeypatch, "2026-10-01T10:40:00+00:00")
    visit = Visit(store)
    assert visit.read(url, lambda b: []) is None
    assert "did not answer in time" in visit.unread[0]
    web["pages"][url] = "<p>back</p>"
    at(monkeypatch, "2026-10-01T11:05:00+00:00")
    assert Visit(store).read(url, lambda b: [("Page", "back")]) is not None


def test_a_server_that_refuses_is_still_left_for_twenty_hours(store, web, monkeypatch):
    url = "https://shut.example/p"
    web["pages"][url] = "STATUS 403"
    at(monkeypatch, "2026-10-01T10:00:00+00:00")
    assert Visit(store).read(url, lambda b: []) is None
    at(monkeypatch, "2026-10-02T05:00:00+00:00")
    visit = Visit(store)
    assert visit.read(url, lambda b: []) is None
    assert "20 hours after that" in visit.unread[0] and len(web["asked"]) == 1


def test_retry_after_is_read_as_seconds_or_a_date():
    from datetime import datetime, timedelta, timezone
    from email.utils import format_datetime

    from analects.core.fetch import retry_after
    assert retry_after("120") == 120
    assert retry_after(None) is None and retry_after("soon") is None
    later = datetime.now(timezone.utc) + timedelta(hours=2)
    assert 7100 <= retry_after(format_datetime(later, usegmt=True)) <= 7200

