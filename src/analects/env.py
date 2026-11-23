"""The names from before the rename still work (D69).

Analects was called kg. A setting is read as `ANALECTS_<NAME>` first and
`KG_<NAME>` second, and the home folder is `~/.analects` unless only an old
`~/.kg` exists, so a graph, a config or a signing key set up under the old
name keeps working without being moved. This module imports nothing from the
package, so anything may use it.
"""

from __future__ import annotations

import os
from pathlib import Path

NEW, OLD = "ANALECTS_", "KG_"


def env(name: str, default: str | None = None) -> str | None:
    """`$ANALECTS_<name>`, else the old `$KG_<name>`, else `default`."""
    for prefix in (NEW, OLD):
        value = os.environ.get(prefix + name)
        if value is not None:
            return value
    return default


def env_set(name: str) -> bool:
    """Whether either name is set at all, even to the empty string."""
    return NEW + name in os.environ or OLD + name in os.environ


def clear(name: str) -> None:
    """Unset both names, so an old one cannot stand in for a cleared new one."""
    os.environ.pop(NEW + name, None)
    os.environ.pop(OLD + name, None)


def home() -> Path:
    """`$ANALECTS_HOME`, else `~/.analects`, else an old `~/.kg` when only it exists."""
    explicit = env("HOME")
    if explicit:
        return Path(explicit)
    new, old = Path.home() / ".analects", Path.home() / ".kg"
    return old if old.is_dir() and not new.exists() else new


def config_file() -> Path:
    """`$ANALECTS_CONFIG`, else `analects.yaml` in the home folder, else an old `kg.yaml` there."""
    explicit = env("CONFIG")
    if explicit:
        return Path(explicit)
    folder = home()
    new, old = folder / "analects.yaml", folder / "kg.yaml"
    return old if old.exists() and not new.exists() else new
