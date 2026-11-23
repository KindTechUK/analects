"""The audit view: where every value came from, and who let it in (D44b).

`analects history` answers "what has been claimed for this property". An audit asks
more: for every row about an entity — including the ones that were rejected,
and the ones merged before anybody recorded why — which document, which words,
which saved reading of the page, who decided, through what, and on whose say-so.

Two trails are joined here and nowhere else:

- the **evidence trail** is structural and complete: claim → event → source,
  locator, verbatim quote, and the capture it was checked against (D41);
- the **decision trail** is the `reviews` log (D44). It starts at schema 5, and
  the view says so for anything older rather than inventing an actor. From
  schema 7 each row also says who staged it — the owner of its changeset — and
  each decision names who made it, not only in what role (D47b).

The one judgement the view makes is a hint, never a refusal (D44c): a name or a
reference whose value is not in its own quote is marked, because a quote that
locates a passage is not a quote that states the value (D42's known limit).
"""

from __future__ import annotations

import json
from typing import Any

from ..packs.loader import Schema
from .identity import members
from .relations import entity_label
from .scoring import load_evidence
from .sources import normalise_text
from .store import Row, Store
from .values import render_value

#: A value this short is a code (US, VA, GB) that sources spell out, so its
#: absence from a quote says nothing (D44c).
MIN_CHECKABLE = 4
#: Only these value types are checked: an enum is a judgement about the text
#: ("is not proceeding" → cancelled) and a number carries units that substring
#: tests get wrong.
CHECKED_TYPES = ("string", "entity_ref")


def _decisions(store: Store, row_id: str) -> list[dict]:
    return [{"action": r.action, "actor": r.actor, "surface": r.surface, "via": r.via,
             "root_id": r.root_id, "why": r.why, "at": r.created_at,
             "by": _name(r.get("contributor"), r.get("agent"))}
            for r in store.reviews(row_id)]


def _name(contributor: str | None, agent: str | None) -> str | None:
    if not contributor:
        return None
    return contributor + (f"/{agent}" if agent else "")


def _staged_by(store: Store, row: Row) -> dict | None:
    """The owner of the changeset a row was staged in (D47b)."""
    cs = store.get("changesets", row.get("changeset_id") or "")
    if cs is None or not cs.get("contributor"):
        return None
    return {"by": _name(cs.contributor, cs.get("agent")), "mode": cs.get("mode"),
            "changeset": cs.id, "intent": cs.label}


def _lifecycle(store: Store, row: Row) -> dict:
    out = {"status": row.status, "staged_at": row.created_at,
           "merged_at": row.get("merged_at"), "decisions": _decisions(store, row.id)}
    staged_by = _staged_by(store, row)
    if staged_by:
        out["staged_by"] = staged_by
    if row.status in ("merged", "rejected") and not out["decisions"]:
        out["unrecorded"] = True        # decided before schema 5 (D44)
    return out


def _evidence(store: Store, event_id: str | None) -> dict | None:
    if not event_id:
        return None
    event = store.get("events", event_id)
    if event is None:
        return None
    source = store.get("sources", event.source_id)
    return {"event_id": event.id, "url": source.url_raw, "domain": source.domain,
            "source_type": source.source_type, "published_at": source.published_at,
            "locator": event.locator, "quote": event.quote,
            "quote_verified": bool(event.quote_verified),
            "capture_sha": event.get("capture_sha"),
            # checked against a reading the dataset did not share (D47d)
            "capture_withheld": bool(event.get("capture_sha") and store.query(
                "SELECT 1 FROM captures WHERE source_id=? AND sha=? AND withheld=1",
                (event.source_id, event.capture_sha)))}


def _quote_lacks(store: Store, schema: Schema | None, entity_type: str, claim: Row,
                 quote: str) -> str | None:
    """The value, when it is checkable and its own quote does not contain it."""
    spec = None
    if schema is not None:
        try:
            spec = schema.entity(entity_type).prop(claim.property)
        except Exception:                      # an edge, or a type we do not know
            spec = None
    value = json.loads(claim.value)
    is_ref = bool(value.get("ref"))
    kind = "entity_ref" if is_ref else (spec.type if spec else None)
    if kind not in CHECKED_TYPES:
        return None
    text = entity_label(store, value["value"], schema) if is_ref else value.get("value")
    if not isinstance(text, str) or len(text) < MIN_CHECKABLE:
        return None
    return None if normalise_text(text) in normalise_text(quote) else text


def _claim(store: Store, schema: Schema | None, entity_type: str, row: Row) -> dict:
    ev = load_evidence(store, row)
    value = json.loads(row.value)
    out = {"claim_id": row.id, "property": row.property,
           "value": value.get("label") or render_value(value), "stored": value,
           "kind": row.kind, "retraction": bool(row.retracted),
           "valid_from": row.get("valid_from"), "valid_to": row.get("valid_to"),
           **({"ended": row.ended} if row.get("ended") else {}),
           "evidence": _evidence(store, ev.event.id), **_lifecycle(store, row)}
    lacks = _quote_lacks(store, schema, entity_type, row, ev.event.quote)
    if lacks:
        out["quote_lacks_value"] = lacks
    return out


def trace(store: Store, schema: Schema | None, entity_id: str,
          prop: str | None = None) -> dict[str, Any]:
    entity = store.get("entities", entity_id)
    if entity is None:
        raise ValueError(f"no entity {entity_id}")
    ids = members(store, entity_id)
    marks = ",".join("?" for _ in ids)

    sql = f"SELECT * FROM claims WHERE entity_id IN ({marks})"
    params: list[Any] = list(ids)
    if prop:
        sql += " AND property=?"
        params.append(prop)
    claims = [_claim(store, schema, entity.type, r)
              for r in store.query(sql + " ORDER BY created_at", params)]
    claims.sort(key=lambda c: (c["property"], c["staged_at"]))

    out: dict[str, Any] = {
        "id": entity.id, "type": entity.type,
        "label": entity_label(store, entity.id, schema),
        "members": ids[1:],
        "created_from": _evidence(store, entity.created_from),
        **_lifecycle(store, entity),
        "claims": claims,
    }
    if prop:
        return out

    incoming = store.query(
        "SELECT * FROM claims WHERE json_extract(value, '$.ref') = 1 "
        f"AND json_extract(value, '$.value') IN ({marks}) ORDER BY created_at", ids)
    out["incoming"] = []
    for row in incoming:
        subject = store.get("entities", row.entity_id)
        item = _claim(store, schema, subject.type if subject else "", row)
        item.pop("quote_lacks_value", None)     # the subject's trace flags its own
        item["subject_id"] = row.entity_id
        item["subject"] = entity_label(store, row.entity_id, schema)
        out["incoming"].append(item)

    notes = []
    for table, kind in (("truths", "truth"), ("questions", "question"),
                        ("deferred", "deferred")):
        for row in store.query(f"SELECT * FROM {table} WHERE entity_id IN ({marks}) "
                               "ORDER BY created_at", ids):
            note = {"kind": kind, "id": row.id, "text": row.text, **_lifecycle(store, row)}
            closures = store.query("SELECT * FROM closures WHERE target_id=? "
                                   "ORDER BY created_at", (row.id,))
            note["closures"] = [{"id": c.id, "kind": c.kind, "why": c.why,
                                 "evidence": _evidence(store, c.event_id),
                                 **_lifecycle(store, c)} for c in closures]
            notes.append(note)
    out["notes"] = notes

    out["identity"] = [
        {"id": d.id, "kind": d.kind, "a": d.a_id, "b": d.b_id, "why": d.why,
         "evidence": _evidence(store, d.event_id), **_lifecycle(store, d)}
        for d in store.query(f"SELECT * FROM decisions WHERE a_id IN ({marks}) "
                             f"OR b_id IN ({marks}) ORDER BY created_at", ids + ids)]
    return out


# ------------------------------------------------------------------ render


def _q(text: str, limit: int = 110) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _decision_lines(item: dict, pad: str) -> list[str]:
    lines = [f"{pad}staged {item['staged_at'][:19]}"]
    sb = item.get("staged_by")
    if sb:
        intent = f" “{_q(sb['intent'], 60)}”" if sb.get("intent") else ""
        lines[0] += f" by {sb['by']} ({sb['mode']}) in {sb['changeset']}{intent}"
    for d in item["decisions"]:
        # the name (D47b), then the declared role (D44), then the surface
        who = f"{d['by']} ({d['actor']}) via {d['surface']}" if d.get("by") else \
            f"{d['actor']} via {d['surface']}"
        how = {"named": "named by id", "policy": "the write policy let it through",
               "release": "released with its confirmed entity",
               "import": "an import merged it",
               "queue": "decided in the review queue"}.get(d["via"], d["via"])
        if d["action"] == "rejected":
            how = "reverted" if d["via"] == "revert" else (
                "rejected by id" if not d.get("root_id") else "rejected")
        root = f" (with {d['root_id']})" if d.get("root_id") else ""
        why = f" — “{_q(d['why'], 90)}”" if d.get("why") else ""
        lines.append(f"{pad}{d['action']} {d['at'][:19]} by {who}: {how}{root}{why}")
    if item.get("unrecorded"):
        when = item.get("merged_at") or ""
        lines.append(f"{pad}{item['status']} {when[:19]} — before decisions were "
                     "recorded (schema 5); who and why were not kept")
    elif item["status"] == "staged":
        lines.append(f"{pad}still staged")
    return lines


def _evidence_lines(ev: dict | None, pad: str) -> list[str]:
    if ev is None:
        return [f"{pad}(no event)"]
    check = "quote checked" if ev["quote_verified"] else "QUOTE UNCHECKED"
    cap = f", capture {ev['capture_sha'][:10]}" if ev.get("capture_sha") else ", no capture"
    if ev.get("capture_withheld"):
        cap += " (not shared)"
    date = f", {ev['published_at']}" if ev.get("published_at") else ""
    return [f"{pad}{ev['url']}",
            f"{pad}  {ev['source_type']}{date} · {ev['locator']} · {check}{cap}",
            f"{pad}  “{_q(ev['quote'])}”"]


def _claim_lines(c: dict, pad: str = "  ") -> list[str]:
    marks = [m for m in (c["kind"] if c["kind"] != "stated" else "",
                         "retraction" if c["retraction"] else "",
                         c["status"] if c["status"] != "merged" else "") if m]
    valid = ""
    if c.get("valid_from") or c.get("valid_to"):
        valid = f"  valid {c.get('valid_from') or '…'}–{c.get('valid_to') or '…'}"
    mark = f"  [{', '.join(marks)}]" if marks else ""
    lines = [f"{pad}{c['value']}{mark}{valid}  {c['claim_id']}"]
    lines += _evidence_lines(c["evidence"], pad + "    ")
    if c.get("quote_lacks_value"):
        lines.append(f"{pad}    ! the quote does not contain "
                     f"“{c['quote_lacks_value']}” — it locates a passage, "
                     "it does not state this value")
    lines += _decision_lines(c, pad + "    ")
    return lines


def render_trace(t: dict) -> str:
    lines = [f"{t['label']}  [{t['type']}]  {t['id']}"]
    if t.get("members"):
        lines.append(f"  merged into it: {', '.join(t['members'])}")
    lines.append("created from:")
    lines += _evidence_lines(t["created_from"], "    ")
    lines += _decision_lines(t, "    ")

    current = None
    for c in t["claims"]:
        if c["property"] != current:
            current = c["property"]
            lines.append(f"\n{current}")
        lines += _claim_lines(c)

    if t.get("incoming"):
        lines.append("\nedges pointing here")
        for c in t["incoming"]:
            lines.append(f"  {c['subject']} —{c['property']}→")
            lines += _claim_lines({**c, "value": c["subject_id"]}, "    ")[1:]
    for note in t.get("notes") or []:
        lines.append(f"\n{note['kind']} {note['id']}: “{_q(note['text'], 90)}”")
        lines += _decision_lines(note, "    ")
        for c in note["closures"]:
            why = f" — {c['why']}" if c.get("why") else ""
            lines.append(f"    {c['kind']} {c['id']}{why}")
            if c.get("evidence"):
                lines += _evidence_lines(c["evidence"], "      ")
            lines += _decision_lines(c, "      ")
    for d in t.get("identity") or []:
        lines.append(f"\nidentity {d['kind']} {d['a']} → {d['b']}"
                     + (f" — {d['why']}" if d.get("why") else ""))
        lines += _decision_lines(d, "    ")

    flagged = sum(1 for c in t["claims"] if c.get("quote_lacks_value"))
    unrecorded = sum(1 for c in t["claims"] if c.get("unrecorded"))
    lines.append("")
    lines.append(f"{len(t['claims'])} claim(s); {flagged} whose quote does not contain "
                 f"the value; {unrecorded} decided before decisions were recorded.")
    lines.append("Names and roles are declared by whoever ran the command, not verified (D44, D47b).")
    return "\n".join(lines)
