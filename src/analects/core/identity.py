"""Identity decisions: which entities are the same, and which are known not to be.

Stored in `decisions`, staged and append-only like everything else (D20, D21):

    same_as         a_id was the same entity as b_id; b_id is kept. After merging,
                    reads of either show both entities' claims under b_id.
    unmerge         undoes a same_as (b_id = the same_as decision's id)
    different_from  a_id and b_id are NOT the same; the resolver never proposes
                    the pair again, and `analects dupes` skips it

A same_as is never merged in bulk: it waits for someone to merge it by id (hard
rule 4, D20b).
"""

from __future__ import annotations

from ..ids import new_id
from .store import Store, utcnow
from .writes import WriteError, WriteResult, _require_entity, _require_event


def _active_same_as(store: Store) -> list:
    """Merged same_as decisions that no merged unmerge has undone."""
    return store.query(
        "SELECT * FROM decisions d WHERE d.kind='same_as' AND d.status='merged' "
        "AND NOT EXISTS (SELECT 1 FROM decisions u WHERE u.kind='unmerge' "
        "AND u.b_id=d.id AND u.status='merged') ORDER BY d.merged_at")


def canonical(store: Store, entity_id: str) -> str:
    """Follow same_as decisions to the entity that was kept."""
    edges = {d.a_id: d.b_id for d in _active_same_as(store)}
    seen = set()
    while entity_id in edges and entity_id not in seen:
        seen.add(entity_id)
        entity_id = edges[entity_id]
    return entity_id


def members(store: Store, entity_id: str) -> list[str]:
    """The kept entity first, then every entity merged into it (transitively)."""
    kept = canonical(store, entity_id)
    merged_into: dict[str, list[str]] = {}
    for d in _active_same_as(store):
        merged_into.setdefault(d.b_id, []).append(d.a_id)
    out, queue = [kept], [kept]
    while queue:
        for child in merged_into.get(queue.pop(), []):
            if child not in out:
                out.append(child)
                queue.append(child)
    return out


def different(store: Store, a: str, b: str, *, settled: bool = False) -> bool:
    """Has someone recorded that these two are NOT the same? With `settled`, only
    a decision a person has merged counts: review still shows a staged one's pair
    (D33c, D53)."""
    ca, cb = canonical(store, a), canonical(store, b)
    status = "status='merged'" if settled else "status!='rejected'"
    return bool(store.query(
        f"SELECT 1 FROM decisions WHERE kind='different_from' AND {status} "
        "AND ((a_id=? AND b_id=?) OR (a_id=? AND b_id=?)) LIMIT 1", (ca, cb, cb, ca)))


def merge_entities(store: Store, *, merged_away: str, kept: str, from_event: str | None,
                   why: str | None = None, changeset_id: str | None = None) -> WriteResult:
    a, b = _require_entity(store, merged_away), _require_entity(store, kept)
    if a.type != b.type:
        raise WriteError(f"cannot merge a {a.type} into a {b.type}")
    if canonical(store, a.id) == canonical(store, b.id):
        raise WriteError(f"{a.id} and {b.id} are already the same entity")
    if different(store, a.id, b.id):
        raise WriteError(f"{a.id} and {b.id} are recorded as different entities "
                         f"(`analects not-same`); that decision would have to be rejected first")
    if from_event:
        _require_event(store, from_event)
    if not (from_event or why):
        raise WriteError("say why they are the same: --from <event> or --why \"...\"")
    decision_id = store.insert("decisions", {
        "id": new_id("decision"), "kind": "same_as", "a_id": a.id, "b_id": b.id,
        "why": why, "event_id": from_event,
        "changeset_id": changeset_id or store.open_changeset(),
        "status": "staged", "created_at": utcnow(), "merged_at": None,
    })
    return WriteResult(decision_id, "same_as", warnings=[
        "an entity merge waits for a human: `analects merge <id>` merges it; "
        "`analects merge --all` leaves it staged (hard rule 4)"])


def unmerge(store: Store, *, same_as_id: str, why: str,
            changeset_id: str | None = None) -> WriteResult:
    decision = store.get("decisions", same_as_id)
    if decision is None or decision.kind != "same_as" or decision.status != "merged":
        raise WriteError(f"{same_as_id} is not a merged entity merge")
    if not why:
        raise WriteError("say why the merge was wrong: --why \"...\"")
    decision_id = store.insert("decisions", {
        "id": new_id("decision"), "kind": "unmerge", "a_id": decision.a_id,
        "b_id": same_as_id, "why": why, "event_id": None,
        "changeset_id": changeset_id or store.open_changeset(),
        "status": "staged", "created_at": utcnow(), "merged_at": None,
    })
    return WriteResult(decision_id, "unmerge", warnings=[
        "an unmerge waits for a human, like a merge: `analects merge <id>`"])


def not_same(store: Store, *, a: str, b: str, why: str,
             changeset_id: str | None = None) -> WriteResult:
    ea, eb = _require_entity(store, a), _require_entity(store, b)
    if not why:
        raise WriteError("say why they differ: --why \"...\"")
    if canonical(store, ea.id) == canonical(store, eb.id):
        raise WriteError(f"{a} and {b} are currently merged; unmerge them first")
    ca, cb = canonical(store, ea.id), canonical(store, eb.id)
    earlier = store.query(
        "SELECT id FROM decisions WHERE kind='different_from' AND status!='rejected' "
        "AND ((a_id=? AND b_id=?) OR (a_id=? AND b_id=?)) LIMIT 1", (ca, cb, cb, ca))
    if earlier:
        # already decided — at creation, or by hand (D53): nothing new to say
        return WriteResult(earlier[0].id, "different_from", reused=True)
    decision_id = store.insert("decisions", {
        "id": new_id("decision"), "kind": "different_from", "a_id": ea.id, "b_id": eb.id,
        "why": why, "event_id": None,
        "changeset_id": changeset_id or store.open_changeset(),
        "status": "staged", "created_at": utcnow(), "merged_at": None,
    })
    return WriteResult(decision_id, "different_from")
