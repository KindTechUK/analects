"""kg was renamed Analects, and the old names keep working (D69)."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from analects import env as names
from analects.core import config as cfg

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A clean home folder and no setting under either name."""
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("HOME", "CONFIG", "DB", "PACKS", "DATASET", "AS", "ACTOR"):
        monkeypatch.delenv(f"ANALECTS_{name}", raising=False)
        monkeypatch.delenv(f"KG_{name}", raising=False)
    return tmp_path


def test_a_new_setting_wins_over_its_old_twin(monkeypatch):
    monkeypatch.setenv("KG_ACTOR", "old")
    assert names.env("ACTOR") == "old"
    monkeypatch.setenv("ANALECTS_ACTOR", "new")
    assert names.env("ACTOR") == "new"


def test_an_old_db_setting_still_finds_the_graph(home, monkeypatch):
    monkeypatch.setenv("KG_DB", str(home / "old.db"))
    assert cfg.db_path() == home / "old.db"


def test_the_home_folder_is_new_unless_only_the_old_one_exists(home):
    assert names.home() == home / ".analects"
    (home / ".kg").mkdir()
    assert names.home() == home / ".kg"
    (home / ".analects").mkdir()
    assert names.home() == home / ".analects"


def test_an_old_config_is_read_where_it_is(home):
    (home / ".kg").mkdir()
    (home / ".kg" / "kg.yaml").write_text("me: ada\n")
    assert cfg.config_path() == home / ".kg" / "kg.yaml"


def test_a_new_install_writes_the_new_config(home):
    assert cfg.config_path() == home / ".analects" / "analects.yaml"


def test_clearing_a_setting_clears_both_names(monkeypatch):
    monkeypatch.setenv("KG_AS", "someone")
    monkeypatch.setenv("ANALECTS_AS", "someone")
    names.clear("AS")
    assert names.env("AS") is None


def test_both_commands_run_the_same_program():
    scripts = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["scripts"]
    assert scripts["analects"] == scripts["kg"] == "analects.cli.main:app"


def test_the_signed_formats_keep_their_names():
    """A bundle's signature covers these; renaming them would break every shared
    dataset."""
    from analects.core.bundles import DATASET_FORMAT, FORMAT
    from analects.core.contributors import NAMESPACE
    from analects.core.scopes import SCOPE_FORMAT
    assert (FORMAT, DATASET_FORMAT, SCOPE_FORMAT, NAMESPACE) == (
        "kg-bundle/1", "kg-dataset/1", "kg-scope/1", "kg-bundle")
