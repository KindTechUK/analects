"""Notes on the graph that are not claims: compiled truth, deferred items, questions.

None of these is evidence. Compiled truth is an analyst's synthesis, labelled as
inference wherever it is shown (D14b). A deferred item is something that could
not be placed (D14c). A question is something that needs answering but is not a
fact to store (D14a). All three are staged like any other write, and closing a
deferred item or a question is a new staged row, never an edit.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..ids import new_id
from .store import Row, Store, utcnow
from .writes import WriteError, WriteResult, _require_entity, _require_event

DEFER_REASONS = ("no_site", "unsourced", "ambiguous_entity", "missing_entity",
                 "unread_source", "out_of_scope")


# ------------------------------------------------------------ compiled truth


def set_truth(store: Store, *, entity_id: str, text: str,
              changeset_id: str | None = None) -> WriteResult:
    _require_entity(store, entity_id)
    text = " ".join(text.split())
    if not text:
        raise WriteError("compiled truth needs text: 2-6 sentences, an analyst's view")
    warnings = []
    sentences = [s for s in text.replace("?", ".").replace("!", ".").split(".") if s.strip()]
    if len(sentences) > 6:
        warnings.append(f"compiled truth is {len(sentences)} sentences; aim for 2-6 — "
                        f"it is read at the start of every session")
    truth_id = store.insert("truths", {
        "id": new_id("truth"),
        "entity_id": entity_id,
        "text": text,
        "changeset_id": changeset_id or store.open_changeset(),
        "status": "staged",
        "created_at": utcnow(),
        "merged_at": None,
    })
    return WriteResult(truth_id, "truth", warnings=warnings)


@dataclass
class Truth:
    row: Row
    newer_claims: int           # merged claims on the entity since this truth merged
    unseen: list = field(default_factory=list)   # claims its writer had not seen (D47o)

    @property
    def text(self) -> str:
        return self.row.text

    @property
    def updated(self) -> str:
        return (self.row.merged_at or self.row.created_at)[:10]


def _ids(store: Store, entity_id: str) -> list[str]:
    from .identity import members
    return members(store, entity_id)


def latest_truth(store: Store, entity_id: str) -> Truth | None:
    ids = _ids(store, entity_id)
    marks = ",".join("?" for _ in ids)
    rows = store.query(
        f"SELECT * FROM truths WHERE entity_id IN ({marks}) AND status='merged' "
        f"ORDER BY merged_at DESC, created_at DESC LIMIT 1", ids)
    if not rows:
        return None
    truth = rows[0]
    # A claim staged in the truth's own changeset is one it was written with, even
    # if the merge happened to apply it a moment later (D52).
    newer = store.query(
        f"SELECT COUNT(*) AS n FROM claims WHERE entity_id IN ({marks}) "
        f"AND status='merged' AND merged_at > ? AND changeset_id != ?",
        (*ids, truth.merged_at, truth.changeset_id))[0].n
    from .heads import unseen_claims
    return Truth(truth, newer, unseen_claims(store, truth.data, ids))


# ------------------------------------------------------------------ deferred


def defer(store: Store, *, text: str, reason: str, source_url: str | None = None,
          entity_id: str | None = None, changeset_id: str | None = None) -> WriteResult:
    if reason not in DEFER_REASONS:
        raise WriteError(f"unknown reason {reason!r}. Use one of: {', '.join(DEFER_REASONS)}")
    if not text.strip():
        raise WriteError("say what is being deferred")
    if entity_id:
        _require_entity(store, entity_id)
    text = " ".join(text.split())

    open_same = [r for r in open_deferred(store, entity_id) if r.text == text]
    open_same += [r for r in store.query(
        "SELECT * FROM deferred WHERE status='staged' AND text=?", (text,))]
    if open_same:
        # The same thing, still not dealt with. Asking twice does not make it
        # two questions — and an import that runs weekly would otherwise stack
        # up a copy of every unresolved call it has ever made (D31d).
        return WriteResult(open_same[0].id, "deferred", reused=True)

    defer_id = store.insert("deferred", {
        "id": new_id("deferred"),
        "text": text,
        "reason": reason,
        "source_url": source_url,
        "entity_id": entity_id,
        "changeset_id": changeset_id or store.open_changeset(),
        "status": "staged",
        "created_at": utcnow(),
        "merged_at": None,
    })
    return WriteResult(defer_id, "deferred")


def open_deferred(store: Store, entity_id: str | None = None, *,
                  unattached: bool = False) -> list[Row]:
    """Merged deferred items with no merged closure.

    With `entity_id`, those attached to it; with `unattached`, those attached to
    nothing (the global list); with neither, all of them.
    """
    sql = ("SELECT * FROM deferred d WHERE d.status='merged' AND NOT EXISTS "
           "(SELECT 1 FROM closures c WHERE c.target_id=d.id AND c.status='merged')")
    params: list = []
    if entity_id:
        ids = _ids(store, entity_id)
        sql += f" AND d.entity_id IN ({','.join('?' for _ in ids)})"
        params.extend(ids)
    elif unattached:
        sql += " AND d.entity_id IS NULL"
    return store.query(sql + " ORDER BY d.created_at", params)


# ----------------------------------------------------------------- questions


def ask(store: Store, *, entity_id: str, text: str,
        changeset_id: str | None = None) -> WriteResult:
    _require_entity(store, entity_id)
    if not text.strip():
        raise WriteError("ask a question")
    question_id = store.insert("questions", {
        "id": new_id("question"),
        "entity_id": entity_id,
        "text": " ".join(text.split()),
        "changeset_id": changeset_id or store.open_changeset(),
        "status": "staged",
        "created_at": utcnow(),
        "merged_at": None,
    })
    return WriteResult(question_id, "question")


def open_questions(store: Store, entity_id: str | None = None) -> list[Row]:
    sql = ("SELECT * FROM questions q WHERE q.status='merged' AND NOT EXISTS "
           "(SELECT 1 FROM closures c WHERE c.target_id=q.id AND c.status='merged')")
    params: list = []
    if entity_id:
        ids = _ids(store, entity_id)
        sql += f" AND q.entity_id IN ({','.join('?' for _ in ids)})"
        params.extend(ids)
    return store.query(sql + " ORDER BY q.created_at", params)


# ------------------------------------------------------------------ closures


def close(store: Store, *, target_id: str, kind: str, into_id: str | None = None,
          event_id: str | None = None, why: str | None = None,
          changeset_id: str | None = None) -> WriteResult:
    """Resolve a deferred item, answer a question, or drop either."""
    table = "deferred" if target_id.startswith("df_") else \
        "questions" if target_id.startswith("qn_") else None
    if table is None:
        raise WriteError(f"{target_id} is neither a deferred item (df_…) nor a "
                         f"question (qn_…)")
    target = store.get(table, target_id)
    if target is None or target.status == "rejected":
        raise WriteError(f"no open {table[:-1] if table == 'questions' else 'deferred item'} "
                         f"{target_id}")
    already = store.query("SELECT 1 FROM closures WHERE target_id=? AND status!='rejected'",
                          (target_id,))
    if already:
        raise WriteError(f"{target_id} is already closed (or has a staged closure)")

    if kind == "resolved":
        if table != "deferred":
            raise WriteError("a question is answered, not resolved: use `analects answer`")
        if not into_id:
            raise WriteError("say what it was resolved into: --into <claim or entity id>")
        if not (store.get("claims", into_id) or store.get("entities", into_id)):
            raise WriteError(f"{into_id} is neither a claim nor an entity")
    elif kind == "answered":
        if table != "questions":
            raise WriteError("a deferred item is resolved or dropped, not answered")
        if not event_id:
            raise WriteError("an answer cites the event that answers it: --from <event>")
        _require_event(store, event_id)
    elif kind == "dropped":
        if not why:
            raise WriteError("say why it is being dropped: --why \"...\"")
    else:
        raise WriteError(f"unknown closure {kind!r}")

    closure_id = store.insert("closures", {
        "id": new_id("closure"),
        "target_id": target_id,
        "kind": kind,
        "into_id": into_id,
        "event_id": event_id,
        "why": why,
        "changeset_id": changeset_id or store.open_changeset(),
        "status": "staged",
        "created_at": utcnow(),
        "merged_at": None,
    })
    return WriteResult(closure_id, "closure")
