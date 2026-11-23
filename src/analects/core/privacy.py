"""What never leaves this machine in text meant for someone else (D47f, D55).

Export has kept local rows out of a dataset since slice 22. A prompt is the other
way out: it is handed to a researcher, and a deep-research service is somebody
else's computer. So a prompt obeys the same rule as a bundle:

- rows kept local, and what cannot stand without them, are left out;
- local-only channels, and the candidates they turned up, are left out;
- the finished text is scanned for the person's `private_terms`, and refused on a
  hit, naming where, never printing it.

A local-only channel's own brief is the exception: it is for the person's own
agent, working that channel on this machine, and says so at the top.
"""

from __future__ import annotations

from .config import Config, load_config
from .store import Store


class PrivateError(ValueError):
    """Text about to leave mentions something the person marked private."""


def private_terms(cfg: Config | None = None) -> list[str]:
    """The person's own `private_terms`: always from their analects.yaml, never a
    dataset's, because a dataset is shared and the terms are the secret."""
    cfg = cfg or load_config()
    return [str(t) for t in (cfg.get("private_terms") or []) if str(t).strip()]


def withheld(store: Store) -> set[str]:
    """Ids that never appear in a prompt: kept-local rows and their dependents,
    local-only candidates, and the ids of local-only channels."""
    from .bundles import _local_ids
    out = set(_local_ids(store))
    q = store.db.execute
    out |= {r[0] for r in q("SELECT id FROM candidates WHERE local_only=1")}
    out |= {r[0] for r in q("SELECT id FROM channels WHERE local_only=1")}
    return out


def local_channels(store: Store, scope: str) -> set[str]:
    return {r[0] for r in store.db.execute(
        "SELECT name FROM channels WHERE scope=? AND local_only=1", (scope,))}


def scan(text: str, terms: list[str]) -> list[str]:
    """The private terms a text mentions, with the line each first appears on."""
    hits = []
    lines = text.splitlines()
    for term in terms:
        low = term.lower()
        for n, line in enumerate(lines, 1):
            if low in line.lower():
                hits.append(f"{term!r} on line {n}")
                break
    return hits


def refuse_private(text: str, what: str, cfg: Config | None = None) -> str:
    """Return the text, or refuse it if it mentions a private term (D47f)."""
    hits = scan(text, private_terms(cfg))
    if hits:
        raise PrivateError(
            f"{what} not written: it mentions terms your analects.yaml marks private "
            f"(private_terms): {', '.join(hits)}. Keep the row behind it local "
            "(`analects keep-local <id> --why`) or reword it.")
    return text
