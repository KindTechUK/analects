"""The review queue: staged proposals, one decision each, or many at once (D49c).

`analects review` shows a changeset as a whole. The queue shows every staged claim and
relation as one item — what we hold, what is proposed, the quote and source it
rests on, and whether the quote supports it (D49b) — so a person can read fifty
refreshed values in a row and decide each with one key, or accept every
supported one from a source they trust in one go.

    accept   merge it, with its event (writes.merge by id)
    reject   reject it, with a reason
    edit     the source says it, but not quite that: the proposal is rejected
             and the reviewer's own reading of the same quote is staged and
             merged in its place, so the correction is theirs and on record
    skip     leave it staged

Decisions from the keyboard are held until the end, so undo is a matter of
forgetting one; once applied, the way back is `analects revert` (D49e). New entities,
and entity merges, are not queue items: `analects review` is where those are decided.

Each item carries the capture around its quote, and each entity a summary of what
we hold, so a person can decide from the page without opening the source; an
agent's advice can ride along, for the person to take or overrule (D49f).
"""

from __future__ import annotations

import html
import json
from collections.abc import Callable
from datetime import date
from typing import Any

from ..packs.loader import Schema
from .config import Config, load_config
from .read import get_entity
from .relations import entity_label
from .sources import capture_text, domain_of, quote_context
from .store import Row, Store, clock_date
from .support import render_support, support_of
from .values import agrees, render_value
from .writes import WriteError

ACTIONS = ("accept", "reject", "edit", "skip")
CHANGES = ("missing", "changed", "corroborates", "alongside", "withdrawn")


class QueueError(ValueError):
    pass


# -------------------------------------------------------------------- build


def build_queue(store: Store, schema: Schema, *, changeset: str | None = None,
                from_: str | None = None, members: list[str] | None = None,
                props: list[str] | None = None, support: list[str] | None = None,
                source: str | None = None, change: list[str] | None = None,
                group_by: str = "source", cfg: Config | None = None,
                on: date | None = None, advice: Any = None) -> dict[str, Any]:
    cfg = cfg or load_config()
    on = on or clock_date()
    if group_by not in ("source", "entity"):
        raise QueueError("--group is source or entity")
    rows = store.query("SELECT * FROM claims WHERE status='staged' ORDER BY created_at, id")
    if changeset:
        rows = [r for r in rows if r.changeset_id == changeset]
    if from_:
        owned = set(store.changesets_from(from_))
        rows = [r for r in rows if r.changeset_id in owned]
    new_entities = set()
    views: dict[str, Any] = {}
    items = []
    for r in rows:
        entity = store.get("entities", r.entity_id)
        if entity is None or entity.status != "merged":
            new_entities.add(r.entity_id)
            continue
        if members is not None and r.entity_id not in members:
            continue
        if props and r.property not in props:
            continue
        if r.entity_id not in views:
            views[r.entity_id] = get_entity(store, schema, r.entity_id, cfg=cfg, on=on)
        item = _item(store, schema, r, views[r.entity_id])
        if support and item["support"]["verdict"] not in support:
            continue
        if source and source.lower() not in (item["source"]["url"] or "").lower():
            continue
        if change and item["change"] not in change:
            continue
        items.append(item)
    if group_by == "source":
        items.sort(key=lambda i: (i["source"]["domain"], i["source"]["url"], i["name"],
                                  i["property"], i["locator"] or "", i["staged_at"], i["id"]))
    else:
        items.sort(key=lambda i: (i["name"], i["property"], i["staged_at"], i["id"]))
    counts: dict[str, dict[str, int]] = {"support": {}, "change": {}}
    for i in items:
        for k in ("support", "change"):
            v = i["support"]["verdict"] if k == "support" else i["change"]
            counts[k][v] = counts[k].get(v, 0) + 1
    entities = {i["entity"]: _summary(store, schema, views[i["entity"]]) for i in items}
    q = {"items": items, "counts": counts, "new_entities": len(new_entities),
         "entities": entities,
         "filters": {"changeset": changeset, "from": from_, "props": props,
                     "support": support, "source": source, "change": change,
                     "group": group_by}}
    if advice is not None:
        attach_advice(q, advice)
    return q


def _item(store: Store, schema: Schema, r: Row, view) -> dict:
    stored = json.loads(r.value)
    is_ref = bool(stored.get("ref"))
    new_value = entity_label(store, stored["value"], schema) if is_ref else render_value(stored)
    st = view.state.get(r.property) or {**view.out_edges, **view.in_edges}.get(r.property)
    old = _held(store, schema, st)
    if r.retracted:
        change = "withdrawn"
    elif old is None:
        change = "missing"
    elif r.kind in ("projection", "rumoured"):
        change = "alongside"
    elif _same(old["stored"], stored):
        change = "corroborates"
    else:
        change = "changed"
    ev = store.get("events", r.event_id)
    src = store.get("sources", ev.source_id) if ev else None
    changeset = store.get("changesets", r.changeset_id)
    by = None
    if changeset is not None:
        by = (changeset.get("contributor") or "?") + \
            (f"/{changeset.get('agent')}" if changeset.get("agent") else "")
    from .heads import since_base
    unseen = since_base(store, r.changeset_id, {r.entity_id}) if r.changeset_id else []
    if old:
        old.pop("stored")
    text = capture_text(store, ev.source_id, ev.get("capture_sha")) if ev else None
    return {
        "id": r.id, "changeset": r.changeset_id, "by": by, "staged_at": r.created_at,
        "entity": r.entity_id, "name": view.name(), "type": view.type_name,
        "property": r.property, "relation": is_ref,
        "old": old,
        "new": {"value": new_value, "kind": r.kind, "valid_from": r.get("valid_from"),
                "valid_to": r.get("valid_to"), "retracted": bool(r.retracted)},
        "change": change,
        "quote": ev.quote if ev else None, "locator": ev.locator if ev else None,
        "source": {"url": src.url_raw if src else None,
                   "domain": domain_of(src.url_raw) if src else "",
                   "type": src.source_type if src else None,
                   "published_at": src.published_at if src else None},
        "support": support_of(store, schema, r),
        "unseen": len(unseen),
        # the capture the quote was checked against, around it; None when there
        # is none here, or the dataset withheld its words (D47d, D49f)
        "context": quote_context(text, ev.quote) if text else None,
    }


def _held(store: Store, schema: Schema, st) -> dict | None:
    """What we hold for one property: the value, since when, on how many sources."""
    if not st or not st.current:
        return None
    cur = st.current
    since = min((e.claim.get("valid_from") or e.claim.recorded_at)
                for e in cur.evidence)[:10]
    value = entity_label(store, cur.stored["value"], schema) \
        if cur.stored.get("ref") else render_value(cur.stored)
    return {"value": value, "since": since, "sources": cur.independent_sources,
            "stored": cur.stored}


#: The few properties an entity's header shows, where its pack has them and we
#: hold them: what a reviewer needs to place a site before judging a change to it.
#: Every number in megawatts joins them after status (D49f).
SUMMARY = ("status", "developer", "operator", "planning_authority", "county", "party",
           "constituency")


def _summary(store: Store, schema: Schema, view) -> dict:
    """An entity's header on the page, from the view `_item` already built."""
    spec = schema.entity(view.type_name)
    mw = [n for n, p in spec.properties.items() if (p.unit or "").upper() == "MW"]
    order = [SUMMARY[0], *mw, *SUMMARY[1:]]
    edges = {**view.out_edges, **view.in_edges}
    held = []
    for name in order:
        h = _held(store, schema, view.state.get(name) or edges.get(name))
        if h:
            held.append({"property": name, "value": h["value"], "since": h["since"]})
    return {"name": view.name(), "type": view.type_name, "held": held}


def _same(a: dict, b: dict) -> bool:
    if a.get("ref") or b.get("ref"):
        return a.get("value") == b.get("value")
    try:
        return agrees(a, b)
    except Exception:                           # pragma: no cover - shapes that do not compare
        return render_value(a) == render_value(b)


# ------------------------------------------------------------------- advice


ADVICE_KEYS = ("action", "value", "valid_from", "why", "confidence")


def advice_decisions(advice: Any) -> list[dict]:
    """The decisions in an advice file: `{"decisions": [...]}`, as `--apply`
    reads, or the bare list."""
    if isinstance(advice, dict):
        advice = advice.get("decisions")
    if not isinstance(advice, list) or not all(isinstance(d, dict) for d in advice):
        raise QueueError('advice is {"decisions": [{id, action, value?, valid_from?, why?, '
                         'confidence?}, …]}')
    return advice


def attach_advice(q: dict, advice: Any) -> dict:
    """Put each piece of advice on its item, by id (D49f). Advice is an agent's
    suggestion for a person to take or overrule: it decides nothing here.

    Every piece is checked before any is attached: an id the queue does not
    hold, an action that is not one of the four, an edit that changes nothing or
    a relation edited, or one id advised twice, is an error naming it."""
    by_id = {i["id"]: i for i in q["items"]}
    seen: set[str] = set()
    for d in advice_decisions(advice):
        id_ = d.get("id")
        if id_ not in by_id:
            raise QueueError(f"the advice names {id_!r}, which is not in this queue "
                             "(already decided, or left out by a filter?)")
        if id_ in seen:
            raise QueueError(f"the advice names {id_} twice")
        seen.add(id_)
        if d.get("action") not in ACTIONS:
            raise QueueError(f"{id_}: advice action is one of {', '.join(ACTIONS)}, "
                             f"not {d.get('action')!r}")
        if d["action"] == "edit":
            if by_id[id_]["relation"]:
                raise QueueError(f"{id_} is a relation: advise reject, not edit")
            if not (d.get("value") or d.get("valid_from")):
                raise QueueError(f"{id_}: an edit gives a new value or valid_from")
    for d in advice_decisions(advice):
        item = by_id[d["id"]]
        item["advice"] = {k: d[k] for k in ADVICE_KEYS if d.get(k) not in (None, "")}
    return q


def render_advice(a: dict, width: int = 90) -> str:
    """One short line: the action, what an edit would make it, and why."""
    line = a["action"]
    if a.get("value") or a.get("valid_from"):
        line += " → " + " from ".join(str(a[k]) for k in ("value", "valid_from") if a.get(k))
    if a.get("confidence") is not None:
        line += f" ({a['confidence']})"
    if a.get("why"):
        line += f" — {a['why']}"
    return line if len(line) <= width else line[:width - 1] + "…"


# ------------------------------------------------------------------- render


def render_item(item: dict, n: int | None = None, total: int | None = None) -> str:
    head = f"[{n}/{total}] " if n is not None else ""
    lines = [f"{head}{item['name']} — {item['property']}  ({item['change']})"
             f"   {item['id']}  by {item['by'] or '?'}"]
    old = item["old"]
    lines.append("  old: " + (f"{old['value']} since {old['since']} ({old['sources']} source"
                              f"{'s' if old['sources'] != 1 else ''})" if old else "nothing"))
    new = item["new"]
    marks = [new["kind"]] if new["kind"] != "stated" else []
    if new["retracted"]:
        marks.append("withdrawn")
    lines.append(f"  new: {new['value']}"
                 + (f" from {new['valid_from']}" if new["valid_from"] else "")
                 + (f"  [{', '.join(marks)}]" if marks else ""))
    if item["quote"]:
        lines.append(f"  “{item['quote']}”")
    s = item["source"]
    lines.append(f"  — {s['url']}  ({s['type']}"
                 + (f", {s['published_at']}" if s.get("published_at") else "")
                 + f")  {item['locator']}")
    lines.append(f"  support: {render_support(item['support'])}")
    if item.get("advice"):
        lines.append(f"  advice: {render_advice(item['advice'])}")
    if item["unseen"]:
        lines.append(f"  ! staged against an older head: {item['unseen']} change(s) to this "
                     "entity arrived that its writer had not seen")
    return "\n".join(lines)


def render_queue(q: dict, *, limit: int | None = None) -> str:
    items = q["items"]
    lines = [f"queue: {len(items)} proposal(s)"
             + ("  · support: " + ", ".join(f"{n} {v.replace('_', ' ')}" for v, n in
                                               sorted(q["counts"]["support"].items()))
                if items else "")
             + ("  · " + ", ".join(f"{n} {v}" for v, n in
                                      sorted(q["counts"]["change"].items())) if items else "")]
    last_source = None
    shown = items[:limit] if limit else items
    for i in shown:
        if q["filters"]["group"] == "source" and i["source"]["url"] != last_source:
            last_source = i["source"]["url"]
            lines.append(f"\n{last_source}")
        lines.append(f"  {i['id']}  {i['name']} — {i['property']}: "
                     + (f"{i['old']['value']} → " if i["old"] and i["change"] == "changed"
                        else "")
                     + f"{i['new']['value']}"
                     + (f" from {i['new']['valid_from']}" if i["new"]["valid_from"] else "")
                     + f"  [{i['change']}; {i['support']['verdict'].replace('_', ' ')}]")
        if i.get("advice"):
            lines.append(f"      advice: {render_advice(i['advice'])}")
    if limit and len(items) > limit:
        lines.append(f"  (+{len(items) - limit} more)")
    if q["new_entities"]:
        lines.append(f"\n{q['new_entities']} new entit(y/ies) have proposals too: decide the "
                     "entity first, in `analects review`")
    return "\n".join(lines)


# -------------------------------------------------------------------- apply


def apply_decisions(store: Store, schema: Schema, decisions: list[dict], *,
                    actor: str | None = None, surface: str | None = None,
                    why: str | None = None) -> dict[str, Any]:
    """Apply a list of `{id, action, why?, value?, valid_from?}`: from the keyboard,
    a filter, the HTML page, or MCP. Every decision is checked before any lands."""
    from .writes import merge, reject
    for d in decisions:
        if d.get("action") not in ACTIONS:
            raise QueueError(f"{d.get('id')}: action is one of {', '.join(ACTIONS)}, "
                             f"not {d.get('action')!r}")
        row = store.get("claims", d.get("id") or "")
        if row is None:
            raise QueueError(f"{d.get('id')!r} is not a claim or relation")
        if d["action"] == "skip":
            continue
        if row.status != "staged":
            raise QueueError(f"{row.id} is already {row.status}")
        if d["action"] == "edit":
            if json.loads(row.value).get("ref"):
                raise QueueError(f"{row.id} is a relation: reject it, and add the one the "
                                 "source names yourself")
            if not (d.get("value") or d.get("valid_from")):
                raise QueueError(f"{row.id}: an edit gives a new value or valid_from")
    out: dict[str, Any] = {"accepted": 0, "rejected": 0, "edited": 0, "skipped": 0,
                           "results": []}
    with store.batch():
        for d in decisions:
            row = store.get("claims", d["id"])
            reason = d.get("why") or why
            if d["action"] == "skip":
                out["skipped"] += 1
                continue
            if row.status != "staged":         # went with an earlier rejection
                out["results"].append({"id": row.id, "action": d["action"],
                                       "note": f"already {row.status}"})
                continue
            if d["action"] == "accept":
                merge(store, ids=[row.id], schema=schema, actor=actor, surface=surface,
                      why=reason, via="queue")
                out["accepted"] += 1
                out["results"].append({"id": row.id, "action": "accept"})
            elif d["action"] == "reject":
                reject(store, row.id, why=reason, actor=actor, surface=surface)
                _drop_unused_event(store, row.event_id, actor=actor, surface=surface)
                out["rejected"] += 1
                out["results"].append({"id": row.id, "action": "reject"})
            else:
                new_id_ = _edit(store, schema, row, d, actor=actor, surface=surface,
                                why=reason)
                out["edited"] += 1
                out["results"].append({"id": row.id, "action": "edit", "into": new_id_})
    return out


def _drop_unused_event(store: Store, event_id: str, *, actor, surface) -> None:
    """A proposal's event was staged only to carry it: once nothing staged or
    merged cites it, it goes too, rather than waiting in review for nothing."""
    from .writes import reject
    ev = store.get("events", event_id)
    if ev is None or ev.status != "staged":
        return
    for table, col in (("claims", "event_id"), ("entities", "created_from"),
                       ("coverage", "event_id"), ("closures", "event_id"),
                       ("decisions", "event_id")):
        if store.db.execute(f"SELECT 1 FROM {table} WHERE {col}=? AND status!='rejected' "
                            "LIMIT 1", (event_id,)).fetchone():
            return
    reject(store, event_id, why="nothing cites it: its proposals were rejected",
           actor=actor, surface=surface)


def _edit(store: Store, schema: Schema, row: Row, d: dict, *, actor, surface,
          why) -> str:
    """The reviewer's own reading of the same quote, in place of the proposal."""
    from .writes import add_claim, merge, reject
    stored = json.loads(row.value)
    raw = d.get("value") or stored.get("raw") or render_value(stored)
    valid_from = d.get("valid_from") or row.get("valid_from")
    try:
        result = add_claim(store, schema, entity_id=row.entity_id, prop=row.property,
                           raw=str(raw), from_event=row.event_id, kind=row.kind,
                           valid_from=valid_from, valid_to=row.get("valid_to"),
                           period=row.get("period"), changeset_id=store.open_changeset())
    except (WriteError, ValueError) as exc:
        raise QueueError(f"{row.id}: the edit does not stand: {exc}") from exc
    was = render_value(stored) + (f" from {row.valid_from}" if row.get("valid_from") else "")
    now = str(raw) + (f" from {valid_from}" if valid_from else "")
    reject(store, row.id, why=f"edited: {was} → {now}" + (f"; {why}" if why else ""),
           actor=actor, surface=surface)
    merge(store, ids=[result.id], schema=schema, actor=actor, surface=surface,
          why=why or f"edited from {row.id}", via="queue")
    return result.id


def render_applied(r: dict) -> str:
    parts = [f"{r[k]} {k}" for k in ("accepted", "rejected", "edited", "skipped") if r[k]]
    lines = ["applied: " + (", ".join(parts) or "nothing")]
    for x in r["results"]:
        if x.get("note"):
            lines.append(f"  {x['id']}: {x['note']}")
    return "\n".join(lines)


# --------------------------------------------------------------- the keyboard


KEYS = {"a": "accept", "r": "reject", "e": "edit", "s": "skip"}


def run_keys(items: list[dict], *, getchar: Callable[[], str], echo: Callable[[str], None],
             prompt: Callable[[str, str], str]) -> list[dict]:
    """One item at a time, one key each. Returns the decisions; applies nothing.

    `a` accept, `r` reject (asks why), `e` edit (asks value and date), `s` skip,
    `u` undo the last decision and show that item again, `q` stop (the rest are
    skipped). Keys come from `getchar`, so a test can script them.
    """
    decisions: list[dict] = []
    n = 0
    while n < len(items):
        item = items[n]
        echo("")
        echo(render_item(item, n + 1, len(items)))
        echo("  [a]ccept  [r]eject  [e]dit  [s]kip  [u]ndo  [q]uit")
        key = (getchar() or "").lower()
        if key == "q":
            break
        if key == "u":
            if decisions:
                decisions.pop()
                n -= 1
                echo("  undone")
            else:
                echo("  nothing to undo")
            continue
        action = KEYS.get(key)
        if action is None:
            echo(f"  {key!r} is not a key here")
            continue
        d = {"id": item["id"], "action": action}
        if action == "reject":
            why = prompt("  why", "")
            if why:
                d["why"] = why
        elif action == "edit":
            if item["relation"]:
                echo("  a relation cannot be edited: reject it, and add the one the source "
                     "names yourself")
                continue
            value = prompt("  value", item["new"]["value"])
            when = prompt("  valid from", item["new"]["valid_from"] or "")
            if value != item["new"]["value"]:
                d["value"] = value
            if when and when != (item["new"]["valid_from"] or ""):
                d["valid_from"] = when
            if "value" not in d and "valid_from" not in d:
                echo("  nothing changed: taken as accept")
                d = {"id": item["id"], "action": "accept"}
        decisions.append(d)
        n += 1
    return decisions


def summarise(decisions: list[dict], total: int) -> str:
    counts: dict[str, int] = {}
    for d in decisions:
        counts[d["action"]] = counts.get(d["action"], 0) + 1
    left = total - len(decisions)
    parts = [f"{counts[a]} {a}" for a in ACTIONS if counts.get(a)]
    if left:
        parts.append(f"{left} not reached (left staged)")
    return ", ".join(parts) or "no decisions"


# -------------------------------------------------------------- the web page


def render_html(q: dict, *, title: str = "analects review queue") -> str:
    """One self-contained page: the queue grouped by entity, each item with the
    capture around its quote and both reasons for its support, any advice, keys
    and buttons, and a download of the decisions for `analects review --apply` (D49c,
    D49f). No network: the page may hold rows that must not leave this machine.
    Data reaches the page only through textContent, never as markup."""
    data = json.dumps({"items": q["items"], "entities": q.get("entities") or {}},
                      ensure_ascii=False).replace("</", "<\\/")
    return (_PAGE.replace("__TITLE__", html.escape(title))
            .replace("__DATA__", data))


_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root { --bg:#fbfaf7; --fg:#1d1d1b; --muted:#6b6a64; --line:#e3e0d8; --card:#fff;
  --ok:#2f7a4a; --bad:#a33a2c; --warn:#8a6d1c; --accent:#2b5f8f; --mark:#fbe7a1;
  --soft:#f3f1ea; }
@media (prefers-color-scheme: dark) { :root { --bg:#161614; --fg:#ecebe6; --muted:#a3a198;
  --line:#34332f; --card:#1f1f1c; --ok:#6cc08b; --bad:#e2806f; --warn:#d8b75a; --accent:#7fb0de;
  --mark:#5a4a12; --soft:#262622; } }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--fg);
  font:15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
header { position:sticky; top:0; z-index:1; background:var(--bg);
  border-bottom:1px solid var(--line); padding:10px 16px; display:flex; flex-wrap:wrap;
  gap:6px 14px; align-items:center; }
header h1 { font-size:16px; margin:0; }
header .keys { color:var(--muted); font-size:13px; flex-basis:100%; }
header label { font-size:13px; color:var(--muted); }
select, input { font:inherit; font-size:14px; padding:3px 6px; border-radius:6px;
  border:1px solid var(--line); background:var(--card); color:var(--fg); }
main { max-width:900px; margin:0 auto; padding:16px; }
.entity { margin:0 0 22px; }
.entity > h2 { font-size:17px; margin:0 0 4px; }
.type { color:var(--muted); font-size:13px; font-weight:normal; }
.held { display:flex; flex-wrap:wrap; gap:4px 14px; font-size:13px; margin:0 0 8px;
  padding:6px 10px; background:var(--soft); border-radius:6px; }
.held .k { color:var(--muted); margin-right:4px; }
.muted { color:var(--muted); }
.item { background:var(--card); border:1px solid var(--line); border-radius:8px;
  padding:12px 14px; margin:0 0 10px; scroll-margin-top:130px; }
.item.current { outline:2px solid var(--accent); }
.item h3 { font-size:15px; margin:0 0 6px; }
.row { margin:2px 0; overflow-wrap:anywhere; }
.label { color:var(--muted); display:inline-block; min-width:4.5em; }
.quote { font-style:italic; margin:6px 0; }
.context { position:relative; white-space:pre-wrap; overflow-wrap:anywhere; font-size:14px;
  max-height:15em; overflow:auto; margin:8px 0; padding:6px 10px;
  border-left:3px solid var(--line); background:var(--soft); border-radius:0 6px 6px 0; }
mark { background:var(--mark); color:inherit; padding:0 1px; }
.meta { color:var(--muted); font-size:13px; overflow-wrap:anywhere; }
a { color:var(--accent); }
.badge { font-size:12px; padding:1px 6px; border-radius:10px; border:1px solid var(--line);
  font-weight:normal; }
.supported { color:var(--ok); } .not_supported { color:var(--bad); } .unclear { color:var(--warn); }
.warnline { color:var(--warn); font-size:13px; }
.support { margin-top:6px; font-size:13px; }
.reason { margin:2px 0 0; overflow-wrap:anywhere; }
.advice { margin-top:6px; font-size:13px; padding:4px 8px; border:1px dashed var(--accent);
  border-radius:6px; overflow-wrap:anywhere; display:flex; flex-wrap:wrap; gap:4px 10px;
  align-items:center; }
.actions { margin-top:8px; display:flex; flex-wrap:wrap; gap:6px; align-items:center; }
button { font:inherit; font-size:14px; padding:3px 10px; border-radius:6px;
  border:1px solid var(--line); background:var(--bg); color:var(--fg); cursor:pointer; }
button.on { background:var(--accent); color:#fff; border-color:var(--accent); }
.decided { color:var(--muted); font-size:13px; margin-left:auto; overflow-wrap:anywhere; }
form.inline { margin-top:8px; display:flex; flex-wrap:wrap; gap:6px 10px; align-items:end; }
form.inline label { display:flex; flex-direction:column; font-size:12px; color:var(--muted); }
form.inline label.wide { flex:1 1 16em; }
.note { margin-top:6px; color:var(--warn); font-size:13px; }
</style></head>
<body>
<header><h1>__TITLE__</h1><span id="count"></span>
<label>support <select id="f-verdict"></select></label>
<label>property <select id="f-property"></select></label>
<label>change <select id="f-change"></select></label>
<button id="take-all" title="Take the advice on every item shown that you have not decided">Take all advice</button>
<button id="save">Download decisions</button>
<span class="keys">j/k move · a accept · r reject · e edit · s skip · t take advice · u undo</span></header>
<main id="list"></main>
<script id="data" type="application/json">__DATA__</script>
<script>
const data = JSON.parse(document.getElementById('data').textContent);
const entities = data.entities || {};
// grouped under their entity, entities in the order the queue first names them
const groups = [], byEntity = {};
for (const it of data.items) {
  if (!byEntity[it.entity]) { byEntity[it.entity] = []; groups.push(it.entity); }
  byEntity[it.entity].push(it);
}
const items = groups.flatMap(e => byEntity[e]);
const ACTIONS = ['accept', 'reject', 'edit', 'skip'];
const decisions = {};
const taken = new Set();         // decisions that came from advice
const history = [];              // each entry: [[id, previous decision, was taken], ...]
const filters = {verdict: '', property: '', change: ''};
let cur = 0, editing = null, note = null;
const el = (tag, cls, text) => { const e = document.createElement(tag);
  if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const words = s => String(s).replace(/_/g, ' ');
function row(label, text) { const r = el('div', 'row'); r.append(el('span', 'label', label), text); return r; }
const shown = it => (!filters.verdict || it.support.verdict === filters.verdict)
  && (!filters.property || it.property === filters.property)
  && (!filters.change || it.change === filters.change);
function move(step) {
  let i = cur + step;
  while (i >= 0 && i < items.length && !shown(items[i])) i += step;
  if (i >= 0 && i < items.length) cur = i;
}
function settle() {
  if (!items[cur] || !shown(items[cur])) { const i = items.findIndex(shown); cur = i < 0 ? 0 : i; }
}
function context(it) {
  const x = it.context, out = [];
  if (!x || x.start == null) {
    if (it.quote) out.push(el('div', 'quote', `“${it.quote}”`));
    if (x) {
      const box = el('div', 'context');
      box.append(el('div', 'muted', 'The quote was not found in the capture. It opens:'),
        x.text + (x.more_after ? ' …' : ''));
      out.push(box);
    }
    return out;
  }
  // offsets are in characters, not UTF-16 units
  const cp = Array.from(x.text), box = el('div', 'context');
  box.append((x.more_before ? '… ' : '') + cp.slice(0, x.start).join(''),
    el('mark', null, cp.slice(x.start, x.end).join('')),
    cp.slice(x.end).join('') + (x.more_after ? ' …' : ''));
  out.push(box);
  return out;
}
function adviceText(a) {
  let t = a.action;
  const to = [a.value, a.valid_from ? 'from ' + a.valid_from : null].filter(v => v != null && v !== '');
  if (to.length) t += ' → ' + to.join(' ');
  if (a.confidence != null) t += ` (confidence ${a.confidence})`;
  if (a.why) t += ' — ' + a.why;
  return t;
}
function adviceDecision(it) {
  const d = {id: it.id, action: it.advice.action};
  for (const k of ['value', 'valid_from', 'why'])
    if (it.advice[k] != null && it.advice[k] !== '') d[k] = String(it.advice[k]);
  return d;
}
function form(it) {
  const f = el('form', 'inline');
  const field = (label, value, wide) => { const l = el('label', wide ? 'wide' : null, label);
    const i = el('input'); i.value = value; l.append(i); f.append(l); return i; };
  let why, value, from;
  if (editing.mode === 'edit') {
    value = field('value', it.new.value, true);
    from = field('valid from', it.new.valid_from || '');
  }
  why = field(editing.mode === 'reject' ? 'why' : 'why (optional)', '', true);
  const ok = el('button', 'on', editing.mode === 'reject' ? 'Reject' : 'Save edit'); ok.type = 'submit';
  const no = el('button', null, 'Cancel'); no.type = 'button';
  no.onclick = () => { editing = null; draw(); };
  f.append(ok, no);
  f.onsubmit = e => {
    e.preventDefault();
    const d = {id: it.id, action: editing.mode};
    if (editing.mode === 'edit') {
      if (value.value !== it.new.value) d.value = value.value;
      if (from.value && from.value !== (it.new.valid_from || '')) d.valid_from = from.value;
      if (!d.value && !d.valid_from) d.action = 'accept';
    }
    if (why.value.trim()) d.why = why.value.trim();
    set(it, d, false);
  };
  f.onkeydown = e => { if (e.key === 'Escape') { e.preventDefault(); editing = null; draw(); } };
  return f;
}
function card(it, i) {
  const c = el('article', 'item' + (i === cur ? ' current' : '')); c.id = 'i' + i;
  const h = el('h3', null, words(it.property) + ' ');
  h.append(el('span', 'badge', it.change));
  c.append(h);
  c.append(row('old', it.old ? `${it.old.value} since ${it.old.since} (${it.old.sources} source${it.old.sources === 1 ? '' : 's'})` : 'nothing'));
  c.append(row('new', it.new.value + (it.new.valid_from ? ` from ${it.new.valid_from}` : '')
    + (it.new.kind !== 'stated' ? ` [${it.new.kind}]` : '') + (it.new.retracted ? ' [withdrawn]' : '')));
  c.append(...context(it));
  const src = el('div', 'meta');
  if (it.source.url && /^https?:\\/\\//i.test(it.source.url)) {
    const a = el('a', null, it.source.url);
    a.href = it.source.url; a.target = '_blank'; a.rel = 'noopener noreferrer';
    src.append(a);
  } else src.append(it.source.url || 'no source');
  const about = [it.source.type, it.source.published_at].filter(Boolean).join(', ');
  src.append((about ? ` (${about})` : '') + (it.locator ? ' · ' + it.locator : '')
    + (it.by ? ' · staged by ' + it.by : ''));
  c.append(src);
  if (it.unseen) c.append(el('div', 'warnline', `staged against an older head: ${it.unseen} change(s) to this entity arrived that its writer had not seen`));
  const s = el('div', 'support');
  s.append(el('span', 'badge ' + it.support.verdict, words(it.support.verdict)));
  const rule = it.support.rule, checker = it.support.checker;
  s.append(el('div', 'reason', `rule: ${words(rule.verdict)} — ${rule.why}`));
  if (checker) s.append(el('div', 'reason', `checker (${checker.by}): ${words(checker.verdict)}`
    + (checker.why ? ' — ' + checker.why : '')));
  c.append(s);
  if (it.advice) {
    const a = el('div', 'advice');
    a.append(el('span', 'muted', 'advice'), el('span', null, adviceText(it.advice)));
    const b = el('button', null, 'Take advice (t)');
    b.onclick = () => { cur = i; take(); };
    a.append(b); c.append(a);
  }
  const acts = el('div', 'actions');
  const d = decisions[it.id];
  for (const a of ACTIONS) {
    const b = el('button', d && d.action === a ? 'on' : '', a);
    b.onclick = () => { cur = i; decide(a); }; acts.append(b);
  }
  if (d) acts.append(el('span', 'decided', d.action + (d.value ? ' → ' + d.value : '')
    + (d.valid_from ? ' from ' + d.valid_from : '') + (d.why ? ': ' + d.why : '')
    + (taken.has(it.id) ? ' (advice taken)' : '')));
  c.append(acts);
  if (editing && editing.id === it.id) c.append(form(it));
  if (note && note.id === it.id) c.append(el('div', 'note', note.text));
  return c;
}
function header(eid, first) {
  const e = entities[eid] || {name: first.name, type: first.type, held: []};
  const h = el('h2', null, e.name + ' ');
  h.append(el('span', 'type', e.type));
  const held = el('div', 'held');
  if (e.held.length) for (const p of e.held) {
    const f = el('span');
    f.append(el('span', 'k', words(p.property)), p.value + (p.since ? ' since ' + p.since : ''));
    held.append(f);
  } else held.append(el('span', 'muted', 'nothing held yet for its status, size, or who is behind it'));
  return [h, held];
}
function draw() {
  settle();
  const list = document.getElementById('list'); list.textContent = '';
  let visible = 0;
  for (const eid of groups) {
    const members = byEntity[eid].filter(shown);
    if (!members.length) continue;
    visible += members.length;
    const sec = el('section', 'entity');
    sec.append(...header(eid, members[0]));
    for (const it of members) sec.append(card(it, items.indexOf(it)));
    list.append(sec);
  }
  if (!visible) list.append(el('p', 'muted', 'Nothing matches these filters.'));
  const n = {};
  for (const d of Object.values(decisions)) n[d.action] = (n[d.action] || 0) + 1;
  document.getElementById('count').textContent =
    `${Object.keys(decisions).length} of ${items.length} decided`
    + ACTIONS.filter(a => n[a]).map(a => ` · ${n[a]} ${a}`).join('')
    + (taken.size ? ` · ${taken.size} from advice` : '')
    + (visible < items.length ? ` · ${visible} shown` : '');
  for (const box of document.querySelectorAll('.context')) {
    const m = box.querySelector('mark');
    if (m) box.scrollTop = Math.max(0, m.offsetTop - 40);
  }
  const c = document.getElementById('i' + cur);
  if (editing) { const f = document.querySelector('form.inline input'); if (f) f.focus(); }
  else if (c) c.scrollIntoView({block: 'nearest'});
}
function set(it, d, fromAdvice) {
  history.push([[it.id, decisions[it.id], taken.has(it.id)]]);
  decisions[it.id] = d;
  if (fromAdvice) taken.add(it.id); else taken.delete(it.id);
  editing = null; note = null;
  move(1); draw();
}
function decide(action) {
  const it = items[cur]; if (!it || !shown(it)) return;
  note = null;
  if (action === 'edit' && it.relation) {
    editing = null;
    note = {id: it.id, text: 'A relation cannot be edited: reject it, and add the one the source names yourself.'};
    draw(); return;
  }
  if (action === 'reject' || action === 'edit') { editing = {id: it.id, mode: action}; draw(); return; }
  set(it, {id: it.id, action}, false);
}
function take() {
  const it = items[cur]; if (!it || !shown(it)) return;
  if (!it.advice) { note = {id: it.id, text: 'No advice on this item.'}; draw(); return; }
  set(it, adviceDecision(it), true);
}
function takeAll() {
  const batch = items.filter(it => shown(it) && it.advice && !decisions[it.id]);
  if (!batch.length) return;
  history.push(batch.map(it => [it.id, undefined, false]));
  for (const it of batch) { decisions[it.id] = adviceDecision(it); taken.add(it.id); }
  editing = null; note = null; draw();
}
function undo() {
  const last = history.pop(); if (!last) return;
  for (const [id, prev, was] of last) {
    if (prev) decisions[id] = prev; else delete decisions[id];
    if (was) taken.add(id); else taken.delete(id);
  }
  cur = items.findIndex(i => i.id === last[0][0]); editing = null; note = null; draw();
}
function options(id, key, values) {
  const sel = document.getElementById(id);
  sel.append(new Option('all', ''));
  for (const v of [...new Set(values)].sort()) sel.append(new Option(words(v), v));
  sel.onchange = () => { filters[key] = sel.value; editing = null; note = null; draw(); };
}
options('f-verdict', 'verdict', items.map(i => i.support.verdict));
options('f-property', 'property', items.map(i => i.property));
options('f-change', 'change', items.map(i => i.change));
const takeAllButton = document.getElementById('take-all');
takeAllButton.hidden = !items.some(i => i.advice);
takeAllButton.onclick = takeAll;
document.addEventListener('keydown', e => {
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  const t = e.target;
  if (t && (t.tagName === 'INPUT' || t.tagName === 'SELECT' || t.tagName === 'TEXTAREA')) return;
  const k = e.key.toLowerCase();
  if (k === 'j') { move(1); draw(); }
  else if (k === 'k') { move(-1); draw(); }
  else if (k === 'a') decide('accept'); else if (k === 'r') decide('reject');
  else if (k === 'e') decide('edit'); else if (k === 's') decide('skip');
  else if (k === 't') take();
  else if (k === 'u') undo();
  else if (k === 'escape' && editing) { editing = null; draw(); }
  else return;
  e.preventDefault();      // so the key that opens a field is not typed into it
});
document.getElementById('save').onclick = () => {
  const keep = d => Object.fromEntries(['id', 'action', 'why', 'value', 'valid_from']
    .filter(k => d[k] != null && d[k] !== '').map(k => [k, d[k]]));
  const out = {decisions: items.filter(i => decisions[i.id]).map(i => keep(decisions[i.id]))};
  const blob = new Blob([JSON.stringify(out, null, 1)], {type: 'application/json'});
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob);
  a.download = 'decisions.json'; a.click();
};
draw();
</script></body></html>
"""
