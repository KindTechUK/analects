"""The peer sends its people's work to the dataset: a branch and a pull request
per person, signed by the peer for them (D51d).

    pull the dataset's base branch
    for each person with work the dataset does not hold:
        a branch peer/<handle>/<stamp> off the base
        export that person's changesets and decisions, signed by the peer
        commit, push, open a pull request
    back to the base branch

CI verifies the bundles as it would anyone's, and a maintainer merges. Until
then the peer remembers what it sent, so the next publish does not send it again.
"""

from __future__ import annotations

import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Callable

from ..core.bundles import BundleError, export, pull
from ..core.store import Store, utcnow
from ..packs.loader import Schema
from .config import ServeConfig, ServeError

SENT = """CREATE TABLE IF NOT EXISTS sent (id TEXT PRIMARY KEY, branch TEXT NOT NULL,
          pr TEXT, sent_at TEXT NOT NULL)"""


def _git(dataset: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(dataset), *args], capture_output=True, text=True)
    if r.returncode:
        raise ServeError(f"git {' '.join(args)}: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.strip()


def _sent(cfg: ServeConfig) -> sqlite3.Connection:
    db = sqlite3.connect(cfg.state, timeout=10)
    db.execute(SENT)
    return db


def open_pr(cfg: ServeConfig, branch: str, title: str, body: str) -> str | None:
    """A pull request on the dataset's repository, when the peer has a token for it."""
    if not (cfg.publish_repo and cfg.publish_token):
        return None
    import httpx2
    r = httpx2.post(f"{cfg.github_api}/repos/{cfg.publish_repo}/pulls",
                    json={"title": title, "head": branch, "base": cfg.publish_base,
                          "body": body},
                    headers={"Authorization": f"Bearer {cfg.publish_token}",
                             "Accept": "application/vnd.github+json"}, timeout=30)
    r.raise_for_status()
    return r.json().get("html_url")


def _push_url(cfg: ServeConfig) -> str:
    if cfg.publish_repo and cfg.publish_token:
        return (f"https://x-access-token:{cfg.publish_token}@"
                f"{cfg.github_web.split('://', 1)[1]}/{cfg.publish_repo}.git")
    return "origin"


def publish(store: Store, schema: Schema, cfg: ServeConfig, *,
            pr: Callable[[ServeConfig, str, str, str], str | None] = open_pr) -> dict:
    if not (cfg.peer and cfg.peer_key):
        raise ServeError("the peer needs `peer:` in analects-serve.yaml and ANALECTS_PEER_KEY to sign")
    ds = cfg.dataset
    base = cfg.publish_base
    remote = bool(_git(ds, "remote"))
    if remote:
        _git(ds, "fetch", "origin", base)
        _git(ds, "checkout", "-q", base)
        _git(ds, "merge", "-q", "--ff-only", f"origin/{base}")
    else:
        _git(ds, "checkout", "-q", base)
    try:
        pulled = pull(store, schema, ds, git=False)
    except BundleError as exc:
        raise ServeError(f"the dataset does not load: {exc}") from exc
    db = _sent(cfg)
    already = {r[0] for r in db.execute("SELECT id FROM sent")}
    owners = sorted({r[0] for r in store.db.execute(
        "SELECT DISTINCT contributor FROM changesets WHERE contributor IS NOT NULL")})
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    out = []
    # two passes: a decision on someone else's work can only follow that work, so
    # it goes out once their bundle has (D51d)
    rounds = [(owner, n) for n in (1, 2) for owner in owners]
    for owner, n in rounds:
        branch = f"peer/{owner}/{stamp}" + (f"-{n}" if n > 1 else "")
        _git(ds, "checkout", "-q", "-B", branch, f"origin/{base}" if remote else base)
        try:
            r = export(store, schema, ds, owner=owner, already=already,
                       peer={"name": cfg.peer, "key": str(cfg.peer_key), "via": "github"},
                       terms=cfg.private_terms)
        except BundleError as exc:
            _git(ds, "checkout", "-q", base)
            _git(ds, "branch", "-q", "-D", branch)
            out.append({"owner": owner, "error": str(exc)})
            continue
        if not r["written"]:
            _git(ds, "checkout", "-q", base)
            _git(ds, "branch", "-q", "-D", branch)
            continue
        _git(ds, "add", "-A")
        n = len(r["written"])
        title = f"analects: {n} bundle(s) from {owner}, via the peer {cfg.peer}"
        _git(ds, "-c", f"user.name=analects peer {cfg.peer}", "-c", "user.email=peer@analects.invalid",
             "commit", "-q", "-m", title)
        url = None
        if remote:
            _git(ds, "push", "-q", _push_url(cfg), f"{branch}:{branch}")
            body = "\n".join(f"- {w['id']} {w['kind']}: {w.get('intent') or ''} "
                             f"({w['rows']} rows, {w['reviews']} reviews)" for w in r["written"])
            url = pr(cfg, branch, title, body + f"\n\nSigned by the peer {cfg.peer} for "
                     f"{owner}, who signed in through GitHub (D51d).")
        ids = {w["changeset"] for w in r["written"] if w.get("changeset")}
        ids |= {rid for w in r["written"] for rid in w.get("review_ids") or []}
        db.executemany("INSERT OR IGNORE INTO sent VALUES (?,?,?,?)",
                       [(i, branch, url, utcnow()) for i in ids])
        db.commit()
        already |= ids
        _git(ds, "checkout", "-q", base)
        out.append({"owner": owner, "branch": branch, "bundles": n, "pr": url})
    db.close()
    return {"pulled": len(pulled.get("pulled") or []),
            "sent": out,
            "text": "\n".join(f"{o['owner']}: " + (o.get("error") or
                                                    f"{o['bundles']} bundle(s) on {o['branch']}"
                                                    + (f" — {o['pr']}" if o.get("pr") else ""))
                              for o in out) or "nothing new to send"}
