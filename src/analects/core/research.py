"""One research run: the prompt that starts it, from what the graph holds (D55).

A deep-research run on a scope is done by whatever researches best: a hosted
deep-research agent, a Claude subagent, a person. None of them needs analects. Asking a
researcher to call our tools, or to hand back strict JSON with a saved copy of
every page, makes it research less: it spends its effort on our format instead
of the question. So analects stands on either side of the run instead:

- **before**, `analects sweep brief <scope>` writes one prompt from the current state:
  the topic, what is held and settled, what is worth finding (ranked), where to
  look and what each channel has taught, what was tried and came up empty, and
  how to answer — an ordinary cited report ending with where it looked;
- **after**, the recorder (the person's own analects-aware agent) reads the report,
  reads each page it cites, and records what the pages support, the searches,
  the leads and the lessons with `analects sweep record` (`scopes.sweep_record`).

The next prompt is built from what that left, so a run starts where the last
one stopped. A prompt is text leaving this machine: nothing kept local is in it,
and it is refused if it mentions a private term (D47f).
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from ..packs.loader import Schema
from .brief import tried
from .config import Config, load_config
from .fetch import reading_rules
from .notes import open_deferred, open_questions
from .privacy import PrivateError, local_channels, private_terms, scan, withheld
from .read import get_entity
from .store import Store, clock_date
from .values import render_value

#: How many of each thing a prompt lists before it says how many more there are.
#: A prompt is read whole by the researcher; past these it stops being a brief.
CAPS = {"members": 80, "settled": 40, "tasks": 15, "candidates": 20, "leads": 15,
        "questions": 10, "tried": 20}
NOTE_CHARS = 600

#: How to answer: a report, not our format. The one structure asked for is the
#: closing list of where it looked, because that is what the next run needs.
ANSWER = [
    "Write your findings as a normal report, in your own words and structure.",
    "For every fact, give the URL of the page that states it and, where you can, "
    "the exact words it rests on. A search-result snippet or a summary is not a "
    "page you read: say so when that is all you have.",
    "A status is a step: give the date it happened, not the date it was reported.",
    "A figure keeps the unit the source writes; a forecast is labelled as one.",
    "Only what is new or different from WHAT WE HOLD needs reporting; a newer or "
    "independent source for something we hold is worth giving.",
    "End with a section headed WHERE I LOOKED: every source, search or register "
    "you tried, one line each, saying whether it found something, found nothing "
    "new, or could not be read (and why: paywall, blocked, a PDF, gone). Add "
    "anything you learnt about how to search one of the channels, and any leads "
    "you saw and did not follow.",
    "Then a line headed WHAT I USED: the model you ran as and, if your tool shows "
    "them, its token counts (input, input read from a cache, output) and how many "
    "searches and pages you read. If it shows no counts, say so: \"not shown\" is "
    "an answer, and a guess is not.",
]


def research_prompt(store: Store, schema: Schema, scope: str, *,
                    cfg: Config | None = None, on: date | None = None,
                    limit: int | None = None) -> dict[str, Any]:
    """The prompt for one research run over a scope, as data (D55)."""
    from .refresh import RefreshError, _facts, refresh_brief
    from .scopes import sweep_plan
    cfg = cfg or load_config()
    on = on or clock_date()
    plan = sweep_plan(store, schema, scope, cfg=cfg, on=on)
    sc = plan["scope"]
    hidden = withheld(store)
    local = local_channels(store, scope)
    spec = schema.entity(sc["type"])

    members = []
    for m in plan["members"]:
        if m["id"] in hidden:
            continue
        view = get_entity(store, schema, m["id"], cfg=cfg, on=on)
        held = {}
        for prop in sc["props"]:
            st = view.state.get(prop)
            if st and st.current:
                held[prop] = render_value(st.current.stored)
        members.append({"id": m["id"], "name": m["name"], "attention": m["attention"],
                        **_facts(view), "held": held})
    ids = [m["id"] for m in members]

    def shared(c: dict) -> bool:
        return c["id"] not in hidden and not c["local_only"] and c.get("channel") not in local

    try:
        refresh = refresh_brief(store, schema, scope=scope, limit=limit or CAPS["tasks"],
                                cfg=cfg, on=on)
    except RefreshError:
        refresh = {"briefs": [], "held_back": [], "tasks": 0}
    # a proposal an earlier run staged is waiting for a person, not for research:
    # its gap is held back, and the prompt says what is waiting (D55)
    waiting = _waiting(store, schema, ids, hidden)
    pending = {(w["entity_id"], w["property"]) for w in waiting}
    tasks = [t for b in refresh["briefs"] for t in b["tasks"] if t["entity"] not in hidden
             and not pending & {(t["entity"], p) for p in t["property"].split("|")}]

    templates = {t.name: t for t in spec.discovery}
    looks = []
    for c in plan["channels"]:
        if c["local_only"] or c["name"] in local:
            continue
        t = templates.get(c["name"])
        looks.append({
            "name": c["name"], "kind": c["kind"], "role": c["role"], "how": c["how"],
            "due": c["due"], "last_checked": c["last_checked"], "last_by": c.get("last_by"),
            "last_note": c.get("last_note"),
            "playbook": t.playbook if t else None,
            "traps": list(t.traps) if t else [],
            "lessons": c.get("lessons") or [],
        })

    searched = []
    for m in members:
        for a in tried(store, m["id"]):
            searched.append({"name": m["name"], **a})
    searched.sort(key=lambda a: a["at"], reverse=True)

    from .views import topic
    title, about = topic(store, cfg)
    if not about:
        from .views import _first_sentence
        pack = next((pk for pk in schema.packs.values() if sc["type"] in pk.entities), None)
        about = _first_sentence(pack.description) + "." if pack and pack.description else None

    out = {
        "scope": {k: sc[k] for k in ("name", "type", "criteria", "exclusions", "props")},
        "topic": {"title": title, "about": about},
        "on": on.isoformat(),
        "members": members,
        "excluded_members": [m for m in plan["excluded_members"] if m["id"] not in hidden],
        "coverage": plan["coverage"],
        # how much of each outside list we hold (D59); a list kept local stays so
        "recall": [r for r in plan.get("recall", [])
                   if (ch := next((c for c in plan["channels"]
                                   if c["name"] == r["channel"]), None))
                   and ch["kind"] == "list" and not ch["local_only"]],
        "settled": [{"name": c["name"], "disposition": c["disposition"],
                     "rule": c.get("rule"), "why": c.get("why")}
                    for c in plan["decided_candidates"] if shared(c)],
        "tasks": tasks,
        "tasks_total": refresh.get("tasks", len(tasks)),
        "held_back": len([h for h in refresh.get("held_back", []) if h.get("searched")]),
        "open_candidates": [{"name": c["name"], "url": c.get("url"), "note": c.get("note")}
                            for c in plan["open_candidates"] if shared(c)],
        "open_for_comment": _open_for_comment(store, schema, members, on),
        "waiting": waiting,
        "leads": _leads(store, scope, ids, hidden),
        "questions": [{"entity": _name(members, q.entity_id), "text": q.text}
                      for i in ids for q in open_questions(store, i) if q.id not in hidden],
        "channels": looks,
        "tried": searched,
        "answer": ANSWER + reading_rules(cfg)[0],
    }
    _refuse_private(out, f"the research prompt for {scope}", cfg)
    return out


def _open_for_comment(store: Store, schema: Schema, members: list[dict],
                      on: date) -> list[dict]:
    """Applications for the members still open for representations: what a
    campaigner can still act on, and what moves fastest (D57)."""
    if "permit" not in schema.entities or not members:
        return []
    from .views import SqlError, run_sql
    names = {m["name"] for m in members}
    try:
        r = run_sql(store, schema, (
            "SELECT permit_number, authority, \"for\" AS site, status, docket_url, "
            "MAX(COALESCE(comments_until, ''), COALESCE(neighbour_consultation_expires, ''), "
            "COALESCE(advert_expires, '')) AS until FROM v_permit"), limit=None, on=on)
    except SqlError:
        return []
    out = []
    for row in (dict(zip(r["columns"], x)) for x in r["rows"]):
        if row["site"] in names and row["until"] and row["until"] >= on.isoformat() \
                and row["status"] not in ("granted", "denied", "withdrawn", "determined"):
            days = (date.fromisoformat(row["until"]) - on).days
            out.append({**row, "days": days})
    return sorted(out, key=lambda x: x["until"])


def _name(members: list[dict], entity_id: str | None) -> str | None:
    return next((m["name"] for m in members if m["id"] == entity_id), None)


def _waiting(store: Store, schema: Schema, ids: list[str], hidden: set[str]) -> list[dict]:
    """Staged claims on the members: found already, waiting for a person."""
    from .relations import entity_label
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    out = []
    for c in store.query(
            f"SELECT c.*, s.domain AS domain FROM claims c JOIN events e ON e.id = c.event_id "
            f"JOIN sources s ON s.id = e.source_id WHERE c.status='staged' "
            f"AND c.entity_id IN ({marks}) ORDER BY c.created_at", ids):
        if c.id in hidden:
            continue
        value = json.loads(c.value)
        shown = (entity_label(store, value["value"], schema) if value.get("ref")
                 else render_value(value))
        out.append({"entity_id": c.entity_id, "entity": entity_label(store, c.entity_id, schema),
                    "property": c.property, "value": shown, "valid_from": c.get("valid_from"),
                    "source": c.domain})
    return out


def _leads(store: Store, scope: str, ids: list[str], hidden: set[str]) -> list[dict]:
    """What was seen and not followed: the members' open deferred items, and the
    leads this scope's runs left that name no member — staged ones included,
    because a lead waiting on review is still a lead."""
    rows = [d for i in ids for d in open_deferred(store, i)]
    rows += store.query(
        "SELECT d.* FROM deferred d WHERE d.status IN ('staged','merged') "
        "AND d.changeset_id IN (SELECT changeset_id FROM sweeps WHERE scope=?) "
        "AND NOT EXISTS (SELECT 1 FROM closures c WHERE c.target_id=d.id "
        "AND c.status IN ('staged','merged')) ORDER BY d.created_at", (scope,))
    from .relations import entity_label
    out, seen = [], set()
    for d in rows:
        if d.id in seen or d.id in hidden:
            continue
        seen.add(d.id)
        entity = d.get("entity_id")
        out.append({"text": d.text, "reason": d.reason, "url": d.get("source_url"),
                    "entity_id": entity,
                    "entity": entity_label(store, entity) if entity else None})
    return out


def _refuse_private(data: Any, what: str, cfg: Config | None = None) -> None:
    hits = scan(json.dumps(data, ensure_ascii=False, indent=1), private_terms(cfg))
    if hits:
        raise PrivateError(
            f"{what} not written: it mentions terms your analects.yaml marks private "
            f"(private_terms): {', '.join(hits)}. Keep the row behind it local "
            "(`analects keep-local <id> --why`) or reword it.")


# ------------------------------------------------------------------- render


def _first(items: list, key: str) -> list:
    return items[:CAPS[key]]


def _rest(lines: list[str], items: list, key: str, what: str, indent: str = "  ") -> None:
    """After a capped list: how many more there are, if any."""
    if len(items) > CAPS[key]:
        lines.append(f"{indent}(+{len(items) - CAPS[key]} more {what})")


def _clip(text: str | None, n: int = NOTE_CHARS) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def render_research_prompt(p: dict) -> str:
    sc, topic = p["scope"], p["topic"]
    head = topic.get("title") or f"The {sc['name']} set"
    lines = [f"RESEARCH BRIEF: {head}", f"(written {p['on']} from what the research record "
             "holds; you do not need access to it)", ""]

    lines.append("THE TOPIC")
    if topic.get("about"):
        lines.append(f"  {topic['about']}")
    lines.append(f"  This run is about the {sc['name']} set: "
                 f"{sc.get('criteria') or 'the entities its membership rule names'}.")
    for x in sc["exclusions"]:
        lines.append(f"  Not in the set: {x['rule']}.")

    lines += ["", f"WHAT WE HOLD ({len(p['members'])}) — known already; report one only "
                  "for something new or different about it"]
    for m in _first(p["members"], "members"):
        where = ", ".join(str(m[k]) for k in ("locality", "county", "region", "country",
                                              "constituency") if m.get(k))
        bits = ([m["status"]] if m.get("status") else []) + \
            ([m["party"]] if m.get("party") else []) + \
            [f"{k} {v}" for k, v in m["held"].items() if k not in ("status", "party")]
        lines.append(f"  {m['name']}" + (f" ({where})" if where else "")
                     + (f": {', '.join(bits)}" if bits else ""))
    _rest(lines, p["members"], "members", "members", "  ")
    for m in p["excluded_members"]:
        lines.append(f"  {m['name']}: held, but out of the set ({m['rule']})")
    for c in p["coverage"]:
        lines.append(f"  How many there should be: {c['source']} says {c['count']}"
                     f"{' ' + c['qualifier'] if c.get('qualifier') else ''}"
                     f" ({c['as_of'] or 'undated'}); we hold {c['members']}.")
    for r in p.get("recall") or []:
        from .scopes import render_recall
        lines.append(f"  Against the list {render_recall(r)}.")

    if p["settled"]:
        lines += ["", "SETTLED — looked at and decided; do not report these again, "
                      "under any name"]
        for c in _first(p["settled"], "settled"):
            lines.append(f"  {c['name']}: {c['disposition']}"
                         + (f" ({c['rule']})" if c.get("rule") else ""))
        _rest(lines, p["settled"], "settled", "decided", "  ")

    lines += ["", "WHAT TO FIND — most needed first"]
    if p.get("open_for_comment"):
        lines.append("  Open for representations now — read each authority's dates page again "
                     "and report any change, a new deadline, or a committee date:")
        for a in p["open_for_comment"]:
            soon = " — closes within 14 days" if a["days"] <= 14 else ""
            lines.append(f"    {a['site']}: {a['permit_number']} ({a['authority']}), "
                         f"comments until {a['until']}{soon}"
                         + (f" — {a['docket_url']}" if a.get("docket_url") else ""))
        lines.append("")
    if p["tasks"]:
        for n, t in enumerate(p["tasks"], 1):
            cur = t["current"]
            held = (f"we hold {cur['value']} since {cur['since']}"
                    + (f" ({', '.join(s['url'] for s in cur['sources'][:2])})"
                       if cur["sources"] else "")) if cur else "we hold nothing"
            lines.append(f"  {n}. {t['name']} — {t['property']}: {held}.")
            for f in t["findings"]:
                # what the gap is: the new value one source gave, the dispute, the age
                lines.append(f"     - {f['text']}")
            lines.append(f"     {t.get('question') or t['ask']}")
        if p["tasks_total"] > len(p["tasks"]):
            lines.append(f"  (+{p['tasks_total'] - len(p['tasks'])} smaller gaps not listed)")
    elif p["held_back"]:
        lines.append("  Every open gap in what we hold was searched recently (see ALREADY "
                     "TRIED). Look for what is new: members we have not found, and "
                     "changes to those we have.")
    else:
        lines.append("  No gap in what we hold is open. Look for what is new: members "
                     "we have not found, and changes to those we have.")
    if p["held_back"] and p["tasks"]:
        lines.append(f"  ({p['held_back']} gap(s) searched recently are left out; see "
                     "ALREADY TRIED)")
    if p.get("waiting"):
        lines += ["", "  Found by an earlier run and waiting for review — no need to look "
                      "again:"]
        for w in _first(p["waiting"], "leads"):
            lines.append(f"    {w['entity']} — {w['property']}: {w['value']}"
                         + (f" from {w['valid_from']}" if w.get("valid_from") else "")
                         + f" ({w['source']})")
        _rest(lines, p["waiting"], "leads", "waiting", "    ")
    if p["open_candidates"]:
        lines += ["", "  Found before and not yet placed — a document that settles one is "
                      "worth more than a new name:"]
        for c in _first(p["open_candidates"], "candidates"):
            lines.append(f"    {c['name']}" + (f" — {c['url']}" if c.get("url") else ""))
        _rest(lines, p["open_candidates"], "candidates", "candidates", "    ")
    if p["leads"]:
        lines += ["", "  Leads seen and not followed:"]
        for d in _first(p["leads"], "leads"):
            lines.append("    - " + (f"{d['entity']}: " if d.get("entity") else "")
                         + _clip(d["text"], 240)
                         + (f" ({d['url']})" if d.get("url") and d["url"] not in d["text"]
                            else ""))
        _rest(lines, p["leads"], "leads", "leads", "    ")
    if p["questions"]:
        lines += ["", "  Open questions:"]
        for q in _first(p["questions"], "questions"):
            lines.append(f"    - {q['entity']}: {q['text']}" if q.get("entity")
                         else f"    - {q['text']}")
        _rest(lines, p["questions"], "questions", "questions", "    ")

    lines += ["", "WHERE TO LOOK — the channels, and what earlier runs found there"]
    if not p["channels"]:
        lines.append("  None recorded: say in WHERE I LOOKED where members of this set "
                     "show up.")
    for c in p["channels"]:
        when = (f"last looked {c['last_checked'][:10]}" if c["last_checked"]
                else "never looked at")
        if c["kind"] == "importer":
            # an importer is run by the recorder, not searched by the researcher
            lines.append(f"  {c['name']} [importer] — {when}; imported by whoever records "
                         "this run: nothing to search")
            continue
        lines.append(f"  {c['name']} [{c['kind']}, {c['role']}] — {when}"
                     + ("  DUE" if c["due"] else ""))
        if c.get("how"):
            lines.append(f"    how: {_clip(c['how'], 400)}")
        if c.get("playbook"):
            # the pack's own words on working the channel: never cut short
            lines.append(f"    playbook: {' '.join(c['playbook'].split())}")
        for trap in c["traps"]:
            lines.append(f"    trap: {_clip(trap, 300)}")
        for l in c["lessons"]:
            lines.append(f"    learnt {l.get('at') or ''}: {l['kind']}: {_clip(l['text'], 300)}")
        if c.get("last_note"):
            lines.append(f"    last run: {_clip(c['last_note'])}")
        if c["role"] == "discovery":
            lines.append("    it points at things; find the primary page before "
                         "reporting a fact from it")

    if p["tried"]:
        lines += ["", "ALREADY TRIED — searched recently: nothing new, confirmed as held, "
                      "or could not be read; try another way or leave it"]
        for a in _first(p["tried"], "tried"):
            lines.append(f"  {a['name']} — {a['property']}: "
                         f"{a['outcome'].replace('_', ' ')} {a['at'][:10]}"
                         + (f": {_clip(a['note'], 240)}" if a.get("note") else ""))
        _rest(lines, p["tried"], "tried", "searches", "  ")

    lines += ["", "HOW TO ANSWER", *[f"  - {x}" for x in p["answer"]]]
    return "\n".join(lines)
