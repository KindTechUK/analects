"""What a hosted peer runs with: `analects-serve.yaml`, and secrets from the environment.

    url: https://analects.example.org       # where people reach it; the OAuth issuer
    host: 127.0.0.1
    port: 8765
    graph: /data/graph.db             # the peer's own graph
    dataset: /data/dataset            # a clone of the dataset repository
    state: /data/serve.db             # sign-in clients, codes and tokens
    peer: analects-host                     # its name under `peers:` in contributors.yaml
    publish: {repo: owner/analects-data, base: main}
    pull_minutes: 10
    write_policy: confirm
    fetch: off
    private_terms: []

Secrets never go in the file: GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET (the OAuth
app people sign in through), ANALECTS_PEER_KEY (the path of the peer's ssh signing
key) and GITHUB_TOKEN_PUBLISH (pushes branches and opens pull requests).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import yaml


class ServeError(ValueError):
    pass


@dataclass
class ServeConfig:
    url: str
    graph: Path
    dataset: Path
    state: Path
    host: str = "127.0.0.1"
    port: int = 8765
    peer: str | None = None
    peer_key: Path | None = None
    github_client_id: str | None = None
    github_client_secret: str | None = None
    github_web: str = "https://github.com"
    github_api: str = "https://api.github.com"
    publish_repo: str | None = None
    publish_base: str = "main"
    publish_token: str | None = None
    pull_minutes: int = 10
    write_policy: str = "confirm"
    fetch: str = "off"
    private_terms: list[str] = field(default_factory=list)
    packs: Path | None = None
    data: bool = True               # Datasette at /data, behind sign-in (D51e)

    @property
    def netloc(self) -> str:
        return urlparse(self.url).netloc

    @classmethod
    def load(cls, path: Path | str, env: dict | None = None) -> "ServeConfig":
        env = os.environ if env is None else env
        path = Path(path)
        doc = yaml.safe_load(path.read_text()) or {}
        base = path.parent

        def p(key, default=None):
            v = doc.get(key, default)
            return (base / v).resolve() if v and not Path(v).is_absolute() else \
                (Path(v) if v else None)
        for key in ("url", "graph", "dataset"):
            if not doc.get(key):
                raise ServeError(f"{path}: `{key}:` is required")
        publish = doc.get("publish") or {}
        cfg = cls(
            url=str(doc["url"]).rstrip("/"), graph=p("graph"), dataset=p("dataset"),
            state=p("state", "serve.db"), host=str(doc.get("host", "127.0.0.1")),
            port=int(doc.get("port", 8765)), peer=doc.get("peer"),
            peer_key=Path(key) if (key := env.get("ANALECTS_PEER_KEY") or env.get("KG_PEER_KEY")) else None,
            github_client_id=env.get("GITHUB_CLIENT_ID"),
            github_client_secret=env.get("GITHUB_CLIENT_SECRET"),
            github_web=str(doc.get("github_web", "https://github.com")).rstrip("/"),
            github_api=str(doc.get("github_api", "https://api.github.com")).rstrip("/"),
            publish_repo=publish.get("repo"), publish_base=publish.get("base", "main"),
            publish_token=env.get("GITHUB_TOKEN_PUBLISH"),
            pull_minutes=int(doc.get("pull_minutes", 10)),
            write_policy=str(doc.get("write_policy", "confirm")),
            fetch=str(doc.get("fetch", "off")),
            private_terms=[str(t) for t in doc.get("private_terms") or []],
            packs=p("packs"), data=bool(doc.get("data", True)))
        for key in ("secret", "token", "client_secret"):
            if key in doc or key in publish:
                raise ServeError(f"{path}: put secrets in the environment, not the file "
                                 f"({key})")
        return cfg

    def analects_yaml(self) -> str:
        """The settings every request runs under: the server's, never a person's."""
        return yaml.safe_dump({"write_policy": self.write_policy, "fetch": self.fetch,
                               "private_terms": self.private_terms,
                               "dataset": str(self.dataset)}, sort_keys=False)
