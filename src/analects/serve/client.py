"""Talking to a hosted peer from the command line: `analects peer login`, then calls (D51c).

A person's own graph keeps its leases locally (D47n). When their dataset names a
peer (`peer:` in dataset.yaml), claims go to the peer instead, so two people
sweeping or refreshing the same scope from their own machines never take the
same channel or task. Signing in is the same GitHub flow claude.ai uses: the CLI
registers as an OAuth client, opens the browser, and catches the redirect on a
localhost port. The token is kept in ~/.analects/peer/<host>.json, readable only by
its owner.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlencode, urlparse

from ..env import home as analects_home


class PeerError(RuntimeError):
    pass


def peer_url(dataset: Path | str | None) -> str | None:
    """The peer a dataset names, if any."""
    import yaml
    if not dataset:
        return None
    f = Path(dataset) / "dataset.yaml"
    if not f.exists():
        return None
    doc = yaml.safe_load(f.read_text()) or {}
    url = doc.get("peer")
    return str(url).rstrip("/") if url else None


class PeerClient:
    def __init__(self, url: str, home: Path | None = None):
        self.url = url.rstrip("/")
        home = home or analects_home()
        self.file = home / "peer" / f"{urlparse(self.url).netloc.replace(':', '_')}.json"

    # ------------------------------------------------------------ the file

    def _load(self) -> dict:
        return json.loads(self.file.read_text()) if self.file.exists() else {}

    def _save(self, doc: dict) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(doc, indent=1))
        os.chmod(self.file, 0o600)

    # --------------------------------------------------------------- login

    def login(self, *, open_browser: Callable[[str], object] = webbrowser.open,
              wait: float = 300) -> dict:
        import httpx2
        caught: dict = {}

        class Catch(BaseHTTPRequestHandler):
            def do_GET(self):                           # noqa: N802
                q = parse_qs(urlparse(self.path).query)
                caught.update({k: v[0] for k, v in q.items()})
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"<p>Signed in to analects. You can close this tab.</p>")

            def log_message(self, *a):                  # quiet
                pass
        server = HTTPServer(("127.0.0.1", 0), Catch)
        redirect = f"http://127.0.0.1:{server.server_address[1]}/callback"
        threading.Thread(target=server.handle_request, daemon=True).start()
        try:
            reg = httpx2.post(f"{self.url}/register", json={
                "client_name": "analects command line", "redirect_uris": [redirect],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"], "token_endpoint_auth_method": "none",
                "scope": "analects"}, timeout=30)
            reg.raise_for_status()
            client_id = reg.json()["client_id"]
            verifier = secrets.token_urlsafe(48)
            challenge = base64.urlsafe_b64encode(
                hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            state = secrets.token_urlsafe(16)
            open_browser(f"{self.url}/authorize?" + urlencode({
                "response_type": "code", "client_id": client_id, "redirect_uri": redirect,
                "code_challenge": challenge, "code_challenge_method": "S256",
                "state": state, "scope": "analects", "resource": f"{self.url}/mcp"}))
            deadline = time.monotonic() + wait
            while "code" not in caught and "error" not in caught:
                if time.monotonic() > deadline:
                    raise PeerError("no sign-in arrived: try again")
                time.sleep(0.05)
        finally:
            server.server_close()
        if caught.get("state") != state or "code" not in caught:
            raise PeerError(f"sign-in did not complete: {caught.get('error') or 'bad state'}")
        tok = httpx2.post(f"{self.url}/token", data={
            "grant_type": "authorization_code", "code": caught["code"],
            "redirect_uri": redirect, "client_id": client_id, "code_verifier": verifier,
            "resource": f"{self.url}/mcp"}, timeout=30)
        tok.raise_for_status()
        self._keep(tok.json(), client_id)
        return self.call("read", {"op": "whoami"})

    def _keep(self, body: dict, client_id: str) -> None:
        self._save({"client_id": client_id, "access_token": body["access_token"],
                    "refresh_token": body.get("refresh_token"),
                    "expires_at": time.time() + int(body.get("expires_in") or 3600) - 60})

    def _refresh(self) -> str:
        import httpx2
        doc = self._load()
        if not doc.get("refresh_token"):
            raise PeerError(f"not signed in to {self.url}: `analects peer login`")
        r = httpx2.post(f"{self.url}/token", data={
            "grant_type": "refresh_token", "refresh_token": doc["refresh_token"],
            "client_id": doc["client_id"]}, timeout=30)
        if r.status_code >= 400:
            raise PeerError(f"your sign-in to {self.url} has run out: `analects peer login`")
        self._keep(r.json(), doc["client_id"])
        return self._load()["access_token"]

    def token(self) -> str:
        doc = self._load()
        if not doc:
            raise PeerError(f"not signed in to {self.url}: `analects peer login`")
        if doc["expires_at"] < time.time():
            return self._refresh()
        return doc["access_token"]

    def logout(self) -> bool:
        doc = self._load()
        if not doc:
            return False
        try:
            import httpx2
            httpx2.post(f"{self.url}/revoke", data={"token": doc["refresh_token"],
                                                    "client_id": doc["client_id"]}, timeout=10)
        except Exception:                               # noqa: BLE001 - leave anyway
            pass
        self.file.unlink()
        return True

    # --------------------------------------------------------------- calls

    def call(self, tool: str, args: dict) -> dict:
        try:
            return asyncio.run(call(f"{self.url}/mcp", self.token(), tool, args))
        except PermissionError:
            return asyncio.run(call(f"{self.url}/mcp", self._refresh(), tool, args))


async def call(url: str, token: str, tool: str, args: dict) -> dict:
    """One tool call to an MCP server over streamable HTTP, as the token's owner."""
    import httpx2
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"},
                                  timeout=60) as http:
        probe = await http.post(url, json={"jsonrpc": "2.0", "id": 0, "method": "ping"},
                                headers={"Accept": "application/json, text/event-stream"})
        if probe.status_code == 401:
            raise PermissionError("the peer does not accept this sign-in")
        async with streamable_http_client(url, http_client=http) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                r = await session.call_tool(tool, args)
    return json.loads(r.content[0].text)
