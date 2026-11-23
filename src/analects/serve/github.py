"""Signing in to a hosted peer with GitHub (D51b).

The peer is an OAuth authorization server of its own — claude.ai and `analects peer
login` register with it, send people to its /authorize and trade codes at its
/token — and it hands the one question it cannot answer, "who is this?", to
GitHub. The flow:

    client ──/authorize──▶ peer ──redirect──▶ GitHub login
    GitHub ──/oauth/github/callback──▶ peer: GitHub's code → GitHub login
         → the handle `contributors.yaml` lists with that `github:` login
         → the peer's own code ──redirect──▶ client ──/token──▶ access token

An access token's subject is the analects handle. A login no contributor lists is
refused: only people the dataset names get in. Removing someone from
`contributors.yaml` stops their tokens working on the next call.
"""

from __future__ import annotations

from typing import Any, Protocol
from urllib.parse import urlencode

from mcp.server.auth.provider import (AccessToken, AuthorizationCode, AuthorizationParams,
                                      RefreshToken, TokenError, construct_redirect_uri)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from .tokens import ACCESS_SECONDS, REFRESH_SECONDS, TokenStore

SCOPE = "analects"
CALLBACK = "/oauth/github/callback"


class GitHub(Protocol):
    async def exchange(self, code: str, redirect_uri: str) -> str: ...
    async def login(self, token: str) -> str: ...


class GitHubHttp:
    """The real thing, over HTTP. Tests pass a fake with the same two methods."""

    def __init__(self, client_id: str, client_secret: str, web: str, api: str):
        self.client_id, self.client_secret, self.web, self.api = \
            client_id, client_secret, web, api

    async def exchange(self, code: str, redirect_uri: str) -> str:
        import httpx2
        async with httpx2.AsyncClient(timeout=20) as http:
            r = await http.post(f"{self.web}/login/oauth/access_token",
                                data={"client_id": self.client_id,
                                      "client_secret": self.client_secret,
                                      "code": code, "redirect_uri": redirect_uri},
                                headers={"Accept": "application/json"})
            r.raise_for_status()
            body = r.json()
        if "access_token" not in body:
            raise PermissionError(body.get("error_description") or "GitHub refused the code")
        return body["access_token"]

    async def login(self, token: str) -> str:
        import httpx2
        async with httpx2.AsyncClient(timeout=20) as http:
            r = await http.get(f"{self.api}/user",
                               headers={"Authorization": f"Bearer {token}",
                                        "Accept": "application/vnd.github+json"})
            r.raise_for_status()
            return r.json()["login"]


class GitHubAuthProvider:
    """`OAuthAuthorizationServerProvider` for the MCP SDK, with GitHub as the
    identity behind it and `contributors.yaml` as the list of who may enter."""

    def __init__(self, tokens: TokenStore, github: GitHub, *, url: str, client_id: str,
                 web: str, registry):
        self.tokens = tokens
        self.github = github
        self.url = url.rstrip("/")
        self.client_id = client_id
        self.web = web.rstrip("/")
        self.registry = registry            # () -> Registry | None, read on every use

    # ------------------------------------------------------------- clients

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        info = self.tokens.get_client(client_id)
        return OAuthClientInformationFull.model_validate(info) if info else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        self.tokens.put_client(client_info.client_id,
                               client_info.model_dump(mode="json", exclude_none=True))

    # --------------------------------------------------------- authorizing

    async def authorize(self, client: OAuthClientInformationFull,
                        params: AuthorizationParams) -> str:
        state = self.tokens.start_login(client.client_id, params.model_dump(mode="json"))
        return self.github_url(state)

    def github_url(self, state: str) -> str:
        query = urlencode({"client_id": self.client_id, "redirect_uri": self.callback_url,
                           "state": state, "scope": "read:user", "allow_signup": "false"})
        return f"{self.web}/login/oauth/authorize?{query}"

    def browser_login(self, next_path: str) -> str:
        """Sign-in for a page (/data): the same GitHub round trip, ending in a
        session cookie rather than a code for an OAuth client (D51e)."""
        from .data import BROWSER
        return self.github_url(self.tokens.start_login(BROWSER, {"next": next_path}))

    @property
    def callback_url(self) -> str:
        return f"{self.url}{CALLBACK}"

    async def finish(self, code: str | None,
                     state: str | None) -> tuple[str, str | None, str | None]:
        """GitHub has sent the person back: (where to redirect them, None, session)
        when they may enter — `session` set for a page's sign-in — or ("", why not,
        None) when they may not."""
        from .data import BROWSER, SESSION_SECONDS
        pending = self.tokens.finish_login(state or "")
        if pending is None:
            return "", "this sign-in has expired or was already used; start again", None
        client_id, params = pending
        if not code:
            return "", "GitHub did not sign you in", None
        try:
            login = await self.github.login(await self.github.exchange(code, self.callback_url))
        except Exception as exc:            # noqa: BLE001 - reported to the person
            return "", f"GitHub sign-in failed: {exc}", None
        registry = self.registry()
        handle = registry.by_github(login) if registry else None
        if handle is None:
            return "", (f"GitHub account {login!r} is not a listed contributor of this "
                        "dataset: ask a maintainer to add `github: " + login + "` under your "
                        "handle in contributors.yaml"), None
        if client_id == BROWSER:
            session, _ = self.tokens.mint("session", BROWSER, handle, [SCOPE], None,
                                          SESSION_SECONDS)
            nxt = str(params.get("next") or "/data/")
            return (nxt if nxt.startswith("/data") else "/data/"), None, session
        ours, _ = self.tokens.put_code(client_id, handle, params)
        return construct_redirect_uri(str(params["redirect_uri"]), code=ours,
                                      state=params.get("state")), None, None

    def session_handle(self, session: str | None) -> str | None:
        """Who a page's session cookie belongs to, if they are still listed."""
        if not session:
            return None
        row = self.tokens.get_token(session, "session")
        return row["handle"] if row and self._listed(row["handle"]) else None

    async def load_authorization_code(self, client: OAuthClientInformationFull,
                                      authorization_code: str) -> AuthorizationCode | None:
        row = self.tokens.get_code(authorization_code)
        if not row or row["client_id"] != client.client_id:
            return None
        p = row["params"]
        return AuthorizationCode(code=authorization_code, scopes=p.get("scopes") or [SCOPE],
                                 expires_at=row["expires_at"], client_id=row["client_id"],
                                 code_challenge=p["code_challenge"],
                                 redirect_uri=p["redirect_uri"],
                                 redirect_uri_provided_explicitly=p[
                                     "redirect_uri_provided_explicitly"],
                                 resource=p.get("resource"), subject=row["handle"])

    async def exchange_authorization_code(self, client: OAuthClientInformationFull,
                                          authorization_code: AuthorizationCode) -> OAuthToken:
        self.tokens.drop_code(authorization_code.code)
        return self._pair(client.client_id, authorization_code.subject,
                          authorization_code.scopes, authorization_code.resource)

    def _pair(self, client_id: str, handle: str | None, scopes: list[str],
              resource: str | None) -> OAuthToken:
        if not handle:
            raise TokenError("invalid_grant", "no one signed in")
        access, _ = self.tokens.mint("access", client_id, handle, scopes, resource,
                                     ACCESS_SECONDS)
        refresh, _ = self.tokens.mint("refresh", client_id, handle, scopes, resource,
                                      REFRESH_SECONDS)
        return OAuthToken(access_token=access, token_type="Bearer", expires_in=ACCESS_SECONDS,
                          scope=" ".join(scopes), refresh_token=refresh)

    # -------------------------------------------------------------- tokens

    async def load_refresh_token(self, client: OAuthClientInformationFull,
                                 refresh_token: str) -> RefreshToken | None:
        row = self.tokens.get_token(refresh_token, "refresh")
        if not row or row["client_id"] != client.client_id or not self._listed(row["handle"]):
            return None
        return RefreshToken(token=refresh_token, client_id=row["client_id"],
                            scopes=row["scopes"], expires_at=row["expires_at"],
                            resource=row["resource"], subject=row["handle"])

    async def exchange_refresh_token(self, client: OAuthClientInformationFull,
                                     refresh_token: RefreshToken,
                                     scopes: list[str]) -> OAuthToken:
        self.tokens.revoke(refresh_token.token)            # rotate
        return self._pair(client.client_id, refresh_token.subject,
                          scopes or refresh_token.scopes, refresh_token.resource)

    async def load_access_token(self, token: str) -> AccessToken | None:
        row = self.tokens.get_token(token, "access")
        if not row or not self._listed(row["handle"]):
            return None
        return AccessToken(token=token, client_id=row["client_id"], scopes=row["scopes"],
                           expires_at=row["expires_at"], resource=row["resource"],
                           subject=row["handle"])

    async def verify_token(self, token: str) -> AccessToken | None:
        return await self.load_access_token(token)

    async def revoke_token(self, token: Any) -> None:
        self.tokens.revoke(token.token)

    def _listed(self, handle: str) -> bool:
        """Removed from contributors.yaml: no longer signed in, from the next call."""
        registry = self.registry()
        return bool(registry and handle in registry.people)
