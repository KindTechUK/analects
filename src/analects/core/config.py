"""Locating things, and analects.yaml.

Database: in the repo (D26), `graph.db`, overridden by --db or $ANALECTS_DB.
Config:   ~/.analects/analects.yaml, overridden by $ANALECTS_CONFIG. An old
          ~/.kg/kg.yaml and every old $KG_ name still work (D69). Written by `analects init`.
Packs:    ./packs if a project has its own, else the packs analects ships with;
          overridden by $ANALECTS_PACKS.
Dataset:  --dataset, $ANALECTS_DATASET, or `dataset:` in analects.yaml. When there is one, its
          dataset.yaml owns every setting that changes a computed value (D47e).

Slice 0 reads only `write_policy` and `fetch`; the scoring and resolver blocks are
written out now so slice 1 and slice 4 have a file to grow into, and so the
defaults are visible from day one.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ..env import config_file, env, env_set

DEFAULT_CONFIG: dict[str, Any] = {
    # confirm = ask about judgements (a new entity, a compiled truth) and about
    # anything that would change what we believe; let evidence land on its own.
    # auto = let everything land. Entity merges and splits wait either way.
    "write_policy": "confirm",
    # Per-operation overrides; anything absent follows `write_policy` (D33).
    "policy": {},
    # Conditions that hold a row back even when its operation is `auto`.
    "escalate": {
        "contradicts_current": True,
        "unverified_quote": True,
        "incomplete_entity": True,
        "possible_duplicate": True,
    },
    "fetch": "off",
    # Whether a shared dataset asks each research run to say what it used:
    # off, asked (verify warns on silence) or required (verify fails) (D60).
    "disclose_usage": "asked",
    "source_weights": {
        "primary_filing": 0.90,
        "official_record": 0.85,
        "press_release": 0.70,
        "satellite_or_sensor": 0.70,
        "management_statement": 0.65,
        "reporting": 0.45,
        "aggregator": 0.40,
        "llm_inference": 0.30,
    },
    "domains": {},
    "scoring": {
        "supersede_threshold": 0.60,
        "contested_floor": 0.30,
        "unverified_quote_factor": 0.70,
        "rumoured_factor": 0.50,
        "echo_similarity": 0.90,
        "approx_tolerance": 0.05,
    },
    # Which saved page texts travel in a bundle (D47d): official records and
    # openly licensed data, not press or company pages.
    "captures": {
        "share_source_types": ["official_record", "primary_filing"],
        "share_domains": ["parliament.uk", "gov.uk", "*.gov", "companieshouse.gov.uk",
                          "neso.energy", "epoch.ai"],
    },
    "resolver": {
        "propose_threshold": 0.85,
        "near_miss_threshold": 0.60,
        # A field value held by more than this share of a type's entities is not
        # independent evidence that two records are the same thing: `country=US`
        # in a graph of US sites tells you nothing (D32f).
        "common_value_share": 0.50,
    },
}


#: Settings that change what the graph computes — scores, what is current, what
#: the resolver matches — and so must be the same for everyone reading one
#: dataset, plus which captures it shares. With a dataset, these come from its
#: dataset.yaml and a person's analects.yaml cannot override them (D47e).
DATASET_KEYS = ("source_weights", "domains", "scoring", "resolver", "captures",
                # what the graph is about, for its front page (D54), and the
                # licence its public pages carry (D57), and where a reader
                # sends a correction (D66g)
                "title", "about", "licence", "contact",
                # whether each research run must say what it used (D60)
                "disclose_usage")


def config_path() -> Path:
    return config_file()


def db_path(override: str | None = None) -> Path:
    if override:
        return Path(override)
    if env_set("DB"):
        return Path(env("DB"))
    return repo_root() / "graph.db"


def packs_dir(override: str | None = None) -> Path:
    """Where the packs are: --packs, $ANALECTS_PACKS, a project's own `packs/`, else
    the packs that ship with analects. A project's folder adds to the shipped packs
    (`pack_roots`)."""
    if override:
        return Path(override)
    if env_set("PACKS"):
        return Path(env("PACKS"))
    local = repo_root() / "packs"
    return local if holds_packs(local) else builtin_packs()


def pack_roots(override: str | None = None) -> list[Path]:
    """The folders packs are read from, first wins on a pack's name (D68b): a
    project's own `packs/` and then the packs analects ships, or the one folder that
    --packs or $ANALECTS_PACKS names."""
    chosen = packs_dir(override)
    return [chosen] if chosen == builtin_packs() or override or env_set("PACKS") \
        else [chosen, builtin_packs()]


def recorded_packs(db: str | Path | None = None) -> list[str] | None:
    """The packs a graph recorded with `analects init --pack` (D68), or None."""
    import json
    from .store import read_meta
    raw = read_meta(db if isinstance(db, Path) else db_path(db), "packs")
    return json.loads(raw) if raw else None


def graph_schema(db: str | Path | None = None):
    """The schema a graph is read and written with: the packs it recorded and
    what they import, else every pack there is (D68)."""
    from ..packs.loader import load_schema
    return load_schema(pack_roots(), only=recorded_packs(db))


def dataset_schema(dataset: str | Path | None):
    """The schema a dataset is checked and rebuilt with: the packs its
    dataset.yaml pins, with what they import (D68). A pack of the same type name
    elsewhere is not loaded beside them. Every pack when it pins none, or has no
    dataset.yaml, so the dataset code reports that itself."""
    import yaml
    from ..packs.loader import load_schema
    try:
        if dataset is None:
            raise OSError("no dataset")
        doc = yaml.safe_load((Path(dataset) / "dataset.yaml").read_text()) or {}
        pinned = doc.get("packs") if isinstance(doc, dict) else None
    except (OSError, yaml.YAMLError):
        pinned = None
    return load_schema(pack_roots(), only=pinned or None)


def builtin_packs() -> Path:
    """The packs that ship with analects (`analects/packs/builtin`)."""
    return Path(__file__).resolve().parents[1] / "packs" / "builtin"


def holds_packs(folder: Path) -> bool:
    """True when `folder` is a project's packs folder: it holds at least one pack,
    a `<name>@<version>/pack.yaml`. A folder that is only called packs/ does not."""
    return folder.is_dir() and any(folder.glob("*/pack.yaml"))


def repo_root() -> Path:
    """Nearest ancestor holding a project's `packs/` or its `graph.db`, else the
    current directory."""
    here = Path.cwd().resolve()
    for candidate in (here, *here.parents):
        if holds_packs(candidate / "packs") or (candidate / "graph.db").is_file():
            return candidate
    return here


def dataset_dir(override: str | None = None) -> Path | None:
    """The dataset this graph belongs to: --dataset, $ANALECTS_DATASET, analects.yaml `dataset:`."""
    if override:
        return Path(override)
    if env("DATASET"):
        return Path(env("DATASET"))
    path = config_path()
    if path.exists():
        value = (yaml.safe_load(path.read_text()) or {}).get("dataset")
        if value:
            return Path(value).expanduser()
    return None


@dataclass
class Config:
    data: dict[str, Any]
    #: analects.yaml keys a dataset overrides, so the person knows theirs do nothing
    ignored: tuple[str, ...] = ()
    dataset: Path | None = None

    @property
    def write_policy(self) -> str:
        return self.data.get("write_policy", "confirm")

    @property
    def fetch_allowed(self) -> bool:
        return str(self.data.get("fetch", "off")).lower() in {"on", "allowed", "true"}

    def get(self, *path: str, default: Any = None) -> Any:
        node: Any = self.data
        for key in path:
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node


def load_config(dataset: str | Path | None = None) -> Config:
    path = config_path()
    personal = (yaml.safe_load(path.read_text()) or {}) if path.exists() else {}
    ds = dataset_dir(str(dataset) if dataset else None)
    shared_file = ds / "dataset.yaml" if ds else None
    if not shared_file or not shared_file.exists():
        return Config({**DEFAULT_CONFIG, **personal})
    shared = yaml.safe_load(shared_file.read_text()) or {}
    data = dict(DEFAULT_CONFIG)
    data.update({k: shared[k] for k in DATASET_KEYS if k in shared})
    ignored = []
    for key, value in personal.items():
        if key in DATASET_KEYS:
            if value != data.get(key):
                ignored.append(key)
            continue
        data[key] = value
    return Config(data, tuple(ignored), ds)


def write_default_config(path: Path | None = None) -> Path:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(yaml.safe_dump(DEFAULT_CONFIG, sort_keys=False))
    return path
