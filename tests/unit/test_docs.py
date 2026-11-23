"""The design docs must not rot.

DESIGN.md and the ADR index link to ADR files by path; a renamed or missing ADR
would leave a dead link that nobody notices. Every ADR must also carry a status,
and every superseded or amended ADR must name a successor that exists.

Slice 20 added the checks an audit found missing: an index nobody regenerated, a
status pointing at an ADR through a verb the old check did not read, decisions
that began mid-sentence after the RFC was split, and a design doc still saying
"four importers" when seven shipped.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
ADR = DOCS / "decisions"
DESIGN = DOCS / "reference" / "design.md"
LINK = re.compile(r"\]\(([^)\s]+)\)")


def _markdown() -> list[Path]:
    import subprocess
    out = subprocess.run(["git", "ls-files", "*.md"], cwd=ROOT, capture_output=True,
                         text=True).stdout.split()
    return [ROOT / f for f in out if (ROOT / f).exists()] or list(ROOT.rglob("docs/**/*.md"))


def test_every_relative_link_resolves():
    """Every link from one file in the repo to another resolves: the docs are
    published, and a dead link there is a dead end for a newcomer."""
    dead = []
    for path in _markdown():
        for target in LINK.findall(path.read_text(encoding="utf-8")):
            if re.match(r"^[a-z]+:|^#|^/", target):
                continue
            if not (path.parent / target.split("#", 1)[0]).exists():
                dead.append(f"{path.relative_to(ROOT)} -> {target}")
    assert not dead, "dead links:\n" + "\n".join(dead)


def test_every_adr_has_a_status():
    for f in ADR.glob("D*.md"):
        assert re.search(r"\*\*Status:\*\* \S", f.read_text()), f"{f.name} has no status"


def test_successors_exist():
    ids = {re.match(r"# (D\d+[a-z]?) ", f.read_text()).group(1) for f in ADR.glob("D*.md")}
    for f in ADR.glob("D*.md"):
        status = re.search(r"\*\*Status:\*\* (.+)", f.read_text()).group(1)
        for ref in re.findall(r"(?:by|amends|supersedes|clarifies|extends|implements|"
                              r"completes|applies|replaces|closes|strengthens) (D\d+[a-z]?)",
                              status):
            assert ref in ids, f"{f.name} points at {ref}, which has no ADR"


def test_the_index_lists_every_adr():
    index = (ADR / "README.md").read_text()
    for f in ADR.glob("D*.md"):
        assert f"({f.name})" in index, f"{f.name} is missing from the ADR index"


def test_the_index_is_freshly_generated():
    spec = importlib.util.spec_from_file_location("adr_index", ROOT / "scripts" / "adr_index.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    text, _ = module.render()
    assert (ADR / "README.md").read_text() == text, \
        "docs/decisions/README.md is stale: run `uv run python scripts/adr_index.py`"


#: A decision may open with a word, a number, code, emphasis, a list or a table.
OPENS = re.compile(r"[A-Z0-9`*\-|>\"(\[_$]")


def test_every_decision_starts_a_sentence():
    """The RFC split left eight decisions beginning ", optionally" or "for the
    prototype." — the opening words had gone into the title."""
    for f in ADR.glob("D*.md"):
        body = f.read_text().split("## Decision", 1)[1].strip()
        assert body, f"{f.name} has an empty decision"
        assert OPENS.match(body), f"{f.name}: decision starts mid-sentence: {body[:40]!r}"


WORDS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine "
                                        "ten eleven twelve thirteen fourteen fifteen sixteen "
                                        "seventeen eighteen nineteen twenty".split())}


def test_design_counts_the_importers_that_ship():
    from analects.core.importers import importers
    said = re.search(r"(\w+) importers ship", DESIGN.read_text()).group(1)
    assert WORDS.get(said.lower(), said) == len(importers()), \
        f"DESIGN.md says {said} importers ship; {len(importers())} do"
