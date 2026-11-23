"""/data: Datasette over the peer's own graph, behind the same GitHub sign-in (D51e).

What claude.ai reads through `read op=sql`, a person browses here: the
current-values table, one `v_<type>` view per type, every table, and the saved
queries as forms. Datasette opens the graph read-only, and the views it shows are
the ones `views.build` keeps in the file. Nothing here writes.

A browser has no bearer token, so /data keeps a session: signing in goes through
GitHub as for MCP, and ends in a cookie that holds a session token, hashed in the
peer's sign-in state like any other token.
"""

from __future__ import annotations

import time
from pathlib import Path

SESSION_COOKIE = "analects_session"
SESSION_SECONDS = 12 * 3600
BROWSER = "__browser__"         # the client a browser sign-in is recorded under
FRESH_SECONDS = 30


def available() -> bool:
    try:
        import datasette  # noqa: F401
    except ImportError:
        return False
    return True


def build(graph: Path, schema, store_factory, *, base_url: str = "/data/"):
    """Datasette over `graph`, served under `base_url`. Returns (datasette, app)."""
    from datasette.app import Datasette
    from datasette.plugins import pm

    from . import ds_plugin

    if not pm.has_plugin("analects"):
        pm.register(ds_plugin, name="analects")      # ids as links (D54)
    ds = Datasette(files=[str(graph)], metadata=metadata(graph, schema, store_factory,
                                                         base_url),
                   settings={"base_url": base_url, "allow_download": False,
                             "sql_time_limit_ms": 5000, "default_page_size": 50,
                             "allow_csv_stream": False})
    return ds, ds.app()


def metadata(graph: Path, schema, store_factory, base_url: str = "/data/") -> dict:
    """Rebuild what we believe if it is stale, then describe it (D51e, D54)."""
    from ..core.views import datasette_metadata, ensure

    store = store_factory()
    try:
        ensure(store, schema)          # the table and the v_<type> views, in the file
        return datasette_metadata(store, schema, Path(graph).stem, hide=("meta",),
                                  base=base_url)
    finally:
        store.close()


class Freshness:
    """Before a page reads the graph, rebuild what we believe and what the pages say
    about it — a newly saved query appears without a restart — at most every 30
    seconds."""

    def __init__(self, store_factory, schema, ds=None, graph: Path | None = None,
                 base_url: str = "/data/"):
        self.store_factory, self.schema = store_factory, schema
        self.ds, self.graph, self.base_url = ds, graph, base_url
        self.last = time.monotonic()        # `build` has just described it

    def __call__(self) -> None:
        if time.monotonic() - self.last < FRESH_SECONDS:
            return
        if self.graph is not None:
            # the owner may have recorded other packs since (D68)
            from ..core.config import graph_schema
            from ..packs.loader import PackError
            try:
                self.schema = graph_schema(self.graph)
            except PackError:
                pass                        # keep the packs that loaded before
        if self.ds is not None and self.graph is not None:
            # Datasette 0.65 keeps the metadata it was given here
            self.ds._metadata_local = metadata(self.graph, self.schema,
                                               self.store_factory, self.base_url)
        else:
            from ..core.views import ensure
            store = self.store_factory()
            try:
                ensure(store, self.schema)
            finally:
                store.close()
        self.last = time.monotonic()


def browse(graph: Path, schema, store_factory):
    """`analects views browse`: the same pages over a local graph, on this machine only,
    kept fresh on every request."""
    import anyio

    ds, app = build(graph, schema, store_factory, base_url="/")
    fresh = Freshness(store_factory, schema, ds, graph, "/")

    async def fresh_app(scope, receive, send):
        if scope["type"] == "http":
            await anyio.to_thread.run_sync(fresh)
        await app(scope, receive, send)
    return fresh_app
