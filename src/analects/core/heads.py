"""What a writer had not seen (D47o).

A compiled truth, or a contribution, is written against the graph its author had
at the time. Once several people's work meets in one graph, "written before N
claims merged" is not enough: a pull brings in rows merged upstream *before* a
local truth that never saw them, so a clock cannot tell. What can is the log:

- **A row written here** had seen every bundle this graph took in before the
  row was written, and none taken in after.
- **A row that arrived in a bundle** had seen what its exporting graph had
  taken in: the bundles up to its `base`, in the dataset's order, and its own.

Everything else that carries work on the same entity is news to that writer.
"""

from __future__ import annotations

from .store import Store


def _writer(store: Store, changeset_id: str | None) -> str | None:
    row = store.db.execute("SELECT instance_id FROM changesets WHERE id=?",
                           (changeset_id,)).fetchone()
    return row["instance_id"] if row else None


def _news(store: Store, changeset_id: str | None, created_at: str) -> list:
    """Changeset bundles the writer of a row had not taken in."""
    q = store.db.execute
    mine = store.instance_id()
    writer = _writer(store, changeset_id) or mine
    # whose work a bundle carries is its changeset's instance, which travels
    # with it — not whichever graph happened to export it
    others = ("SELECT b.* FROM bundles b JOIN changesets c ON c.id = b.changeset_id "
              "WHERE b.kind='changeset' AND IFNULL(c.instance_id, '') != ? ")
    if writer == mine:
        return q(others + "AND b.rebuilt_at > ? ORDER BY b.exported_at, b.id",
                 (mine, created_at)).fetchall()
    arrived = q("SELECT base FROM bundles WHERE changeset_id=? AND kind='changeset'",
                (changeset_id,)).fetchone()
    base = arrived["base"] if arrived else None
    if base is None:
        after = ""                          # its graph had taken in nothing
    else:
        row = q("SELECT exported_at FROM bundles WHERE id=?", (base,)).fetchone()
        if row is None:
            return []                       # built on a bundle this graph lacks: no order
        after = row["exported_at"]
    return q(others + "AND b.exported_at > ? ORDER BY b.exported_at, b.id",
             (writer, after)).fetchall()


def _owner(store: Store, changeset_id: str | None) -> str:
    row = store.db.execute("SELECT contributor, agent FROM changesets WHERE id=?",
                           (changeset_id,)).fetchone()
    if not row or not row["contributor"]:
        return "someone"
    return row["contributor"] + (f"/{row['agent']}" if row["agent"] else "")


def unseen_claims(store: Store, row, entity_ids: list[str]) -> list[dict]:
    """Merged claims on these entities, by bundle, that the writer of `row` —
    a compiled truth, say — had not seen when writing it."""
    marks = ",".join("?" for _ in entity_ids)
    out = []
    for b in _news(store, row.get("changeset_id"), row.get("created_at")):
        n = store.db.execute(
            f"SELECT COUNT(*) FROM claims WHERE changeset_id=? AND status='merged' "
            f"AND entity_id IN ({marks})", (b["changeset_id"], *entity_ids)).fetchone()[0]
        if n:
            out.append({"bundle": b["id"], "changeset": b["changeset_id"],
                        "by": _owner(store, b["changeset_id"]), "claims": n})
    return out


def since_base(store: Store, changeset_id: str, entity_ids: set[str]) -> list[dict]:
    """Bundles that landed between what a contribution was built on and when it
    was sent, touching the same entities: what its writer was behind on. Work
    sent later, built on top of it, is not something it could have been behind
    on (the same test `analects bundle verify` warns with)."""
    opened = store.db.execute("SELECT opened_at FROM changesets WHERE id=?",
                              (changeset_id,)).fetchone()
    own = store.db.execute("SELECT exported_at FROM bundles WHERE changeset_id=? "
                           "AND kind='changeset'", (changeset_id,)).fetchone()
    if not entity_ids or opened is None or own is None \
            or _writer(store, changeset_id) == store.instance_id():
        return []
    marks = ",".join("?" for _ in entity_ids)
    out = []
    for b in _news(store, changeset_id, opened["opened_at"]):
        if b["changeset_id"] == changeset_id or (b["exported_at"] or "") >= own["exported_at"]:
            continue
        touches = any(store.db.execute(
            f"SELECT 1 FROM {t} WHERE changeset_id=? AND entity_id IN ({marks}) LIMIT 1",
            (b["changeset_id"], *entity_ids)).fetchone()
            for t in ("claims", "truths", "deferred", "questions"))
        touches = touches or store.db.execute(
            f"SELECT 1 FROM entities WHERE changeset_id=? AND id IN ({marks}) LIMIT 1",
            (b["changeset_id"], *entity_ids)).fetchone() is not None
        if touches:
            out.append({"bundle": b["id"], "changeset": b["changeset_id"],
                        "by": _owner(store, b["changeset_id"])})
    return out


def render_unseen(items: list[dict]) -> str:
    n = sum(i["claims"] for i in items)
    # named by changeset: the same work has the same id in every dataset and
    # every graph it reaches, where a bundle's id is one dataset's (D47o)
    return (f"its writer had not seen {n} claim(s) now held: "
            + ", ".join(f"{i['by']}'s {i['changeset']} ({i['claims']})" for i in items))
