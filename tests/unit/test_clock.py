"""A pinned clock pins the date too (D26g).

The golden runner passes `on=` to the reads it makes itself, but a session that
goes through a write path reaches code with no `on`. A fallback on the machine's
date there lets a snapshot expire once the real date crosses a window.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from analects.core.store import clock_date

SRC = Path(__file__).resolve().parents[2] / "src" / "analects"


def test_a_pinned_clock_pins_the_date(monkeypatch):
    monkeypatch.setenv("ANALECTS_NOW", "2026-09-25T12:00:00+00:00")
    assert clock_date() == date(2026, 9, 25)


def test_an_unpinned_clock_is_the_machines(monkeypatch):
    monkeypatch.delenv("ANALECTS_NOW", raising=False)
    assert clock_date() == date.today()


def test_only_the_clock_reads_the_machines_date():
    readers = {str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
               if "date.today()" in p.read_text()}
    assert readers == {"core/store.py"}, "use clock_date() (D26g)"
