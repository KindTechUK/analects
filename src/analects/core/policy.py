"""Which staged rows may merge themselves, and which wait for a person (D5, D33).

Every write is staged. What differs between an import of three thousand rows and
a hand-written claim that contradicts a filing is not *whether* they are staged,
but whether anyone has to look before they land. That is this module's whole job:
give each staged row a verdict, `auto` or `confirm`, and a reason when it waits.

A verdict comes from three things, in order:

1. **Rules nothing can relax.** An entity merge or unmerge always waits (hard
   rule 4). No setting reaches them.
2. **The policy for its operation**, from `analects.yaml`: `auto` or `confirm`, falling
   back to the global `write_policy`.
3. **Escalations.** A row whose operation is `auto` is still held back when it
   would do something consequential — contradict a value we already hold, rest on
   a quote nobody checked, create an entity the pack calls incomplete, or add a
   second entity that looks like one we have. Each of these was something a real
   session wanted to be asked about (D33).

Escalation only ever moves a row from `auto` to `confirm`. Nothing escalates
downward, so a stricter setting is never quietly loosened.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from ..packs.loader import Schema
from .config import Config, load_config
from .store import Row, Store
from .values import render_value

#: Operations that wait for a person whatever `analects.yaml` says (hard rule 4).
ALWAYS_CONFIRM = {"same_as", "unmerge", "revert"}

#: What `write_policy: confirm` means per operation, when `analects.yaml` names no rule
#: of its own. Evidence is safe to land — an event asserts nothing by itself, it
#: records what a document says. Judgements are not. `write_policy: auto` means
#: auto for everything here; escalations and hard rules still apply to both.
CONFIRM_POLICY = {
    "event": "auto",
    "claim": "auto",
    "relation": "auto",
    "defer": "auto",
    "question": "auto",
    "coverage": "auto",          # a count a document states, cited like a claim (D45b)
    "entity": "confirm",
    "truth": "confirm",
    "closure": "confirm",
    "different_from": "confirm",
}

#: Judgements a researcher proposes and a maintainer makes (D47k).
JUDGEMENTS = {"entity", "truth", "closure", "different_from", "same_as", "unmerge"}

#: The one reason a row waits that is not about the row itself.
WAITING_ON_ENTITY = "the entity it describes is still waiting"

#: Every escalation, so `analects.yaml` can be checked against the real list.
ESCALATIONS = ("contradicts_current", "unverified_quote", "incomplete_entity",
               "possible_duplicate")


def unknown_escalations(cfg: Config) -> list[str]:
    """Names in `escalate:` that this build does not know — almost always typos."""
    return sorted(set(cfg.get("escalate", default=None) or {}) - set(ESCALATIONS))


@dataclass
class Verdict:
    row_id: str
    table: str
    op: str
    action: str                                   # auto | confirm
    reasons: list[str] = field(default_factory=list)
    diff: str | None = None                       # what it would change

    def json(self) -> dict[str, Any]:
        out = {"id": self.row_id, "op": self.op, "action": self.action}
        if self.reasons:
            out["reasons"] = self.reasons
        if self.diff:
            out["diff"] = self.diff
        return out


def op_of(table: str, row: Row) -> str:
    if table == "decisions":
        return row.kind
    if table == "claims":
        return "claim"
    return {"events": "event", "entities": "entity", "truths": "truth",
            "deferred": "defer", "questions": "question",
            "closures": "closure", "coverage": "coverage"}.get(table, table)


def policy_for(op: str, cfg: Config) -> str:
    """confirm | auto for one operation.

    A per-operation rule in `analects.yaml` wins. Otherwise the global `write_policy`
    decides: `auto` means auto for everything, `confirm` means the per-operation
    defaults above — ask about judgements, let evidence land (D33).
    """
    if op in ALWAYS_CONFIRM:
        return "confirm"
    rules = cfg.get("policy", default=None) or {}
    if op in rules:
        return str(rules[op]).lower()
    if cfg.write_policy == "auto":
        return "auto"
    return CONFIRM_POLICY.get(op, "confirm")


def _escalation_enabled(name: str, cfg: Config) -> bool:
    """Escalations refine `confirm`; they never override `auto`.

    D5 is explicit that under `auto` only a fuzzy match and an entity merge still
    wait. A user who has said "do not ask me" must not find their session's work
    silently sitting in the staging area — so under `auto` the diffs are still
    computed and shown, but nothing is held back on their account.
    """
    if cfg.write_policy == "auto":
        return False
    rules = cfg.get("escalate", default=None)
    if rules is None:
        return True
    return bool(rules.get(name, True))


# --------------------------------------------------------------- the verdicts


def decide(store: Store, schema: Schema, rows: dict[str, list[Row]],
           cfg: Config | None = None,
           confirm: list[str] | None = None) -> dict[str, Verdict]:
    """A verdict for every staged row, keyed by row id.

    `confirm` names operations a person has already reviewed and accepted, so
    they count as decided here — and a claim waiting on one of those entities
    stops waiting (D33d).
    """
    cfg = cfg or load_config()
    reviewed = set(confirm or ())
    out: dict[str, Verdict] = {}
    from .contributors import Registry
    registry = Registry.load(cfg.dataset)
    owners: dict[str, Any] = {}

    # current values, once per entity rather than once per claim
    entity_ids = {r.entity_id for r in rows.get("claims", []) if r.get("entity_id")}
    current = _current_values(store, schema, entity_ids, cfg)
    staged_entities: dict[str, Verdict] = {}

    for table, table_rows in sorted(rows.items(), key=lambda kv: kv[0] != "entities"):
        for row in table_rows:
            op = op_of(table, row)
            action = policy_for(op, cfg)
            verdict = Verdict(row.id, table, op, action)
            if op in ALWAYS_CONFIRM:
                verdict.reasons.append(
                    "undoing merged work always waits for a person (D49e)" if op == "revert"
                    else "an entity merge always waits for a person (hard rule 4)")
                out[row.id] = verdict
                continue

            if table == "claims":
                _judge_claim(store, schema, row, verdict, current, staged_entities, cfg)
            elif table == "events" and not row.quote_verified:
                if _escalation_enabled("unverified_quote", cfg):
                    verdict.reasons.append(
                        "the quote was never checked against the source text")
            elif table == "entities":
                _judge_entity(store, schema, row, verdict, rows, cfg)
            if registry is not None:
                why = _contributor_reason(store, registry, row, op, owners)
                if why:
                    verdict.reasons.append(why)

            if verdict.reasons:
                verdict.action = "confirm"
            if op in reviewed and op not in ALWAYS_CONFIRM:
                verdict.action = "auto"
                verdict.reasons = []
            if table == "entities":
                staged_entities[row.id] = verdict
            out[row.id] = verdict
    return out


def _contributor_reason(store: Store, registry, row: Row, op: str,
                        cache: dict[str, Any]) -> str | None:
    """Why this row waits because of who sent it (D47k). Tightens only.

    A row nobody listed sent waits. A researcher's judgements wait for a
    maintainer, whatever the maintainer's own policy. An agent's rows wait while
    it is on probation in the scope — until a maintainer has accepted
    `probation_rows` of them there — and all the time while it is paused.
    """
    from .contributors import accepted
    cs_id = row.get("changeset_id")
    if cs_id not in cache:
        cs = store.get("changesets", cs_id or "")
        cache[cs_id] = cs
    cs = cache[cs_id]
    if cs is None or not cs.get("contributor"):
        return None                          # staged before anyone was named
    handle, agent, scope = cs.contributor, cs.get("agent"), cs.get("scope")
    if handle not in registry.people:
        return f"{handle} is not a listed contributor"
    if agent:
        problem = registry.agent_problem(handle, agent, scope)
        if problem:
            return problem
        key = ("accepted", handle, agent, scope)
        if key not in cache:
            cache[key] = accepted(store, registry, handle, agent, scope)
        n, need = cache[key], registry.probation_rows
        if n < need:
            return (f"{handle}/{agent} is on probation in {scope or 'no scope'} "
                    f"({n} of {need} accepted)")
        return None
    if not registry.is_maintainer(handle) and op in JUDGEMENTS:
        return f"{handle} is a researcher: a maintainer makes this judgement"
    return None


def _current_values(store: Store, schema: Schema, entity_ids: set[str],
                    cfg: Config) -> dict[str, dict[str, Any]]:
    """The merged state of each entity a staged claim touches."""
    from .claims import entity_state, relation_state
    out: dict[str, dict[str, Any]] = {}
    for entity_id in entity_ids:
        entity = store.get("entities", entity_id)
        if entity is None or entity.status != "merged":
            continue                 # a brand-new entity contradicts nothing
        try:
            spec = schema.entity(entity.type)
            state = dict(entity_state(store, spec, entity_id, cfg))
            edges, _ = relation_state(store, schema, entity_id, entity.type, cfg)
            state.update(edges)
            out[entity_id] = state
        except Exception:            # pragma: no cover - a read must never block review
            continue
    return out


def _judge_claim(store: Store, schema: Schema, row: Row, verdict: Verdict,
                 current: dict[str, dict[str, Any]], staged_entities: dict[str, Verdict],
                 cfg: Config) -> None:
    owner = staged_entities.get(row.entity_id)
    if owner is not None:
        # The entity is in this changeset too. A claim is a statement ABOUT an
        # entity, so it cannot land while the thing it describes is still waiting
        # — that would leave a merged claim hanging off an unmerged entity (D33d).
        if owner.action != "auto":
            verdict.reasons.append(WAITING_ON_ENTITY)
        return

    state = current.get(row.entity_id, {})
    st = state.get(row.property)
    if st is None or st.current is None:
        return                        # nothing to contradict

    stored = json.loads(row.value)
    if stored.get("ref"):
        verdict.op = "relation"
    was, now = render_value(st.current.stored), render_value(stored)
    if was == now:
        verdict.diff = f"{row.property}: {now} (corroborates)"
        return
    if row.retracted:
        verdict.diff = f"{row.property}: {now} withdrawn"
    elif row.kind in ("projection", "rumoured"):
        # Neither can displace a stated value (D7), so neither is a change to
        # what we believe — say which it is rather than showing an arrow.
        verdict.diff = (f"{row.property}: {now} "
                        f"[{'expected' if row.kind == 'projection' else 'rumoured'}]"
                        f", current stays {was}")
        return
    else:
        verdict.diff = f"{row.property}: {was} → {now}"
    if _escalation_enabled("contradicts_current", cfg):
        verdict.reasons.append(
            f"disagrees with what we hold: {row.property} is {was}")


def _judge_entity(store: Store, schema: Schema, row: Row, verdict: Verdict,
                  rows: dict[str, list[Row]], cfg: Config) -> None:
    """Pack hints are read HERE, over the whole changeset, not at write time.

    `create_requires` asks whether an entity is complete enough to exist. At the
    moment of creation the answer is almost always no — the id, the status and
    the operator arrive in the next few writes of the same session. Asking once
    the changeset is whole is the only time the question is answerable (D33b).
    """
    from .writes import _creation_warnings

    spec = schema.entity(row.type)
    fields, edges = _staged_shape(store, schema, row.id, rows)
    warnings = _creation_warnings(spec, fields, edges)
    if warnings and _escalation_enabled("incomplete_entity", cfg):
        verdict.reasons.extend(warnings)
    shown = ", ".join(f"{k}={v}" for k, v in list(fields.items())[:4])
    more = len(fields) - 4
    verdict.diff = (f"new {row.type} ({len(fields)} field"
                    f"{'' if len(fields) == 1 else 's'}"
                    + (f", {len(edges)} relation{'' if len(edges) == 1 else 's'}"
                       if edges else "")
                    + f"): {shown}" + (f" +{more} more" if more > 0 else ""))


def _staged_shape(store: Store, schema: Schema, entity_id: str,
                  rows: dict[str, list[Row]]) -> tuple[dict[str, str], dict[str, str]]:
    """Everything this changeset says about a staged entity, as fields and edges."""
    fields: dict[str, str] = {}
    edges: dict[str, str] = {}
    for claim in rows.get("claims", []):
        if claim.entity_id != entity_id:
            continue
        stored = json.loads(claim.value)
        if stored.get("ref"):
            edges[claim.property] = str(stored.get("label") or stored.get("value"))
        else:
            fields[claim.property] = render_value(stored)
    return fields, edges


# ------------------------------------------------------------------ applying


def split(verdicts: dict[str, Verdict]) -> tuple[list[str], list[str]]:
    """(ids that may merge themselves, ids that wait)."""
    auto = [v.row_id for v in verdicts.values() if v.action == "auto"]
    held = [v.row_id for v in verdicts.values() if v.action != "auto"]
    return auto, held


def why_held(verdict: Verdict) -> list[str]:
    """Why this row waits — its own reasons, else the policy that holds it."""
    return verdict.reasons or [f"your policy confirms every {verdict.op}"]


def held_reasons(verdicts: dict[str, Verdict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for v in verdicts.values():
        if v.action == "auto":
            continue
        for reason in why_held(v):
            counts[reason] = counts.get(reason, 0) + 1
    return counts
