"""Refresh a set: its gaps become research tasks, and what comes back is one
batch of proposals (D49).

    refresh_brief    the gaps of a scope, set, type or ids, as one task per
                     entity and property, with what we hold, why it needs work,
                     and exactly what to return. The prompt, as data — like a
                     sweep brief, but aimed at members rather than a channel.
    refresh_record   what a researcher returns: each document through `check`
                     and into one changeset (the sweep's own path), and an
                     outcome per task — updated, confirmed, nothing newer, or
                     unreachable — kept in the log, so a gap searched yesterday
                     and found unchanged is not sent out again tomorrow.
    support_brief    the proposals whose quote the rules could not read against
                     the value, for a checker agent (D49b).
    support_record   the checker's judgements, recorded as its own.

analects never reads with a model (D16): agents research and judge, and the engine
checks, records and sorts. Nothing here merges; the review queue is where a
person decides (D49c).
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from ..ids import new_id
from ..packs.loader import Schema
from .config import Config, load_config
from .gaps import GapError, gap_report, members_of
from .read import get_entity
from .scoring import days_old
from .sources import with_source_types
from .store import Store, clock_date, utcnow
from .values import render_value
from .writes import WriteError, resolve_ref

OUTCOMES = ("updated", "confirmed", "nothing_newer", "unreachable")
#: Outcomes that say "looked, and there is nothing left to find for now": nothing
#: newer, a page that could not be read, or what we hold confirmed. A confirmed
#: gap that persists (a dispute, a single source) is a person's to decide, not
#: another run's to research (D56).
SEARCHED = ("nothing_newer", "unreachable", "confirmed")
#: A rule that asks for a second source for everything an importer brought in
#: would send every imported entity out; it is taken only when named (D49).
ONLY_WHEN_NAMED = ("verify.thin_sourcing",)
RETRY_DAYS = 30

#: What every refresh researcher is told, whatever runs it.
REFRESH_RULES = [
    "Work only the tasks listed. Each names what we hold and why it needs work: "
    "a newer source, a second independent one, a missing value, a date.",
    "Every value needs a source URL, a locator and the exact words, checked against "
    "the whole text you read. Save that text and name the file.",
    "A status is a step: give the date it HAPPENED as `valid_from`, not the date "
    "the article was published.",
    "A figure keeps the unit the source writes (1.2 GW is fine); a forecast is "
    "`\"kind\": \"projection\"`.",
    "A source that says the same as what we hold is worth returning if it is newer "
    "or independent: that is `confirmed`.",
    "Found nothing newer? Say so in `outcomes`, with where you looked. That is a "
    "result, and it stops the task being sent out again for a while.",
]

ASK_BY_RULE = {
    "stale": "our best source is old: find a newer one",
    "expect.status_freshness": "our best source is old for this stage: find a newer one",
    "stale.status_dwell": "it has sat in this stage a long time: has it moved on, or stalled?",
    "stale.projection_passed": "an expected date has passed: did it happen, and when?",
    "verify.unverified_update": "one source says something new: find a second, "
                                "independent one that confirms it, or one that does not",
    "verify.unchecked_quote": "the quote was never checked against its page: find the "
                              "page and quote it",
    "verify.conflicting_record": "records disagree: find the most authoritative current one",
    "verify.thin_sourcing": "it rests on one weak source: find an independent one",
    "verify.status_backward": "the stages go backwards: find which is right, and when",
    "contested": "sources disagree: find the most authoritative current source",
    "expect.range": "the value is outside what is plausible: find the source's own "
                    "figure and unit",
    "expect.status_dated": "find the date it reached this stage",
    "expect.required": "we hold nothing: find it",
    "expect.required_when": "we hold nothing: find it",
    "expect.requires_edge": "nobody is named: find who builds, owns or runs it",
    "completeness": "most of its peers have this and it does not: find it",
}


class RefreshError(ValueError):
    pass


# -------------------------------------------------------------------- brief


def refresh_brief(store: Store, schema: Schema, *, scope: str | None = None,
                  type_name: str | None = None, ids: list[str] | None = None,
                  props: list[str] | None = None, rules: list[str] | None = None,
                  limit: int | None = None, split: int = 1, retry: bool = False,
                  researcher: str | None = None, claim: bool = False,
                  hours: float | None = None, cfg: Config | None = None,
                  on: date | None = None) -> dict[str, Any]:
    """Tasks from a set's gaps, dealt into `split` briefs (D49). A task someone
    else holds a lease on is left out; `claim` takes a lease on each task handed
    out, so two people refreshing one set never take the same one (D51c)."""
    from .scopes import live_lease
    cfg = cfg or load_config()
    on = on or clock_date()
    if split < 1:
        raise RefreshError("--split is at least 1")
    try:
        label, members = members_of(store, schema, scope=scope, type_name=type_name,
                                    ids=ids, cfg=cfg, on=on)
    except GapError as exc:
        raise RefreshError(str(exc)) from exc
    # a prompt leaves this machine: nothing kept local goes into it (D47f, D55)
    from .privacy import withheld
    hidden = withheld(store)
    members = [m for m in members if m not in hidden]
    report = gap_report(store, schema, members, label=label, rules=rules, props=props,
                        cfg=cfg, on=on)
    retry_days = int(cfg.get("refresh", "retry_days", default=RETRY_DAYS))
    tasks: list[dict] = []
    held_back: list[dict] = []
    for ent in report["entities"]:
        by_prop: dict[str, list[dict]] = {}
        for issue in ent["issues"]:
            if issue["rule"] in ONLY_WHEN_NAMED and not _named(issue["rule"], rules):
                continue
            for prop in _task_props(issue["property"]):
                if props and (prop == "*" or not set(prop.split("|")) & set(props)):
                    continue
                by_prop.setdefault(prop, []).append(issue)
        if not by_prop:
            continue
        view = get_entity(store, schema, ent["id"], cfg=cfg, on=on)
        spec = schema.entity(view.type_name)
        facts = _facts(view)
        for prop, issues in by_prop.items():
            searched = next((i["searched"] for i in issues if i.get("searched")), None)
            held = live_lease(store, TASK_SCOPE, task_key(ent["id"], prop))
            if held and held["by"] != str(_researcher(store, researcher)):
                held_back.append({"entity": ent["id"], "name": ent["name"], "property": prop,
                                  "claimed_by": held["by"], "until": held["until"]})
                continue
            if searched and not retry and days_old(searched["at"], on) < retry_days:
                held_back.append({"entity": ent["id"], "name": ent["name"], "property": prop,
                                  "searched": searched})
                continue
            tasks.append({
                "entity": ent["id"], "name": ent["name"], "type": view.type_name,
                "facts": facts, "property": prop,
                "current": _current(view, prop),
                "findings": [{"rule": i["rule"], "text": i["text"]} for i in issues],
                "ask": _ask(spec, prop, [i["rule"] for i in issues]),
                # the same question for a researcher who returns a report, not our
                # JSON: no field names in it (D55)
                "question": _ask(spec, prop, [i["rule"] for i in issues], plain=True),
                "last_attempt": searched,
            })
    if limit:
        tasks = tasks[:limit]
    leases = []
    if claim:
        from .scopes import LEASE_HOURS, take_lease
        who = _researcher(store, researcher)
        for t in tasks:
            leases.append(take_lease(store, TASK_SCOPE, task_key(t["entity"], t["property"]),
                                     who, hours=hours or LEASE_HOURS, what="refreshed"))
    target = {"scope": scope} if scope else ({"type": type_name} if type_name else {"ids": ids})
    parts = _deal(tasks, split)
    from .fetch import reading_rules
    reading = reading_rules(cfg)
    briefs = []
    for n, part in enumerate(parts, 1):
        briefs.append({
            "refresh": {"label": label, "target": target, "props": props, "rules": rules,
                        "part": f"{n} of {len(parts)}" if len(parts) > 1 else None},
            "tasks": part,
            "rules": REFRESH_RULES + reading[0],
            "do_not": ["write to the graph", reading[1],
                       "quote a search-result snippet or a summary as if you had read the page",
                       "return a value you inferred rather than read"],
            "results_shape": with_source_types(
                _results_shape(researcher, target, props, part), schema),
        })
    return {"label": label, "members": len(members), "tasks": len(tasks),
            "held_back": held_back, "briefs": briefs, "claimed": len(leases)}


def keep_tasks(out: dict, claimed: list[dict], refused: list[dict]) -> dict:
    """A refresh brief cut down to the tasks a peer let this person claim."""
    mine = {(t["entity"], t["property"]) for t in claimed}
    for b in out["briefs"]:
        b["tasks"] = [t for t in b["tasks"] if (t["entity"], t["property"]) in mine]
        b["results_shape"]["outcomes"] = [o for o in b["results_shape"]["outcomes"]
                                          if (o["entity"], o["property"]) in mine]
    out["held_back"] = out["held_back"] + [
        {"entity": t["entity"], "property": t["property"], "name": t["entity"],
         "claimed_by": t["why"].split(" by ", 1)[-1].split(" until", 1)[0]} for t in refused]
    out["tasks"] = sum(len(b["tasks"]) for b in out["briefs"])
    out["claimed"] = len(claimed)
    return out


#: Refresh tasks are leased like sweep channels, under a scope of their own.
TASK_SCOPE = "refresh"


def task_key(entity_id: str, prop: str) -> str:
    return f"{entity_id}:{prop}"


def _researcher(store: Store, researcher: str | None):
    from .who import acting_as
    return acting_as(store.current_who(), researcher or "refresh")


def _named(rule: str, rules: list[str] | None) -> bool:
    return bool(rules) and any(rule == r or rule.startswith(r + ".") for r in rules)


def _task_props(prop: str) -> list[str]:
    """One task per property: completeness names several (`county,locality`);
    an edge rule names alternatives, which are one task (`operator|developer`);
    `*` is the entity as a whole (thin sourcing across many properties)."""
    return [p for p in prop.split(",") if p]


def _facts(view) -> dict:
    out = {}
    for prop in ("country", "region", "county", "locality", "status", "house", "party",
                 "constituency"):
        st = view.state.get(prop)
        if st and st.current:
            out[prop] = st.current.stored.get("value")
        elif st and st.values:
            # a set (a councillor who is also an MSP sits in both houses, D66)
            out[prop] = "; ".join(str(v.stored.get("value")) for v in st.values)
    return out


def _current(view, prop: str) -> dict | None:
    st = view.state.get(prop) or {**view.out_edges, **view.in_edges}.get(prop)
    if not st or not st.current:
        return None
    ev = st.current.evidence
    since = min((e.claim.get("valid_from") or e.claim.recorded_at) for e in ev)[:10]
    sources, seen = [], set()
    for e in ev:                        # one line per page, however many claims cite it
        if e.source.url_raw not in seen:
            seen.add(e.source.url_raw)
            sources.append({"url": e.source.url_raw, "published_at": e.source.published_at,
                            "type": e.source.source_type})
    return {"value": render_value(st.current.stored), "since": since,
            "dated": any(e.claim.get("valid_from") for e in ev), "sources": sources[:3]}


def _ask(spec, prop: str, rules: list[str], plain: bool = False) -> str:
    status_prop = spec.status_machine.property if spec.status_machine else (
        "status" if "status" in spec.properties else None)
    if prop == "*":
        base = "Find an independent source for what we hold about it, and quote it " \
               "property by property."
    elif "|" in prop:
        edges = prop.split("|")
        base = f"Who is its {', '.join(edges[:-1])} or {edges[-1]}? Name the organisation " \
               f"as the source does, and say which role (`edge`)."
    elif prop == status_prop:
        base = "What stage is it at now, and on what date did it reach it? Quote the " \
               "words that say so, and give that date as `valid_from`."
    elif prop in spec.edges:
        base = f"Who is its {prop}? Name them as the source does (`edge`: {prop})."
    else:
        p = spec.properties.get(prop)
        if p is None:
            base = f"What is its {prop}?"
        elif p.type in ("number", "integer"):
            base = f"What is its {prop}" + (f" ({p.unit})" if p.unit else "") + \
                   "? Quote the figure with its unit, and the date it applies from."
        elif p.type == "date":
            base = f"When is its {prop}? Quote the date as the source writes it."
        elif p.type == "money":
            base = f"What is its {prop}? Quote the amount in its own currency."
        else:
            base = f"What is its {prop}? Quote the words that say it."
    hints = []
    for r in rules:
        h = ASK_BY_RULE.get(r) or ASK_BY_RULE.get(r.split(".")[0])
        if h and h not in hints:
            hints.append(h)
    why = "; ".join(hints)
    out = base + (" Why: " + why + ("" if why.endswith("?") else ".") if hints else "")
    if plain:
        out = (out.replace(", and give that date as `valid_from`", ", and the date")
               .replace(" (`edge`: " + prop + ")", "").replace(", and say which role (`edge`)",
                                                            ", and say which role"))
    return out


def _deal(tasks: list[dict], k: int) -> list[list[dict]]:
    """Split by entity, most in need first, so one entity's tasks go to one agent."""
    order: list[str] = []
    for t in tasks:
        if t["entity"] not in order:
            order.append(t["entity"])
    k = max(1, min(k, len(order) or 1))
    parts: list[list[dict]] = [[] for _ in range(k)]
    for n, ent in enumerate(order):
        parts[n % k] += [t for t in tasks if t["entity"] == ent]
    return parts


def _results_shape(researcher: str | None, target: dict, props, tasks: list[dict]) -> dict:
    return {
        "researcher": researcher or "refresh",
        "refresh": {"target": target, "props": props},
        "outcomes": [{"entity": t["entity"], "property": t["property"],
                      "outcome": "<updated | confirmed | nothing_newer | unreachable>",
                      "note": "<one line: what you found, or where you looked>"}
                     for t in tasks],
        "documents": [{"url": "<the page you read>",
                       "source_type": "<press_release | official_record | reporting | …>",
                       "published_at": "<YYYY-MM-DD>",
                       "text_file": "<the file you saved the whole page text to>",
                       "mentions": [{"entity_text": "<the entity, as the task names it>",
                                     "type": "<the task's type>",
                                     "property": "<a property; for a relation leave this out "
                                                 "and give edge instead>",
                                     "edge": "<for a relation only: developer | operator | "
                                             "owner | …; leave this out for a property>",
                                     "value": "<the value as written, or the other entity>",
                                     "valid_from": "<YYYY-MM-DD when it became true, if the "
                                                   "source says>",
                                     "locator": "<where in the document>",
                                     "quote": "<the exact words, copied from the text>"}]}],
    }


def render_refresh_brief(brief: dict) -> str:
    r = brief["refresh"]
    head = f"Refresh {r['label']}" + (f" (part {r['part']})" if r.get("part") else "")
    if r.get("props"):
        head += f": {', '.join(r['props'])}"
    lines = [head, "", f"TASKS ({len(brief['tasks'])}):"]
    for n, t in enumerate(brief["tasks"], 1):
        where = ", ".join(str(t["facts"][k]) for k in ("locality", "county", "region",
                                                       "country", "constituency", "party")
                          if t["facts"].get(k))
        lines.append(f"{n}. {t['name']}" + (f"  ({where})" if where else "")
                     + f"  [{t['type']} {t['entity']}] — {t['property']}")
        cur = t["current"]
        if cur:
            lines.append(f"   we hold: {cur['value']} since {cur['since']}"
                         + ("" if cur["dated"] else " (the date a source mentioned it)")
                         + " — " + ", ".join(s["url"] for s in cur["sources"]))
        else:
            lines.append("   we hold: nothing")
        for f in t["findings"]:
            lines.append(f"   - {f['text']}")
        if t.get("last_attempt"):
            a = t["last_attempt"]
            lines.append(f"   last searched {a['at'][:10]} by {a['by']}: {a['outcome']}"
                         + (f" — {a['note']}" if a.get("note") else ""))
        lines.append(f"   ASK: {t['ask']}")
    lines += ["", "THE RULES:", *[f"  - {x}" for x in brief["rules"]],
              "", "DO NOT: " + "; ".join(brief["do_not"]),
              "", "RETURN exactly this JSON: one outcome per task, and the documents "
                  "(drop keys you have nothing for):",
              json.dumps(brief["results_shape"], indent=1)]
    return "\n".join(lines)


def render_refresh(out: dict) -> str:
    """The summary line and where the briefs went, for the CLI."""
    lines = [f"refresh {out['label']}: {out['tasks']} task(s) over {out['members']} "
             f"member(s), in {len(out['briefs'])} brief(s)"]
    searched = [h for h in out["held_back"] if h.get("searched")]
    claimed = [h for h in out["held_back"] if h.get("claimed_by")]
    if searched:
        lines.append(f"held back: {len(searched)} searched recently with nothing "
                     "newer — `--retry` to send them anyway")
    if claimed:
        lines.append(f"held back: {len(claimed)} being refreshed by someone else ("
                     + ", ".join(sorted({h['claimed_by'] for h in claimed})) + ")")
    if out.get("claimed"):
        lines.append(f"claimed {out['claimed']} task(s); recording the results gives them back")
    return "\n".join(lines)


# ------------------------------------------------------------------- record


def refresh_record(store: Store, schema: Schema, results: dict, *,
                   cfg: Config | None = None) -> dict[str, Any]:
    """Record what a refresh researcher returned (D49): documents through `check`
    into one changeset, an outcome per task in the log, and what the rules say
    about each proposal's support."""
    from .scopes import _record_document
    from .who import WhoError, acting_as
    cfg = cfg or load_config()
    checked = check_outcomes(store, schema, results.get("outcomes") or [])
    try:
        who = acting_as(store.current_who(), results.get("researcher") or "refresh")
    except WhoError as exc:
        raise RefreshError(f"researcher: {exc}") from exc
    meta = results.get("refresh") or {}
    target = meta.get("target") or {}
    props = meta.get("props")
    label = "refresh " + (target.get("scope") or target.get("type") or "entities") + \
        (f": {', '.join(props)}" if props else "")
    cs_id = store.new_changeset(label, scope=target.get("scope"), who=who)
    refresh_id = new_id("refresh")
    now = utcnow()
    store.db.execute(
        "INSERT INTO refreshes(id, label, target, props, contributor, agent, changeset_id, "
        "created_at) VALUES (?,?,?,?,?,?,?,?)",
        (refresh_id, label, json.dumps(target), json.dumps(props), who.handle, who.agent,
         cs_id, now))
    for o in checked:
        record_attempt(store, o, who=who, changeset_id=cs_id, refresh_id=refresh_id, at=now)
    store.commit()
    documents = [_record_document(store, schema, d, cfg=cfg, changeset_id=cs_id)
                 for d in results.get("documents") or []]
    for d in documents:
        # a cited page that could not be read is a search that came up empty
        for o in d.pop("unreachable", []):
            record_attempt(store, o, who=who, changeset_id=cs_id, refresh_id=refresh_id)
    store.commit()

    staged = store.query("SELECT * FROM claims WHERE changeset_id=? AND status='staged' "
                         "ORDER BY created_at, id", (cs_id,))
    from .support import support_of
    support: dict[str, int] = {}
    for c in staged:
        v = support_of(store, schema, c)["verdict"]
        support[v] = support.get(v, 0) + 1
    warnings = []
    touched = {(c.entity_id, c.property) for c in staged}
    for o in checked:
        if o["outcome"] == "updated" and not any(
                (o["entity"], p) in touched for p in o["property"].split("|")):
            warnings.append(f"{o['entity']} {o['property']}: reported updated, but nothing "
                            "about it was staged")
    # the researcher's leases on the tasks it reported on go back (D51c)
    from .scopes import live_lease
    for o in checked:
        held = live_lease(store, TASK_SCOPE, task_key(o["entity"], o["property"]))
        if held and held["by"] == str(who):
            store.db.execute("UPDATE leases SET released_at=? WHERE id=?", (utcnow(), held["id"]))
    store.commit()
    if store.changeset_empty(cs_id):
        store.close_changeset(cs_id)        # nothing waits on a decision
    counts: dict[str, int] = {}
    for o in checked:
        counts[o["outcome"]] = counts.get(o["outcome"], 0) + 1
    return {"refresh_id": refresh_id, "changeset": cs_id, "label": label,
            "outcomes": counts, "documents": documents, "staged": len(staged),
            "support": support, "warnings": warnings}


def check_outcomes(store: Store, schema: Schema, outcomes: list[dict]) -> list[dict]:
    """Each outcome names an entity we hold, a property and a known outcome."""
    checked = []
    for o in outcomes:
        outcome = o.get("outcome")
        if outcome not in OUTCOMES:
            raise RefreshError(f"outcome {outcome!r} for {o.get('entity')} "
                               f"{o.get('property')}: it is one of {', '.join(OUTCOMES)}")
        try:
            entity = resolve_ref(store, schema, o["entity"])
        except (WriteError, KeyError) as exc:
            raise RefreshError(f"outcome names no entity we hold: {o.get('entity')!r}") from exc
        if not o.get("property"):
            raise RefreshError(f"outcome for {o['entity']} names no property")
        checked.append({**o, "entity": entity})
    return checked


def record_attempt(store: Store, outcome: dict, *, who, changeset_id: str,
                   refresh_id: str | None = None, sweep_id: str | None = None,
                   at: str | None = None) -> str:
    """One search, in the log: by a refresh (D49) or a research run (D55)."""
    id_ = new_id("attempt")
    store.db.execute(
        "INSERT INTO attempts(id, refresh_id, entity_id, property, outcome, note, "
        "contributor, agent, changeset_id, created_at, sweep_id) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (id_, refresh_id, outcome["entity"], outcome["property"], outcome["outcome"],
         outcome.get("note"), who.handle, who.agent, changeset_id, at or utcnow(), sweep_id))
    return id_


def render_refresh_record(r: dict) -> str:
    lines = [f"{r['label']}: recorded as {r['refresh_id']} in {r['changeset']}"]
    if r["outcomes"]:
        lines.append("outcomes: " + ", ".join(f"{n} {k.replace('_', ' ')}"
                                              for k, n in sorted(r["outcomes"].items())))
    for d in r["documents"]:
        if d.get("error"):
            lines.append(f"  {d['url']}: not recorded — {d['error']}")
        else:
            verdicts = ", ".join(f"{n} {v}" for v, n in d.get("verdicts", {}).items())
            lines.append(f"  {d['url']}: {verdicts or 'nothing'}")
            for x in d.get("refused") or []:
                lines.append(f"    refused {x['mention']}: {x['why']}")
    if r["staged"]:
        lines.append(f"staged {r['staged']} claim(s): "
                     + ", ".join(f"{r['support'][v]} {v.replace('_', ' ')}"
                                 for v in ("supported", "unclear", "not_supported")
                                 if r["support"].get(v)))
        if r["support"].get("unclear"):
            lines.append(f"next: `analects refresh support-brief --changeset {r['changeset']}` "
                         "for a checker, then `analects review --queue`")
        else:
            lines.append(f"next: `analects review --queue --changeset {r['changeset']}`")
    for w in r["warnings"]:
        lines.append(f"  ! {w}")
    return "\n".join(lines)


# ------------------------------------------------------------ the searched log


def last_attempts(store: Store, entity_id: str) -> dict[str, dict]:
    """The latest attempt per property on an entity."""
    out: dict[str, dict] = {}
    for r in store.query("SELECT * FROM attempts WHERE entity_id=? ORDER BY created_at, id",
                         (entity_id,)):
        by = f"{r.contributor or ''}/{r.agent}" if r.agent else (r.contributor or "?")
        out[r.property] = {"at": r.created_at, "by": by, "outcome": r.outcome, "note": r.note}
    return out


def searched(store: Store, entity_id: str, prop: str,
             attempts: dict[str, dict]) -> dict | None:
    """The attempt that found nothing for this property, if nothing has been merged
    about it since: a result that still stands (D49)."""
    a = attempts.get(prop)
    if not a:
        for p in prop.replace("|", ",").split(","):
            a = a or attempts.get(p)
    if not a or a["outcome"] not in SEARCHED:
        return None
    props = prop.replace("|", ",").split(",")
    marks = ",".join("?" for _ in props)
    newer = store.query(
        f"SELECT 1 FROM claims WHERE entity_id=? AND property IN ({marks}) "
        "AND status='merged' AND merged_at > ? LIMIT 1", (entity_id, *props, a["at"]))
    return None if newer else a


# ------------------------------------------------------------------ support


def support_brief(store: Store, schema: Schema, *, changeset: str | None = None,
                  from_: str | None = None, include_not_supported: bool = False,
                  researcher: str | None = None) -> dict[str, Any]:
    """Staged proposals the rules could not read, for a checker agent (D49b)."""
    from .sources import capture_text
    from .support import checker_verdict, rule_support
    from .privacy import withheld
    rows = _staged_claims(store, changeset=changeset, from_=from_)
    want = ("unclear", "not_supported") if include_not_supported else ("unclear",)
    hidden = withheld(store)
    items = []
    for c in rows:
        if checker_verdict(store, c.id) or c.id in hidden or c.entity_id in hidden:
            continue
        rule = rule_support(store, schema, c)
        if rule.verdict not in want:
            continue
        ev = store.get("events", c.event_id)
        src = store.get("sources", ev.source_id)
        text = capture_text(store, ev.source_id, ev.get("capture_sha")) or ""
        items.append({"target": c.id, "entity": _label(store, schema, c.entity_id),
                      "property": c.property, "value": render_value(json.loads(c.value)),
                      "valid_from": c.get("valid_from"), "quote": ev.quote,
                      "context": _context(text, ev.quote), "url": src.url_raw,
                      "rule": rule.json()})
    return {
        "items": items,
        "rules": [
            "Judge only whether the quote, read in its context, states the value (and the "
            "date, where one is given). Not whether it is true, and not what else you know.",
            "`supported`: it says so. `not_supported`: it says something else in its place. "
            "`unclear`: it does not say, either way.",
            "One line of why: the words that decide it.",
        ],
        "do_not": ["write to the graph", "run any analects command", "look anything up"],
        "results_shape": {"researcher": researcher or "checker",
                          "judgements": [{"target": i["target"],
                                          "verdict": "<supported | unclear | not_supported>",
                                          "why": "<the words that decide it>"}
                                         for i in items]},
    }


def render_support_brief(brief: dict) -> str:
    lines = [f"Check support: {len(brief['items'])} proposal(s) the rules could not read", ""]
    for n, i in enumerate(brief["items"], 1):
        lines.append(f"{n}. {i['entity']} — {i['property']} = {i['value']}"
                     + (f" from {i['valid_from']}" if i.get("valid_from") else "")
                     + f"  [{i['target']}]")
        lines.append(f"   quote: “{i['quote']}”")
        if i["context"] and i["context"] != i["quote"]:
            lines.append(f"   context: …{i['context']}…")
        lines.append(f"   source: {i['url']}")
        lines.append(f"   rules: {i['rule']['verdict']} — {i['rule']['why']}")
    lines += ["", "THE RULES:", *[f"  - {x}" for x in brief["rules"]],
              "", "DO NOT: " + "; ".join(brief["do_not"]),
              "", "RETURN exactly this JSON:", json.dumps(brief["results_shape"], indent=1)]
    return "\n".join(lines)


def support_record(store: Store, schema: Schema, results: dict) -> dict[str, Any]:
    """A checker's judgements: its own, beside the rule's, never in place of it."""
    from .support import VERDICTS
    from .who import WhoError, acting_as
    judgements = results.get("judgements") or []
    for j in judgements:
        if j.get("verdict") not in VERDICTS:
            raise RefreshError(f"verdict {j.get('verdict')!r} for {j.get('target')}: it is "
                               f"one of {', '.join(VERDICTS)}")
        row = store.get("claims", j.get("target") or "")
        if row is None:
            raise RefreshError(f"no claim or relation {j.get('target')!r}")
        if row.status != "staged":
            raise RefreshError(f"{j['target']} is already {row.status}: support is for "
                               "deciding a proposal, not re-deciding one")
    try:
        who = acting_as(store.current_who(), results.get("researcher") or "checker")
    except WhoError as exc:
        raise RefreshError(f"researcher: {exc}") from exc
    cs_id = store.new_changeset(f"support check: {len(judgements)} proposal(s)", who=who)
    now = utcnow()
    counts: dict[str, int] = {}
    for j in judgements:
        store.db.execute(
            "INSERT INTO judgements(id, target_table, target_id, verdict, why, contributor, "
            "agent, changeset_id, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (new_id("judgement"), "claims", j["target"], j["verdict"], j.get("why"),
             who.handle, who.agent, cs_id, now))
        counts[j["verdict"]] = counts.get(j["verdict"], 0) + 1
    store.commit()
    store.close_changeset(cs_id)            # a judgement is a note, not a proposal
    by = f"{who.handle}/{who.agent}" if who.agent else who.handle
    return {"changeset": cs_id, "by": by, "judged": counts}


def render_support_record(r: dict) -> str:
    counts = ", ".join(f"{n} {v.replace('_', ' ')}" for v, n in sorted(r["judged"].items()))
    return f"recorded {counts or 'nothing'}, judged by {r['by']} — `analects review --queue`"


def _staged_claims(store: Store, *, changeset: str | None = None, from_: str | None = None):
    if changeset:
        return store.query("SELECT * FROM claims WHERE changeset_id=? AND status='staged' "
                           "ORDER BY created_at, id", (changeset,))
    rows = store.query("SELECT c.* FROM claims c WHERE c.status='staged' "
                       "ORDER BY c.created_at, c.id")
    if from_:
        ids = set(store.changesets_from(from_))
        rows = [r for r in rows if r.changeset_id in ids]
    return rows


def _label(store: Store, schema: Schema, entity_id: str) -> str:
    from .relations import entity_label
    return entity_label(store, entity_id, schema)


def _context(text: str, quote: str, around: int = 240) -> str:
    """The quote with what surrounds it on the page, so a checker reads it in place."""
    if not text:
        return ""
    i = text.find(quote)
    if i < 0:
        i = text.lower().find(quote.lower())
    if i < 0:
        return ""
    return " ".join(text[max(0, i - around): i + len(quote) + around].split())
