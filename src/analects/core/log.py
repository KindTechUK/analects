"""`analects log`: who contributed what, and where (D47p).

Read from the working graph, which after `analects pull` holds everyone's work. For
each contributor, and each agent acting for them: the changesets they opened,
what became of the rows in them, the decisions they made on other people's
rows, where they looked (sweeps, by channel) and what they found (candidates, by
disposition), and any channel they are sweeping now.

Names are those the changesets declare; in a dataset with contributors listed,
bundles are signed, so what arrived by pull is who it says (D47g).
"""

from __future__ import annotations

import json
from collections import defaultdict

from .store import STAGED_TABLES, Store, utcnow
from .who import matches


def _key(contributor: str | None, agent: str | None) -> tuple[str, str]:
    return (contributor or "unknown", agent or "")


def _blank() -> dict:
    return {"changesets": 0, "rows": {"merged": 0, "rejected": 0, "staged": 0},
            "decided": {"merged": 0, "rejected": 0}, "sweeps": 0, "channels": {},
            "candidates": {}, "sweeping": []}


def build_log(store: Store, *, scope: str | None = None, by: str | None = None,
              since: str | None = None, registry=None) -> dict:
    q = store.db.execute
    stats: dict[tuple[str, str], dict] = defaultdict(_blank)

    def wanted(contributor, agent, when: str | None, where: str | None = None,
               scoped: bool = True) -> bool:
        if by and not matches(by, contributor, agent):
            return False
        if since and (when or "") < since:
            return False
        if scope and scoped and where != scope:
            return False
        return True

    owners: dict[str, tuple[str, str]] = {}
    for cs in q("SELECT * FROM changesets ORDER BY opened_at, id"):
        owners[cs["id"]] = _key(cs["contributor"], cs["agent"])
        if not wanted(cs["contributor"], cs["agent"], cs["opened_at"], cs["scope"]):
            continue
        s = stats[owners[cs["id"]]]
        s["changesets"] += 1
        for table in STAGED_TABLES:
            for status, n in q(f"SELECT status, COUNT(*) FROM {table} WHERE changeset_id=? "
                               "GROUP BY status", (cs["id"],)):
                s["rows"][status] = s["rows"].get(status, 0) + n

    scopes = {cs_id: sc for cs_id, sc in q("SELECT id, scope FROM changesets")}
    for r in q("SELECT contributor, agent, action, changeset_id, created_at FROM reviews"):
        if owners.get(r["changeset_id"]) == _key(r["contributor"], r["agent"]):
            continue                    # deciding your own work is counted with it
        if not wanted(r["contributor"], r["agent"], r["created_at"],
                      scopes.get(r["changeset_id"])):
            continue
        s = stats[_key(r["contributor"], r["agent"])]
        s["decided"][r["action"]] = s["decided"].get(r["action"], 0) + 1

    for sw in q("SELECT * FROM sweeps ORDER BY created_at, id"):
        if not wanted(sw["contributor"], sw["agent"], sw["created_at"], sw["scope"]):
            continue
        s = stats[_key(sw["contributor"], sw["agent"])]
        s["sweeps"] += 1
        for item in json.loads(sw["checked"]):
            s["channels"][f"{sw['scope']}/{item['channel']}"] = sw["created_at"]

    latest = {}
    for d in q("SELECT candidate_id, disposition FROM dispositions ORDER BY created_at, id"):
        latest[d["candidate_id"]] = d["disposition"]
    for c in q("SELECT c.id, c.scope, c.created_at, cs.contributor, cs.agent FROM candidates c "
               "LEFT JOIN changesets cs ON cs.id = c.changeset_id ORDER BY c.created_at"):
        if not wanted(c["contributor"], c["agent"], c["created_at"], c["scope"]):
            continue
        s = stats[_key(c["contributor"], c["agent"])]
        disposition = latest.get(c["id"], "open")
        s["candidates"][disposition] = s["candidates"].get(disposition, 0) + 1

    now = utcnow()
    for ls in q("SELECT * FROM leases WHERE released_at IS NULL AND expires_at > ? "
                "ORDER BY claimed_at", (now,)):
        if not wanted(ls["contributor"], ls["agent"], ls["claimed_at"], ls["scope"]):
            continue
        stats[_key(ls["contributor"], ls["agent"])]["sweeping"].append(
            {"channel": f"{ls['scope']}/{ls['channel']}", "until": ls["expires_at"]})

    people: dict[str, dict] = {}
    for (handle, agent), s in sorted(stats.items()):
        person = people.setdefault(handle, {
            "handle": handle, "role": registry.role(handle) if registry else None,
            "self": None, "agents": {}})
        if agent:
            person["agents"][agent] = s
        else:
            person["self"] = s
    return {"scope": scope, "by": by, "since": since, "contributors": list(people.values())}


def _line(s: dict) -> list[str]:
    parts = [f"{s['changesets']} changeset(s)"] if s["changesets"] else []
    rows = s["rows"]
    total = sum(rows.values())
    if total:
        parts.append(f"{total} row(s): " + ", ".join(
            f"{rows[k]} {label}" for k, label in (("merged", "merged"),
                                                  ("rejected", "rejected"),
                                                  ("staged", "waiting")) if rows.get(k)))
    decided = s["decided"]
    if any(decided.values()):
        parts.append("decided others' rows: " + ", ".join(
            f"{n} {k}" for k, n in sorted(decided.items()) if n))
    lines = [" · ".join(parts)] if parts else []
    if s["sweeps"]:
        lines.append(f"swept {s['sweeps']} time(s): " + ", ".join(
            f"{ch} ({when[:10]})" for ch, when in sorted(s["channels"].items())))
    if s["candidates"]:
        lines.append(f"found {sum(s['candidates'].values())} candidate(s): " + ", ".join(
            f"{n} {k}" for k, n in sorted(s["candidates"].items())))
    for lease in s["sweeping"]:
        lines.append(f"sweeping {lease['channel']} now, until "
                     f"{lease['until'][:16].replace('T', ' ')}")
    return lines


def render_log(log: dict) -> str:
    head = "log" + "".join(f" {k} {log[k]}" for k in ("scope", "by", "since") if log.get(k))
    lines = [head]
    if not log["contributors"]:
        return head + "\n  nothing yet."
    for person in log["contributors"]:
        role = f"  ({person['role']})" if person.get("role") else ""
        lines.append(f"{person['handle']}{role}")
        if person["self"]:
            lines += [f"    {l}" for l in _line(person["self"])]
        for agent, s in sorted(person["agents"].items()):
            lines.append(f"  {person['handle']}/{agent}")
            lines += [f"    {l}" for l in _line(s)]
    return "\n".join(lines)
