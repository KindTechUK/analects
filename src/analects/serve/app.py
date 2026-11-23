"""`analects serve`: the MCP tools over streamable HTTP, behind GitHub sign-in (D51).

The four tools are the ones `analects mcp` serves over stdio — the same handlers, so
the surfaces cannot drift — with three differences, all in `mcp.server`:
whoever signed in is who writes (D51b), no call may name a file on the host, and
ops that act on the host's copy of the dataset are for maintainers.
"""

from __future__ import annotations

import os
from pathlib import Path

from ..core.contributors import Registry
from ..env import clear
from .config import ServeConfig, ServeError
from .github import CALLBACK, SCOPE, GitHub, GitHubAuthProvider, GitHubHttp
from .tokens import TokenStore


def prepare(cfg: ServeConfig) -> None:
    """Point every analects call in this process at the peer's own files and settings:
    never at whoever runs it, never at a personal ~/.analects/analects.yaml."""
    if not cfg.dataset.exists():
        raise ServeError(f"no dataset at {cfg.dataset}: clone the dataset repository there")
    cfg.graph.parent.mkdir(parents=True, exist_ok=True)
    settings = cfg.state.with_name("analects-serve.settings.yaml")
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(cfg.analects_yaml())
    # Both names, old $KG_ too, so nothing set by whoever runs it stands in (D69).
    for name in ("CONFIG", "DB", "DATASET", "PACKS", "AS", "ACTOR"):
        clear(name)
    os.environ["ANALECTS_CONFIG"] = str(settings)
    os.environ["ANALECTS_DB"] = str(cfg.graph)
    os.environ["ANALECTS_DATASET"] = str(cfg.dataset)
    if cfg.packs:
        os.environ["ANALECTS_PACKS"] = str(cfg.packs)
    elif (cfg.dataset / "packs").exists():
        os.environ["ANALECTS_PACKS"] = str(cfg.dataset / "packs")


def build_app(cfg: ServeConfig, *, github: GitHub | None = None):
    """The Starlette app: /mcp, the OAuth endpoints, the GitHub callback, /healthz."""
    from mcp.server.auth.settings import (AuthSettings, ClientRegistrationOptions,
                                          RevocationOptions)
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.requests import Request
    from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

    from ..mcp import server as mcp_server
    from .publish import publish

    prepare(cfg)
    if github is None:
        if not (cfg.github_client_id and cfg.github_client_secret):
            raise ServeError("set GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET: the GitHub OAuth "
                             "app people sign in through")
        github = GitHubHttp(cfg.github_client_id, cfg.github_client_secret, cfg.github_web,
                            cfg.github_api)
    tokens = TokenStore(cfg.state)
    provider = GitHubAuthProvider(tokens, github, url=cfg.url,
                                  client_id=cfg.github_client_id or "test",
                                  web=cfg.github_web,
                                  registry=lambda: Registry.load(cfg.dataset))
    mcp_server.HOSTED = mcp_server.Hosted(
        graph=cfg.graph, dataset=cfg.dataset,
        publish=lambda store, schema: publish(store, schema, cfg))
    server = mcp_server.build_server(
        auth=AuthSettings(issuer_url=cfg.url, resource_server_url=f"{cfg.url}/mcp",
                          client_registration_options=ClientRegistrationOptions(
                              enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]),
                          revocation_options=RevocationOptions(enabled=True),
                          required_scopes=[SCOPE],
                          # it issues tokens for itself alone: a token is this peer's or
                          # it is unknown to it, whatever resource the client named
                          validate_token_resource=False),
        auth_server_provider=provider)

    @server.custom_route(CALLBACK, methods=["GET"])
    async def github_callback(request: Request):
        target, problem, session = await provider.finish(request.query_params.get("code"),
                                                         request.query_params.get("state"))
        if problem:
            return HTMLResponse(_page("Not signed in", problem), status_code=403)
        response = RedirectResponse(target, status_code=302)
        if session:
            from .data import SESSION_COOKIE, SESSION_SECONDS
            response.set_cookie(SESSION_COOKIE, session, max_age=SESSION_SECONDS,
                                path="/data", httponly=True, samesite="lax",
                                secure=cfg.url.startswith("https://"))
        return response

    @server.custom_route("/healthz", methods=["GET"])
    async def healthz(request: Request):
        return JSONResponse({"ok": True, "graph": cfg.graph.name,
                             "dataset": cfg.dataset.name})

    hosts = sorted({cfg.netloc, f"127.0.0.1:{cfg.port}", f"localhost:{cfg.port}"})
    app = server.streamable_http_app(transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True, allowed_hosts=hosts,
        allowed_origins=[cfg.url, "https://claude.ai", "https://claude.com"]))
    app.state.analects_provider = provider
    app.state.analects_tokens = tokens
    if not cfg.data:
        return app
    return DataGate(app, cfg, provider)


class DataGate:
    """Everything under /data goes to Datasette, for a signed-in person; everything
    else to the MCP app, unchanged (D51e)."""

    def __init__(self, app, cfg: ServeConfig, provider: GitHubAuthProvider):
        self.app, self.cfg, self.provider = app, cfg, provider
        self.state = app.state
        self.router = app.router
        self._data = None
        self._fresh = None

    def _store(self):
        from ..core.store import open_store
        return open_store(self.cfg.graph, wal=True)

    def _datasette(self):
        if self._data is None:
            from ..core import config as kgcfg
            from . import data
            schema = kgcfg.graph_schema(self.cfg.graph)
            ds, self._data = data.build(self.cfg.graph, schema, self._store)
            self._fresh = data.Freshness(self._store, schema, ds, self.cfg.graph)
        return self._data

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not (path == "/data" or path.startswith("/data/")):
            return await self.app(scope, receive, send)
        import anyio
        from starlette.requests import Request
        from starlette.responses import HTMLResponse, RedirectResponse
        from . import data
        request = Request(scope, receive)
        if path in ("/data/login", "/data/login/"):
            target = request.query_params.get("next") or "/data/"
            return await RedirectResponse(self.provider.browser_login(target),
                                          status_code=302)(scope, receive, send)
        session = request.cookies.get(data.SESSION_COOKIE)
        if path in ("/data/logout", "/data/logout/"):
            if session:
                self.provider.tokens.revoke(session)
            response = HTMLResponse(_page("Signed out", "You are signed out of /data."))
            response.delete_cookie(data.SESSION_COOKIE, path="/data")
            return await response(scope, receive, send)
        if not data.available():
            return await HTMLResponse(_page("Not installed", "This peer has no Datasette: "
                                            "install analects with the `serve` extra."),
                                      status_code=501)(scope, receive, send)
        if self.provider.session_handle(session) is None:
            wanted = path + (f"?{scope['query_string'].decode()}"
                             if scope.get("query_string") else "")
            return await RedirectResponse(f"/data/login?next={_quote(wanted)}",
                                          status_code=302)(scope, receive, send)
        ds = self._datasette()
        await anyio.to_thread.run_sync(self._fresh)
        return await ds(scope, receive, send)


def _quote(text: str) -> str:
    from urllib.parse import quote
    return quote(text, safe="")


def _page(title: str, body: str) -> str:
    import html
    return (f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title>"
            f"<body style='font:16px system-ui;max-width:40em;margin:3em auto;padding:0 1em'>"
            f"<h1>{html.escape(title)}</h1><p>{html.escape(body)}</p></body>")


def serve(config: Path | str) -> None:                # pragma: no cover - runs a server
    import threading
    import uvicorn
    cfg = ServeConfig.load(config)
    app = build_app(cfg)
    if cfg.pull_minutes:
        threading.Thread(target=_pull_loop, args=(cfg,), daemon=True).start()
    uvicorn.run(app, host=cfg.host, port=cfg.port)


def _pull_loop(cfg: ServeConfig) -> None:           # pragma: no cover - a timer
    import time
    from ..core import config as kgcfg
    from ..core.bundles import BundleError, pull
    from ..core.store import open_store
    while True:
        time.sleep(cfg.pull_minutes * 60)
        try:
            store = open_store(cfg.graph, wal=True)
            pull(store, kgcfg.graph_schema(cfg.graph), cfg.dataset, git=True)
            store.close()
        except (BundleError, OSError) as exc:
            print(f"analects serve: pull failed: {exc}", flush=True)
