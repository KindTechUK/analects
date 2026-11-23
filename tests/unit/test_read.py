"""`analects read`: a researcher reads a page through analects' own reader, as a person's
browser would and no further (D64c). No test here touches the network: the
opener is a stand-in that behaves like a council portal."""

from __future__ import annotations

from email.message import Message

import pytest
from typer.testing import CliRunner

from analects.cli.main import app
from analects.core import fetch as fetching
from analects.core import polite

LISTING = "https://council.example/online-applications/applicationDetails.do?activeTab=documents"
DOCUMENT = "https://council.example/online-applications/files/ABC/pdf/form.html"
PDF_URL = "https://council.example/online-applications/files/ABC/pdf/statement.pdf"
MOVED = "https://council.example/online-applications/documents"
BASED = "https://council.example/online-applications/based"
PLAIN = "https://council.example/online-applications/notice.txt"


class Response:
    def __init__(self, url: str, body, kind: str = "text/html"):
        self.url, self.body = url, body if isinstance(body, bytes) else body.encode()
        self.headers = Message()
        self.headers["Content-Type"] = f"{kind}; charset=utf-8"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return self.body

    def geturl(self):
        return self.url


class Portal:
    """A portal that hands out a document only to the session that opened its
    documents tab, as Idox does. Each opener is a browser with its own cookies."""

    def __init__(self, disclaimer: bool = False):
        self.asked: list[tuple[str, bytes | None]] = []
        self.session_open = False
        self.disclaimer = disclaimer
        self.statement_is_pdf = True

    def opener(self) -> "Portal":
        other = Portal(self.disclaimer)
        other.asked, other.statement_is_pdf = self.asked, self.statement_is_pdf
        other.root = self
        return other

    def open(self, request, timeout=None):
        import urllib.error
        url = request.full_url
        self.asked.append((url, request.data))
        if self.disclaimer:
            return Response("https://council.example/Disclaimer?returnUrl=x",
                            '<form method="post" action="/Disclaimer/Accept"></form>')
        if url == LISTING:
            self.session_open = True
            return Response(url, "<p>Documents: <a href='files/ABC/pdf/form.html'>"
                                 "Application form</a></p>")
        if url == PDF_URL and not getattr(self, "root", self).statement_is_pdf:
            return Response(url, "<p>Moved: <a href='new.pdf'>the statement</a></p>")
        if url == PDF_URL:
            from .test_geo import pdf
            return Response(url, pdf(["The facility uses < 50 MW and exports > 10 MW of heat."]),
                            "application/pdf")
        if url == PLAIN:
            return Response(url, "The facility uses < 50 MW and exports > 10 MW of heat.",
                            "text/plain")
        if url == BASED:
            return Response(url, "<head><base href='https://files.example/docs/'></head>"
                                 "<a href=statement.pdf>Planning statement</a>"
                                 "<a href='Design and Access Statement.pdf'>D&amp;A</a>"
                                 "<a href='Plan%20B.pdf'>Plan B</a>")
        if url == MOVED:
            # the server adds a slash: links on the page are relative to where it landed
            return Response(MOVED + "/", "<a href='form.pdf'>Form</a>")
        if url == DOCUMENT and self.session_open:
            return Response(url, "<p>Easting (x) 510283 Northing (y) 179469</p>")
        raise urllib.error.HTTPError(url, 404, "Not Found", Message(), None)


@pytest.fixture(autouse=True)
def no_dns(monkeypatch):
    """A server is told by its address; here every host is one stand-in address,
    so no test asks a real resolver."""
    import socket
    monkeypatch.setattr(socket, "gethostbyname", lambda host: "192.0.2.1")
    polite._SERVERS.clear()


@pytest.fixture
def portal(monkeypatch):
    p = Portal()
    monkeypatch.setattr(fetching, "_opener", lambda: p)
    monkeypatch.setattr(fetching, "_new_opener", p.opener)
    monkeypatch.setattr(polite, "PAUSE_SECONDS", 0)
    return p


def test_a_document_is_read_in_the_session_that_listed_it(store, portal, tmp_path):
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    out = tmp_path / "form.txt"
    result = CliRunner().invoke(app, ["read", DOCUMENT, "--via", LISTING, "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert [u for u, _ in portal.asked] == [LISTING, DOCUMENT]
    assert out.read_text() == "Easting (x) 510283 Northing (y) 179469"


def test_reading_is_refused_while_fetching_is_off(store, portal, tmp_path):
    (tmp_path / "analects.yaml").write_text("fetch: off\n")
    result = CliRunner().invoke(app, ["read", DOCUMENT, "--out", str(tmp_path / "x.txt")])
    assert result.exit_code != 0
    assert "fetch: record" in result.output
    assert portal.asked == []


def test_a_disclaimer_is_not_agreed_when_kg_yaml_says_refuse(store, monkeypatch, tmp_path):
    p = Portal(disclaimer=True)
    monkeypatch.setattr(fetching, "_opener", lambda: p)
    (tmp_path / "analects.yaml").write_text("fetch: {mode: on, disclaimers: refuse}\n")
    from analects.core.config import load_config
    with pytest.raises(fetching.FetchError, match="disclaimers: refuse"):
        fetching.fetch("https://council.example/Planning/Display?x=1", load_config())
    assert all(data is None for _, data in p.asked), "nothing was posted"


def test_a_second_read_waits_out_the_servers_pause(store, portal, monkeypatch, tmp_path):
    """Two `analects read`s in a row are two runs, and still keep a server's pace."""
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    monkeypatch.setattr(polite, "PAUSE_SECONDS", 30)
    slept: list[float] = []
    monkeypatch.setattr(polite.time, "sleep", lambda s: slept.append(s))
    for n in (1, 2):
        result = CliRunner().invoke(app, ["read", LISTING, "--out", str(tmp_path / f"{n}.txt")])
        assert result.exit_code == 0, result.output
    assert slept and slept[-1] > 25


def test_a_researcher_with_no_shell_reads_through_the_mcp_tool(store, portal, tmp_path):
    from analects.mcp.server import handle_read
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    got = handle_read("page", url=DOCUMENT, via=LISTING)
    assert got["ok"] and got["text"] == "Easting (x) 510283 Northing (y) 179469"
    assert [u for u, _ in portal.asked] == [LISTING, DOCUMENT]


def test_a_listing_read_names_the_documents_it_links_to(store, portal, tmp_path):
    """A researcher who may read only through analects must be able to find the
    document a listing links to (D64c)."""
    from analects.mcp.server import handle_read
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    got = handle_read("page", url=LISTING)
    assert got["ok"] and DOCUMENT in got["links"]
    result = CliRunner().invoke(app, ["read", LISTING, "--out", str(tmp_path / "l.txt")])
    assert result.exit_code == 0 and DOCUMENT in result.output


def test_a_pdf_read_keeps_its_words_and_a_moved_page_its_links(store, portal, tmp_path):
    """A PDF's text is not treated as markup, and a page's relative links are
    read from where the server landed it (D64c)."""
    from analects.mcp.server import handle_read
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    got = handle_read("page", url=PDF_URL)
    assert "uses < 50 MW and exports > 10 MW" in got["text"]
    got = handle_read("page", url=MOVED)
    assert got["links"] == [MOVED + "/form.pdf"]


def test_two_reads_are_two_sessions(store, portal, tmp_path):
    """A read's cookies are its own: a document needs its listing in the same read."""
    from analects.mcp.server import handle_read
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    assert handle_read("page", url=LISTING)["ok"]
    assert not handle_read("page", url=DOCUMENT)["ok"]


def test_links_resolve_from_where_a_page_with_a_fragment_landed(store, portal, tmp_path):
    from analects.mcp.server import handle_read
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    assert handle_read("page", url=MOVED + "#files")["links"] == [MOVED + "/form.pdf"]


def test_a_page_once_a_pdf_is_read_as_what_it_is_now(store, portal, tmp_path):
    from analects.mcp.server import handle_read
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    assert "< 50 MW" in handle_read("page", url=PDF_URL)["text"]
    portal.statement_is_pdf = False
    got = handle_read("page", url=PDF_URL)
    assert got["text"] == "Moved: the statement" and got["links"]


def test_kg_read_is_on_the_agent_surface_and_in_the_skill():
    import json
    from pathlib import Path
    out = CliRunner().invoke(app, ["help", "--agent"])
    assert set(json.loads(out.output)["commands"]["analects read"]["options"]) >= {"--out", "--via"}
    skill = (Path(__file__).resolve().parents[2] / "skills" / "analects" / "SKILL.md").read_text()
    assert "analects read <url>" in skill


def test_links_honour_the_pages_base_and_unquoted_addresses(store, portal, tmp_path):
    from analects.mcp.server import handle_read
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    assert handle_read("page", url=BASED)["links"] == [
        "https://files.example/docs/statement.pdf",
        # a link analects can ask for: spaces escaped, an escape already there kept
        "https://files.example/docs/Design%20and%20Access%20Statement.pdf",
        "https://files.example/docs/Plan%20B.pdf"]


def test_a_plain_text_page_keeps_its_words(store, portal, tmp_path):
    from analects.mcp.server import handle_read
    (tmp_path / "analects.yaml").write_text("fetch: record\n")
    got = handle_read("page", url=PLAIN)
    assert got["text"] == "The facility uses < 50 MW and exports > 10 MW of heat."
