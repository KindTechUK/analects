"""The peer's sign-in state: registered clients, pending logins, codes and tokens.

Kept in its own SQLite file, apart from the graph: none of it is research, none
of it is exported. Tokens are stored hashed, so a copy of the file does not sign
anyone in.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from pathlib import Path

ACCESS_SECONDS = 3600
REFRESH_SECONDS = 30 * 24 * 3600
CODE_SECONDS = 300
LOGIN_SECONDS = 600

SCHEMA = """
CREATE TABLE IF NOT EXISTS clients (client_id TEXT PRIMARY KEY, info TEXT NOT NULL,
                                    created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS logins (state TEXT PRIMARY KEY, client_id TEXT NOT NULL,
                                   params TEXT NOT NULL, expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS codes (code TEXT PRIMARY KEY, client_id TEXT NOT NULL,
                                  handle TEXT NOT NULL, params TEXT NOT NULL,
                                  expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (hash TEXT PRIMARY KEY, kind TEXT NOT NULL,
                                   client_id TEXT NOT NULL, handle TEXT NOT NULL,
                                   scopes TEXT NOT NULL, resource TEXT,
                                   expires_at REAL, revoked INTEGER NOT NULL DEFAULT 0,
                                   created_at REAL NOT NULL);
"""


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_secret() -> str:
    return secrets.token_urlsafe(32)


class TokenStore:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, check_same_thread=False, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    # -------------------------------------------------------------- clients

    def get_client(self, client_id: str) -> dict | None:
        row = self.db.execute("SELECT info FROM clients WHERE client_id=?",
                              (client_id,)).fetchone()
        return json.loads(row["info"]) if row else None

    def put_client(self, client_id: str, info: dict) -> None:
        self.db.execute("INSERT OR REPLACE INTO clients VALUES (?,?,?)",
                        (client_id, json.dumps(info), time.time()))
        self.db.commit()

    # --------------------------------------------------------------- logins

    def start_login(self, client_id: str, params: dict) -> str:
        state = new_secret()
        self.db.execute("INSERT INTO logins VALUES (?,?,?,?)",
                        (state, client_id, json.dumps(params), time.time() + LOGIN_SECONDS))
        self.db.commit()
        return state

    def finish_login(self, state: str) -> tuple[str, dict] | None:
        row = self.db.execute("SELECT * FROM logins WHERE state=?", (state,)).fetchone()
        self.db.execute("DELETE FROM logins WHERE state=?", (state,))
        self.db.commit()
        if not row or row["expires_at"] < time.time():
            return None
        return row["client_id"], json.loads(row["params"])

    # ---------------------------------------------------------------- codes

    def put_code(self, client_id: str, handle: str, params: dict) -> tuple[str, float]:
        code = new_secret()
        expires = time.time() + CODE_SECONDS
        self.db.execute("INSERT INTO codes VALUES (?,?,?,?,?)",
                        (code, client_id, handle, json.dumps(params), expires))
        self.db.commit()
        return code, expires

    def get_code(self, code: str) -> dict | None:
        row = self.db.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
        if not row or row["expires_at"] < time.time():
            return None
        return {**dict(row), "params": json.loads(row["params"])}

    def drop_code(self, code: str) -> None:
        self.db.execute("DELETE FROM codes WHERE code=?", (code,))
        self.db.commit()

    # --------------------------------------------------------------- tokens

    def mint(self, kind: str, client_id: str, handle: str, scopes: list[str],
             resource: str | None, seconds: int) -> tuple[str, int]:
        token = new_secret()
        expires = int(time.time() + seconds)
        self.db.execute("INSERT INTO tokens(hash, kind, client_id, handle, scopes, resource, "
                        "expires_at, created_at) VALUES (?,?,?,?,?,?,?,?)",
                        (_hash(token), kind, client_id, handle, json.dumps(scopes), resource,
                         expires, time.time()))
        self.db.commit()
        return token, expires

    def get_token(self, token: str, kind: str) -> dict | None:
        row = self.db.execute("SELECT * FROM tokens WHERE hash=? AND kind=?",
                              (_hash(token), kind)).fetchone()
        if not row or row["revoked"] or (row["expires_at"] and row["expires_at"] < time.time()):
            return None
        return {**dict(row), "scopes": json.loads(row["scopes"])}

    def revoke(self, token: str) -> None:
        self.db.execute("UPDATE tokens SET revoked=1 WHERE hash=?", (_hash(token),))
        self.db.commit()

    def revoke_handle(self, handle: str) -> int:
        cur = self.db.execute("UPDATE tokens SET revoked=1 WHERE handle=? AND revoked=0",
                              (handle,))
        self.db.commit()
        return cur.rowcount
