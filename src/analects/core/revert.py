"""Undo a piece of work already merged (D49e).

A review queue that accepts fifty values at a keystroke will one day accept
fifty wrong ones. Nothing merged is edited or deleted (hard rule 2), so undoing
it is a decision like any other: `analects revert <changeset>` stages a `revert`
decision naming the changeset, and it waits for a person, as an entity merge
does. Merging it rejects every row the changeset merged — each rejection logged
as a review made "via revert", pointing at the decision — so every read already
treats the work as if it had been rejected, a rebuild replays it from those
reviews, and `analects trace` says who reverted what and why.

A revert is refused while work outside the changeset rests on it: a claim
citing one of its events, a relation to one of its entities. Those are named,
to be reverted first. A revert cannot itself be reverted (yet): stage the work
again instead.
"""

from __future__ import annotations

from ..ids import new_id
from .store import STAGED_TABLES, Store, utcnow
from .writes import WriteError


def resolve_target(store: Store, target: str) -> str:
    """A changeset id, or a bundle that carried one."""
    if store.get("changesets", target) is not None:
        return target
    row = store.db.execute("SELECT changeset_id FROM bundles WHERE id=?", (target,)).fetchone()
    if row and row[0]:
        return row[0]
    raise WriteError(f"{target!r} is not a changeset or a bundle this graph holds")


def merged_rows(store: Store, changeset_id: str) -> list[tuple[str, str]]:
    out = []
    for table in STAGED_TABLES:
        out += [(table, r[0]) for r in store.db.execute(
            f"SELECT id FROM {table} WHERE changeset_id=? AND status='merged' "
            "ORDER BY created_at, id", (changeset_id,))]
    return out


def revert_targets(store: Store, changeset_id: str) -> list[tuple[str, str]]:
    """The rows a revert rejects, or a WriteError naming what rests on them."""
    rows = merged_rows(store, changeset_id)
    if not rows:
        raise WriteError(f"{changeset_id} has nothing merged to revert")
    if any(t == "decisions" and store.get(t, i).kind == "revert" for t, i in rows):
        raise WriteError(f"{changeset_id} holds a revert; reverting a revert is not built — "
                         "stage the work again instead")
    ids = {i for _, i in rows}
    q = store.db.execute
    marks = ",".join("?" for _ in ids)
    outside = []
    outside += [f"claim {r[0]} cites event {r[1]}" for r in q(
        f"SELECT id, event_id FROM claims WHERE event_id IN ({marks}) AND status='merged' "
        "AND changeset_id!=?", (*ids, changeset_id))]
    outside += [f"claim {r[0]} is about entity {r[1]}" for r in q(
        f"SELECT id, entity_id FROM claims WHERE entity_id IN ({marks}) AND status='merged' "
        "AND changeset_id!=?", (*ids, changeset_id))]
    outside += [f"relation {r[0]} points at entity {r[1]}" for r in q(
        f"SELECT id, json_extract(value, '$.value') FROM claims WHERE json_extract(value, "
        f"'$.ref') = 1 AND json_extract(value, '$.value') IN ({marks}) AND status='merged' "
        "AND changeset_id!=?", (*ids, changeset_id))]
    for t in ("truths", "questions", "deferred"):
        outside += [f"{t[:-1] if t != 'deferred' else 'deferred item'} {r[0]} is about "
                    f"entity {r[1]}" for r in q(
                        f"SELECT id, entity_id FROM {t} WHERE entity_id IN ({marks}) "
                        "AND status='merged' AND changeset_id!=?", (*ids, changeset_id))]
    outside += [f"entity merge {r[0]} names {r[1]}" for r in q(
        f"SELECT id, a_id FROM decisions WHERE (a_id IN ({marks}) OR b_id IN ({marks})) "
        "AND status='merged' AND changeset_id!=?", (*ids, *ids, changeset_id))]
    if outside:
        shown = "\n  ".join(outside[:10])
        more = f"\n  … and {len(outside) - 10} more" if len(outside) > 10 else ""
        raise WriteError(f"other work rests on {changeset_id}; revert that first:\n  "
                         f"{shown}{more}")
    return rows


def stage_revert(store: Store, target: str, why: str) -> dict:
    """Stage a revert of a merged changeset; it waits for a person (D49e)."""
    if not why:
        raise WriteError("say why the work was wrong: --why \"...\"")
    cs_id = resolve_target(store, target)
    rows = revert_targets(store, cs_id)
    waiting = store.query("SELECT id FROM decisions WHERE kind='revert' AND a_id=? "
                          "AND status='staged'", (cs_id,))
    if waiting:
        raise WriteError(f"a revert of {cs_id} is already waiting: {waiting[0].id}")
    decision_id = store.insert("decisions", {
        "id": new_id("decision"), "kind": "revert", "a_id": cs_id, "b_id": None,
        "why": why, "event_id": None, "changeset_id": store.open_changeset(),
        "status": "staged", "created_at": utcnow(), "merged_at": None,
    })
    counts: dict[str, int] = {}
    for t, _ in rows:
        counts[t] = counts.get(t, 0) + 1
    cs = store.get("changesets", cs_id)
    return {"decision": decision_id, "changeset": cs_id, "label": cs.label,
            "rows": counts, "why": why}


def render_staged_revert(r: dict) -> str:
    rows = ", ".join(f"{n} {t}" for t, n in r["rows"].items())
    return (f"staged revert {r['decision']} of {r['changeset']}"
            + (f" “{r['label']}”" if r.get("label") else "")
            + f": {rows} would be rejected.\n"
            f"It waits for a person: `analects merge {r['decision']}` applies it.")


def apply_revert(store: Store, decision, review: dict) -> dict[str, int]:
    """Reject every row the reverted changeset merged, each logged via the revert."""
    from .writes import _dependents
    rows = revert_targets(store, decision.a_id)
    # anything still staged that rests on these goes with them, as with a rejection
    rows += [d for t, i in list(rows) for d in _dependents(store, t, i)]
    counts: dict[str, int] = {}
    done = set()
    for t, i in rows:
        if i in done:
            continue
        done.add(i)
        store.set_status(t, i, "rejected", {**review, "via": "revert", "root_id": decision.id,
                                            "why": decision.why})
        counts[t] = counts.get(t, 0) + 1
    return counts
