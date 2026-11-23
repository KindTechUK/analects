"""Slice 33: where a site is, and reading a developer's PDF (D58)."""

from __future__ import annotations

from math import cos, radians

import pytest

from analects.core import fetch as fetching
from analects.core.geo import GeoError, grid_reference, latlon, osgb36_to_wgs84


def metres(a: tuple[float, float], b: tuple[float, float]) -> float:
    dy = (a[0] - b[0]) * 111_320
    dx = (a[1] - b[1]) * 111_320 * cos(radians(a[0]))
    return (dx * dx + dy * dy) ** 0.5


def test_a_grid_reference_lands_where_planit_puts_the_application():
    # Larbert: PlanIt publishes E 285201 N 683661 and 56.03204, -3.843846 for
    # P/26/0237/FUL (tests/golden/sources/scotland/falkirk-larbert-planit.json)
    assert metres(osgb36_to_wgs84(285201, 683661), (56.03204, -3.843846)) < 10
    # the planning statement's own cover rounds to the nearest hundred metres
    assert metres(osgb36_to_wgs84(*grid_reference("GRID REFERENCE: X 285000, Y 683700")),
                  (56.03204, -3.843846)) < 250


def test_grid_references_are_read_as_documents_write_them():
    assert grid_reference("X 285000, Y 683700") == (285000.0, 683700.0)
    assert grid_reference("E 285201 N 683661") == (285201.0, 683661.0)
    assert grid_reference("285201, 683661") == (285201.0, 683661.0)
    # lettered, as Greenock's screening request writes it
    assert grid_reference("Ordnance Survey Grid reference NS 23213 74321") == \
        (223213.0, 674321.0)
    assert grid_reference("NS 285 837") == (228500.0, 683700.0)          # 100 m digits
    assert grid_reference("TQ 30000 80000") == (530000.0, 180000.0)      # London
    with pytest.raises(GeoError):
        grid_reference("Land north east of the nursery")
    with pytest.raises(GeoError):
        osgb36_to_wgs84(900000, 100)


def test_coordinates_read_back():
    assert latlon("56.03204,-3.843846") == (56.03204, -3.843846)
    assert latlon(" 55.9 , -3.3 ") == (55.9, -3.3)
    assert latlon("Larbert") is None and latlon("") is None


# ------------------------------------------------------------------ PDFs


def pdf(lines: list[str]) -> bytes:
    """A one-page PDF with a text layer, built by hand: never a real planning
    document, which may be read but not republished."""
    def esc(t: str) -> str:
        return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    content = "BT /F1 11 Tf 72 760 Td 14 TL " + " ".join(
        f"({esc(l)}) Tj T*" for l in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{n:010d} 00000 n \n" for n in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


STATEMENT = ["An invented planning statement, for tests.",
             "The data centre will have approximately 300 megawatts (MW) of utility demand.",
             "Underground diesel storage to support backup generators: a 48-hour supply.",
             "The system needs approximately 1.3 million litres of water to fill.",
             "It will support around 1,400 permanent jobs once operational.",
             "GRID REFERENCE: X 285000, Y 683700"]


def test_a_pdf_is_read_for_its_text(tmp_path):
    from analects.core.config import Config
    cfg = Config(data={"fetch": "on"})
    text = fetching.fetch("https://council.example/files/statement.pdf", cfg,
                          reader=lambda u, t, m: pdf(STATEMENT))
    assert "48-hour supply" in text and "1,400 permanent jobs" in text


def test_a_scanned_pdf_is_refused_not_stored_empty(tmp_path):
    from analects.core.config import Config
    cfg = Config(data={"fetch": "on"})
    with pytest.raises(fetching.FetchError, match="no text in it"):
        fetching.fetch("https://council.example/files/scan.pdf", cfg,
                       reader=lambda u, t, m: pdf([]))
