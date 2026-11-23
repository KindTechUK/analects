from __future__ import annotations

import re
from pathlib import Path

import pytest

from analects.core import config as cfg
from analects.core.store import open_store
from analects.packs.loader import load_schema

REPO = Path(__file__).resolve().parents[1]
ID_RE = re.compile(r"\b(src|ev|en|cl|cs|dc|df|qn|tr|cz|cap|rv|cv|ch|sw|cd|dp|in|ls|dm|rf|at|jg)_[0-9A-Z]{26}\b")


@pytest.fixture(autouse=True)
def _no_old_settings(monkeypatch):
    """An old `$KG_…` setting is still read when its `$ANALECTS_…` twin is unset
    (D69), so one left in the shell that runs the tests must not leak in."""
    import os
    for name in [k for k in os.environ if k.startswith("KG_")]:
        monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def _no_cli_identity_between_tests():
    """`analects --as` is held for the length of one CLI invocation (D47b). In a test
    process many invocations share a module, so clear it around each test."""
    from analects.core.who import set_flag
    set_flag(None, None)
    yield
    set_flag(None, None)


@pytest.fixture
def packs_dir(monkeypatch) -> Path:
    monkeypatch.setenv("ANALECTS_PACKS", str(REPO / "src" / "analects" / "packs" / "builtin"))
    return REPO / "src" / "analects" / "packs" / "builtin"


@pytest.fixture
def schema(packs_dir):
    return load_schema(packs_dir)


@pytest.fixture
def store(tmp_path, monkeypatch, packs_dir):
    db = tmp_path / "graph.db"
    monkeypatch.setenv("ANALECTS_DB", str(db))
    monkeypatch.setenv("ANALECTS_CONFIG", str(tmp_path / "analects.yaml"))
    # Who writes, fixed so no test depends on the machine's $USER (D47b).
    monkeypatch.setenv("ANALECTS_AS", "tester")
    monkeypatch.delenv("ANALECTS_MODE", raising=False)
    s = open_store(cfg.db_path(None))
    yield s
    s.close()


def scrub_ids(text: str) -> str:
    """Golden snapshots compare content, not the ULIDs minted on each run."""
    text = ID_RE.sub(lambda m: f"<{m.group(1)}_id>", text)
    # a bundle id is a hash of rows that carry ULIDs, so it changes every run too
    return re.sub(r"\bbd_[0-9a-f]{24}\b", "<bd_id>", text)
