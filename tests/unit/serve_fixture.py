"""A hosted peer for tests: a dataset whose contributors sign in through a fake
GitHub, served by uvicorn on a free port (D51). Invented people (D29b)."""

from __future__ import annotations

import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx2
import yaml

from analects.core.bundles import dataset_init
from analects.core.contributors import keys_init
from analects.packs.loader import load_schema


class FakeGitHub:
    """GitHub's two answers: a token for a code, a login for a token. The code a
    test signs in with is `gh-<login>`."""

    async def exchange(self, code: str, redirect_uri: str) -> str:
        if not code.startswith("gh-"):
            raise PermissionError("bad code")
        return code

    async def login(self, token: str) -> str:
        return token.removeprefix("gh-")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_dataset(root: Path, packs: Path) -> dict:
    ds = root / "dataset"
    dataset_init(ds, load_schema(packs))
    subprocess.run(["git", "init", "-q", "-b", "main", str(ds)], check=True)
    keys = {h: keys_init(root / "keys" / h) for h in ("ann", "ben", "peer")}
    doc = {
        "contributors": {
            "ann": {"role": "maintainer", "github": "ann-gh", "keys": [keys["ann"]["public"]],
                    "agents": {"claude": {"scopes": ["*"]}, "scout": {"scopes": ["*"]}}},
            "ben": {"role": "researcher", "github": "ben-gh", "keys": [keys["ben"]["public"]],
                    "agents": {"claude": {"scopes": ["*"]}, "scout": {"scopes": ["*"]}}},
        },
        "peers": {"analects-host": {"key": keys["peer"]["public"], "url": "http://127.0.0.1"}},
        "probation_rows": 0,        # these tests are about the peer, not probation
    }
    (ds / "contributors.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))
    subprocess.run(["git", "-C", str(ds), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(ds), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-q", "-m", "init"], check=True)
    return {"dataset": ds, "peer_key": Path(keys["peer"]["private"])}


class Peer:
    """A running peer, and a way to sign in to it as someone."""

    def __init__(self, root: Path, packs: Path, monkeypatch):
        from analects.mcp import server as mcp_server
        from analects.serve.app import build_app
        from analects.serve.config import ServeConfig
        self.root = root
        made = make_dataset(root, packs)
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        # set, not deleted: monkeypatch records a variable only when it touches one,
        # and `prepare` sets these for the server's process — undo them after
        for var in ("ANALECTS_CONFIG", "ANALECTS_DB", "ANALECTS_DATASET", "ANALECTS_AS", "ANALECTS_ACTOR", "ANALECTS_PACKS"):
            monkeypatch.setenv(var, "")
        monkeypatch.setenv("ANALECTS_PACKS", str(packs))
        monkeypatch.setenv("ANALECTS_HOME", str(root / "home"))
        monkeypatch.setattr(mcp_server, "HOSTED", None)
        self.cfg = ServeConfig(url=self.url, graph=root / "peer" / "graph.db",
                               dataset=made["dataset"], state=root / "peer" / "serve.db",
                               port=self.port, peer="analects-host", peer_key=made["peer_key"],
                               github_web=f"{self.url}/fake-github", write_policy="auto")
        self.app = build_app(self.cfg, github=FakeGitHub())
        self._fake_github_routes()
        self.signing_in_as = "ann-gh"
        import uvicorn
        self.server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.port,
                                                    log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        for _ in range(200):
            if self.server.started:
                break
            time.sleep(0.05)

    def _fake_github_routes(self) -> None:
        from starlette.responses import RedirectResponse
        from starlette.routing import Route
        peer = self

        async def authorize(request):
            state = request.query_params["state"]
            return RedirectResponse(f"{peer.url}/oauth/github/callback?code=gh-"
                                    f"{peer.signing_in_as}&state={state}", status_code=302)
        self.app.router.routes.append(Route("/fake-github/login/oauth/authorize", authorize))

    def browser(self, url: str) -> None:
        """A person clicking through: follow every redirect, GitHub's included."""
        httpx2.get(url, follow_redirects=True, timeout=30)

    def client(self, login: str, wait: float = 20):
        from analects.serve.client import PeerClient
        self.signing_in_as = login
        c = PeerClient(self.url, home=self.root / "home" / login)
        c.login(open_browser=self.browser, wait=wait)
        return c

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)
