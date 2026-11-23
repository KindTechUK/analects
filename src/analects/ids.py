"""ULIDs: sortable ids that are assigned at STAGING time and never change.

That is what lets a staged claim cite a staged event (D4) — no temporary ids, no
renumbering on merge.
"""

from __future__ import annotations

import os
import time

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def _encode(value: int, length: int) -> str:
    out = []
    for _ in range(length):
        value, rem = divmod(value, 32)
        out.append(_CROCKFORD[rem])
    return "".join(reversed(out))


def ulid() -> str:
    ms = int(time.time() * 1000)
    return _encode(ms, 10) + _encode(int.from_bytes(os.urandom(10), "big"), 16)


PREFIXES = {
    "source": "src",
    "event": "ev",
    "entity": "en",
    "claim": "cl",
    "changeset": "cs",
    "decision": "dc",
    "deferred": "df",
    "question": "qn",
    "truth": "tr",
    "closure": "cz",
    "capture": "cap",
    "review": "rv",
    "coverage": "cv",
    "channel": "ch",
    "sweep": "sw",
    "candidate": "cd",
    "disposition": "dp",
    "instance": "in",
    "lease": "ls",
    "dismissal": "dm",
    "refresh": "rf",
    "attempt": "at",
    "judgement": "jg",
    "read": "rd",
    "usage": "us",
}


def new_id(kind: str) -> str:
    return f"{PREFIXES[kind]}_{ulid()}"


def kind_of(id_: str) -> str | None:
    prefix = id_.split("_", 1)[0]
    for kind, pfx in PREFIXES.items():
        if pfx == prefix:
            return kind
    return None
