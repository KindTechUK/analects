"""What is related to an entity, ranked (D50c).

A personalised PageRank from the entity over the relations we believe now: a
walker that keeps returning to where it started, over edges weighted by how
well each is sourced. What it visits most is what sits closest, by many short,
well-sourced routes rather than one. A hub — a regulator, a big utility — is
reached from everywhere, so its rank is divided by the square root of its degree,
as a crowded node is discounted in a path search (D40d).

It is computed, never stored, and never evidence: each result comes with the
shortest route that makes it related, and the route's hops cite claims.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

from ..packs.loader import Schema
from .config import Config, load_config
from .store import Store, clock_date

RESTART = 0.15
ITERATIONS = 50


class RelatedError(ValueError):
    pass


def related(store: Store, schema: Schema, entity_id: str, *, limit: int = 10,
            edges: list[str] | None = None, type_name: str | None = None,
            cfg: Config | None = None, on: date | None = None) -> dict[str, Any]:
    from .identity import canonical
    from .paths import find_paths
    from .views import ensure
    cfg = cfg or load_config()
    on = on or clock_date()
    ensure(store, schema, cfg=cfg, on=on)
    start = canonical(store, entity_id)
    if type_name:
        schema.entity(type_name)
    graph: dict[str, dict[str, float]] = defaultdict(dict)
    rows = store.db.execute(
        "SELECT entity_id, object_id, property, score FROM current_values "
        "WHERE kind='relation' AND standing='current' AND object_id IS NOT NULL")
    for a, b, prop, score in rows:
        if edges and prop not in edges:
            continue
        b = canonical(store, b)
        if a == b:
            continue
        w = max(score or 0.0, 0.05)
        graph[a][b] = max(graph[a].get(b, 0.0), w)
        graph[b][a] = max(graph[b].get(a, 0.0), w)
    types = {r[0]: (r[1], r[2]) for r in store.db.execute(
        "SELECT DISTINCT entity_id, type, name FROM current_values")}
    label = types.get(start, (None, start))[1]
    if start not in graph:
        return {"entity": start, "name": label, "results": [], "nodes": len(graph),
                "note": "it has no current relations to walk from"}

    rank = _ppr(graph, start)
    scored = []
    for node, r in rank.items():
        if node == start or r <= 0:
            continue
        t, name = types.get(node, (None, node))
        if type_name and t != type_name:
            continue
        scored.append((r / len(graph[node]) ** 0.5, r, node, t, name))
    scored.sort(key=lambda x: (-x[0], x[4] or ""))
    top = scored[:limit]
    best = top[0][0] if top else 1.0
    results = []
    for adjusted, raw, node, t, name in top:
        found = find_paths(store, schema, start, node, max_hops=4, limit=1, cfg=cfg, on=on)
        route = found.paths[0] if found.paths else None
        results.append({
            "id": node, "name": name, "type": t,
            "score": round(adjusted / best, 3),
            "links": len(graph[node]),
            "route": _route(label, route) if route else None,
            "hops": route.length if route else None,
        })
    return {"entity": start, "name": label, "results": results, "nodes": len(graph),
            "edges": edges, "type": type_name}


def _ppr(graph: dict[str, dict[str, float]], start: str) -> dict[str, float]:
    rank = {start: 1.0}
    out_weight = {n: sum(nbrs.values()) for n, nbrs in graph.items()}
    for _ in range(ITERATIONS):
        nxt: dict[str, float] = defaultdict(float)
        nxt[start] += RESTART
        for node, r in rank.items():
            total = out_weight.get(node)
            if not total:
                nxt[start] += (1 - RESTART) * r
                continue
            for nbr, w in graph[node].items():
                nxt[nbr] += (1 - RESTART) * r * w / total
        rank = dict(nxt)
    return rank


def _route(start_label: str, path) -> str:
    parts = [start_label]
    for h in path.hops:
        parts.append(f"—{h.name}→ {h.to_label}" if h.reads_forward
                     else f"←{h.name}— {h.to_label}")
    return " ".join(parts)


def render_related(r: dict) -> str:
    head = f"related to {r['name']}" + (f" (edges: {', '.join(r['edges'])})"
                                        if r.get("edges") else "") \
        + (f" (type: {r['type']})" if r.get("type") else "")
    lines = [head + " — computed from current relations, not evidence"]
    if not r["results"]:
        lines.append(f"  nothing: {r.get('note') or 'no other entity is reached'}")
        return "\n".join(lines)
    for n, x in enumerate(r["results"], 1):
        lines.append(f"  {n:>2}. {x['name']}  [{x['type']}]  {x['score']:.2f}"
                     + (f"  ({x['links']} links)" if x["links"] > 1 else ""))
        if x["route"]:
            lines.append(f"      {x['route']}")
    return "\n".join(lines)
