"""How two entities are connected, if they are.

Three slices in a row ended on a connection nobody could ask about. Slice 9 left
a data centre and a grid connection side by side with no way to ask whether they
meet. Slice 10 put an MP's declared donor and a company register entry on one
node and left the join invisible unless you read both pages. The graph held the
chain the whole time; nothing could walk it.

`analects path A B` walks it. Each hop is an edge, and an edge is a claim (D9b), so a
path is a chain of claims — every hop carries its own evidence, its own dates and
its own confidence, and the walk reuses `relation_state` rather than reading the
claims table itself. That reuse is the point: a path that disagreed with what
`analects get` shows on the same entity would be a bug with a UI.

And one thing it insists on saying. **A crowded node is not a connection.**
Eighty-three MPs voted in one division, so any two of them are two hops apart,
through hops that are individually true and well sourced. Scoring cannot tell
that route from a real one; what separates them is the width of the node in the
middle, so the walk measures it and says so (D40d).

Three things this deliberately does not do.

**It does not multiply.** A four-hop path of 0.8s is not "0.41 connected" — that
number is unfalsifiable and it makes every long chain look worthless regardless
of what it is made of. A chain holds only if every link holds, so what is
reported is the WEAKEST hop, named (D40). That is the one a researcher can go and
check, which is the only thing the number is for.

**It does not walk what the graph does not believe.** Retracted, expired,
rumoured and projected edges are not traversed, by exactly the rule that keeps
them out of `current` (D40b). A path through a rumour is a rumour, and it would
read as a fact. `--as-of` walks the graph as it stood on a date; `--include-
rumoured` opts the rumours back in and marks every hop that is one.

**It does not rank.** Where several shortest paths exist, all of them are
returned, up to `limit`. Two independent routes between the same pair is a
finding, not a tie to be broken.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from ..packs.loader import Schema
from .claims import relation_state
from .config import Config, load_config
from .identity import canonical
from .scoring import ScoredValue
from .store import Store
from .values import as_label

#: Far enough to cross two packs (person → interest → company → connection) and
#: short enough that the answer still reads as an explanation.
DEFAULT_MAX_HOPS = 4
#: A hub — a party with 400 members, an operator with 5,000 sites — is expensive
#: to expand. The walk stops rather than hanging, and says that it stopped.
DEFAULT_MAX_VISITS = 4000
#: Above this many neighbours, an intermediate node is a room rather than a
#: link, and the route through it is disclosed as such (D40d).
CROWDED = 12


@dataclass
class Hop:
    """One edge, read in the direction the walk crossed it."""

    edge: str                       # as the entity reads it: `donor`, `← person.made`
    direction: str                  # "out" | "in"
    from_id: str
    to_id: str
    to_label: str
    to_type: str
    value: ScoredValue
    rumoured: bool = False

    @property
    def score(self) -> float:
        return self.value.score

    @property
    def sources(self) -> int:
        return self.value.independent_sources

    @property
    def attributes(self) -> dict:
        return self.value.stored.get("attributes") or {}

    @property
    def reads_forward(self) -> bool:
        """Does the edge's name read naturally from this end?

        `display_name` hands back the pack's alias when the entity has a word for
        an incoming edge — a person `declared` an interest — and `← type.edge`
        when it does not. So the name itself says which way it reads, and the
        arrow follows the reader rather than the storage direction.
        """
        return not self.edge.startswith("←")

    @property
    def name(self) -> str:
        return self.edge[1:].strip() if self.edge.startswith("←") else self.edge

    @property
    def arrow(self) -> str:
        return "──▶" if self.reads_forward else "◀──"


@dataclass
class PathView:
    """One route from one entity to another."""

    start_id: str
    start_label: str
    start_type: str
    hops: list[Hop] = field(default_factory=list)

    @property
    def length(self) -> int:
        return len(self.hops)

    @property
    def end_id(self) -> str:
        return self.hops[-1].to_id if self.hops else self.start_id

    @property
    def weakest(self) -> Hop | None:
        """The hop the whole chain rests on (D40)."""
        return min(self.hops, key=lambda h: h.score) if self.hops else None

    @property
    def score(self) -> float:
        return self.weakest.score if self.weakest else 1.0

    @property
    def rumoured(self) -> bool:
        return any(h.rumoured for h in self.hops)

    def entity_ids(self) -> list[str]:
        return [self.start_id] + [h.to_id for h in self.hops]

    def json(self) -> dict:
        return {
            "start": {"id": self.start_id, "label": self.start_label,
                      "type": self.start_type},
            "hops": [{"edge": h.edge, "direction": h.direction, "to": h.to_id,
                      "label": h.to_label, "type": h.to_type,
                      "score": round(h.score, 3), "sources": h.sources,
                      "rumoured": h.rumoured,
                      **({"attributes": h.attributes} if h.attributes else {})}
                     for h in self.hops],
            "length": self.length,
            "score": round(self.score, 3),
            "weakest": self.weakest.name if self.weakest else None,
        }


@dataclass
class PathResult:
    """What the search found, and how hard it looked when it found nothing."""

    start_id: str
    start_label: str
    end_id: str
    end_label: str
    paths: list[PathView] = field(default_factory=list)
    max_hops: int = DEFAULT_MAX_HOPS
    visited: int = 0
    exhausted: bool = True          # False when the visit budget stopped the walk
    as_of: str | None = None
    known_at: str | None = None
    include_rumoured: bool = False
    #: how many entities each node the walk expanded currently reaches (D40d)
    degree: dict[str, int] = field(default_factory=dict)
    max_degree: int | None = None
    blocked: int = 0                # nodes the hub limit refused to route through

    def json(self) -> dict:
        return {"start": self.start_id, "end": self.end_id,
                "paths": [p.json() for p in self.paths],
                "max_hops": self.max_hops, "visited": self.visited,
                "exhausted": self.exhausted,
                "degree": {k: v for k, v in self.degree.items()
                           if any(k in p.entity_ids() for p in self.paths)},
                "blocked_by_max_degree": self.blocked}


def _neighbours(store: Store, schema: Schema, entity_id: str, cfg: Config, *,
                as_of: str | None, known_at: str | None, include_rumoured: bool,
                on: date | None = None,
                ) -> list[tuple[str, str, ScoredValue, bool]]:
    """Every entity this one currently reaches: (edge, direction, value, rumoured).

    Built from `relation_state`, so retraction, expiry, `--as-of`, merged
    identity and scoring are the entity view's, not a second implementation of
    them (D40b).
    """
    entity = store.get("entities", entity_id)
    if entity is None:
        return []
    out_edges, in_edges = relation_state(store, schema, entity_id, entity.type, cfg,
                                         as_of=as_of, known_at=known_at, on=on)
    best: dict[tuple[str, str, str], tuple[str, str, ScoredValue, bool]] = {}
    for direction, states in (("out", out_edges), ("in", in_edges)):
        for edge, state in states.items():
            # Every shape an edge can take. A dated edge — a vote cast, an
            # interest declared — is filed under `events` rather than `values`
            # (D18e), and it connects two entities exactly as firmly as a
            # standing one does. Missing those made the walk blind to the two
            # biggest edge sets in the politics pack.
            live = [(v, False) for v in state.values]
            live += [(v, False) for v in state.events]
            live += [(v, False) for v in state.periods.values()]
            if state.current is not None:
                live.append((state.current, False))
            if include_rumoured:
                live += [(v, True) for v in state.rumours]
            for value, rumoured in live:
                target = str(value.stored.get("value"))
                key = (edge, direction, target)
                # one account per neighbour: two conflicting records of the same
                # vote are one connection, at the better-evidenced score
                if key not in best or value.score > best[key][2].score:
                    best[key] = (edge, direction, value, rumoured)
    return list(best.values())


def find_paths(store: Store, schema: Schema, start: str, end: str, *,
               max_hops: int = DEFAULT_MAX_HOPS, limit: int = 3,
               cfg: Config | None = None, as_of: str | None = None,
               known_at: str | None = None, include_rumoured: bool = False,
               max_visits: int = DEFAULT_MAX_VISITS,
               max_degree: int | None = None,
               on: date | None = None) -> PathResult:
    """The shortest routes from `start` to `end`, all of them, up to `limit`.

    Breadth first, so the first depth that reaches the target is the shortest —
    and every route at that depth is returned, because two independent routes
    between the same pair is a finding (D40).
    """
    from .relations import entity_label

    cfg = cfg or load_config()
    start, end = canonical(store, start), canonical(store, end)
    result = PathResult(
        start_id=start, start_label=entity_label(store, start, schema),
        end_id=end, end_label=entity_label(store, end, schema),
        max_hops=max_hops, as_of=as_of, known_at=known_at,
        include_rumoured=include_rumoured, max_degree=max_degree)
    start_row = store.get("entities", start)
    here = PathView(start, result.start_label,
                    start_row.type if start_row else "?")
    if start == end:
        result.paths = [here]
        result.visited = 1
        return result

    frontier: list[PathView] = [here]
    seen: set[str] = {start}
    for _ in range(max_hops):
        reached: list[PathView] = []
        nxt: dict[str, PathView] = {}
        for path in frontier:
            if result.visited >= max_visits:
                result.exhausted = False
                break
            result.visited += 1
            neighbours = _neighbours(store, schema, path.end_id, cfg, as_of=as_of,
                                     known_at=known_at, on=on,
                                     include_rumoured=include_rumoured)
            # How crowded is this node? Two MPs who voted in the same division
            # are two of six hundred, and that is not a connection (D40d).
            degree = len({canonical(store, str(v.stored.get("value")))
                          for _, _, v, _ in neighbours})
            result.degree[path.end_id] = degree
            if max_degree is not None and path.hops and degree > max_degree:
                result.blocked += 1
                continue
            for edge, direction, value, rumoured in neighbours:
                other = canonical(store, str(value.stored.get("value")))
                if other in seen and other != end:
                    continue
                if other in {h.to_id for h in path.hops} or other == path.start_id:
                    continue                      # never walk back through itself
                target = store.get("entities", other)
                hop = Hop(edge=edge, direction=direction, from_id=path.end_id,
                          to_id=other, to_label=value.stored.get("label") or other,
                          to_type=target.type if target else "?", value=value,
                          rumoured=rumoured)
                grown = PathView(path.start_id, path.start_label, path.start_type,
                                 [*path.hops, hop])
                if other == end:
                    reached.append(grown)
                elif other not in nxt:
                    nxt[other] = grown
        if reached:
            # every route of this length, weakest link first: the one to check
            reached.sort(key=lambda p: -p.score)
            result.paths = reached[:limit]
            return result
        if not result.exhausted:
            return result
        seen |= set(nxt)
        frontier = list(nxt.values())
        if not frontier:
            return result
    return result


def render_paths(result: PathResult, schema: Schema) -> str:
    """The chain, one hop per line, with the link it rests on named."""
    lines = [f"{as_label(result.start_label)}  →  {as_label(result.end_label)}"]
    when = []
    if result.as_of:
        when.append(f"as of {result.as_of}")
    if result.known_at:
        when.append(f"as known at {result.known_at}")
    if when:
        lines[0] += f"   ({', '.join(when)})"

    if not result.paths:
        lines.append("")
        lines.append(_nothing(result))
        return "\n".join(lines)

    if result.paths and not result.paths[0].hops:
        lines.append("  the same entity")
        return "\n".join(lines)

    for n, path in enumerate(result.paths, 1):
        lines.append("")
        header = f"  {path.length} hop{'s' if path.length != 1 else ''}"
        if len(result.paths) > 1:
            header = f"  route {n} of {len(result.paths)} — {path.length} hops"
        lines.append(header)
        label = as_label(path.start_label)
        lines.append(f"    {label}  [{path.start_type}]")
        weakest = path.weakest
        for hop in path.hops:
            mark = " ← weakest link" if hop is weakest else ""
            rumour = "  rumoured" if hop.rumoured else ""
            attrs = ("  " + ", ".join(f"{k}={v}" for k, v in hop.attributes.items())
                     if hop.attributes else "")
            lines.append(f"      {hop.arrow} {hop.name}{attrs}{rumour}   "
                         f"({hop.score:.2f}, {hop.sources} "
                         f"source{'s' if hop.sources != 1 else ''}){mark}")
            crowd = ""
            if hop is not path.hops[-1]:
                degree = result.degree.get(hop.to_id)
                if degree and degree > CROWDED:
                    crowd = f"   — {degree - 1} others reach it the same way"
            lines.append(f"    {as_label(hop.to_label)}  [{hop.to_type}]{crowd}")
        if weakest is not None:
            lines.append(f"    the chain holds only as well as `{weakest.name}` "
                         f"does: {weakest.score:.2f} from {weakest.sources} "
                         f"source{'s' if weakest.sources != 1 else ''}")
        if path.rumoured:
            lines.append("    a hop here is rumoured, so the connection is too")
        crowded = [h for h in path.hops[:-1]
                   if (result.degree.get(h.to_id) or 0) > CROWDED]
        if crowded:
            worst = max(crowded, key=lambda h: result.degree[h.to_id])
            lines.append(
                f"    this route runs through a crowded node, so read it as "
                f"shared participation rather than a link: "
                f"{as_label(worst.to_label)} reaches "
                f"{result.degree[worst.to_id]} entities, and any two of them "
                f"meet here. `--max-degree` refuses to route through one.")
    return "\n".join(lines)


def _nothing(result: PathResult) -> str:
    """"No path" is an answer, and it has to say how hard it looked (D40c)."""
    hops = f"{result.max_hops} hop{'s' if result.max_hops != 1 else ''}"
    if not result.exhausted:
        return (f"  no connection found, but the search stopped early: it visited "
                f"{result.visited} entities and gave up before it ran out of graph. "
                f"Raise --max-visits, or narrow the question.")
    visited = (f"{result.visited} entities" if result.visited != 1
               else "1 entity")
    # What did NOT get walked is half the answer: a connection can be absent
    # because nobody wrote it down, or because it ended (D40b, D40c).
    other = []
    if not result.as_of:
        other.append("an edge that has ended is not a current connection — "
                     "`--as-of <date>` asks how they were connected then")
    if not result.include_rumoured:
        other.append("rumoured edges were not walked; `--include-rumoured` "
                     "walks them, marked")
    if result.blocked:
        other.append(f"{result.blocked} node(s) were skipped for reaching more "
                     f"than {result.max_degree} entities; raise `--max-degree` "
                     f"to route through them")
    tail = "".join(f"\n  · {line}" for line in other)
    return (f"  no connection within {hops}: nothing the graph currently believes "
            f"links these two, across {visited}. A connection someone can see and "
            f"the graph cannot is a missing relation — write it with `analects add "
            f"relation`, citing the source that states it.{tail}")
