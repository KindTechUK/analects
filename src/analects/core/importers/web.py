"""What every importer that reads the web shares (D63).

An importer that reads other people's servers begins the same way — its
YAML spec, the permission to fetch, one polite `Visit` for the run — and ends
the same way: what it reused, and what it could not read. Only its reading
and its records are its own.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import ImportFailed


class WebImporter:
    reads_the_web = True
    #: What the importer reads, for the message when fetching is off.
    reading = "the web"

    def __init__(self) -> None:
        self.reused = 0
        self.report: dict[str, Any] = {}
        self.visit = None

    def begin(self, path: str | None, store, refresh: bool, *, what: str,
              shape: type = dict, fetching: bool = True) -> Any:
        """The spec, read; the run's Visit, opened; nothing left from a run before
        (the importer outlives a run in a long-running server)."""
        import yaml

        from ..config import load_config
        from ..fetch import RECORD, fetch_allowed
        from ..polite import Visit
        if path is None:
            raise ImportFailed(f"say what to read: {what}")
        self.report, self.reused = {}, 0
        spec = yaml.safe_load(Path(path).read_text()) or shape()
        if shape is list and isinstance(spec, dict):
            spec = [spec]
        if not isinstance(spec, shape):
            raise ImportFailed(f"{path}: {what}")
        self.cfg = load_config()
        if fetching and not fetch_allowed(self.cfg, RECORD):
            raise ImportFailed(f"reading {self.reading} needs `fetch: record` (or `on`) in "
                               "analects.yaml")
        self.visit = Visit(store, self.cfg, refresh=refresh) if store is not None else None
        return spec

    def end(self) -> None:
        self.reused = self.visit.reused if self.visit is not None else 0

    def unread_report(self) -> list[dict]:
        """What this run could not read, for `finish()`; the report is then clear."""
        out = [{"unread": why} for why in (self.visit.unread if self.visit else [])]
        out += [{"unread": why} for why in self.report.get("unread", [])]
        self.report = {}
        return out
