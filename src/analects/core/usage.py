"""What a research run used, as whoever ran it says (D60).

A dataset about data centres is made with data centres. The Scottish scope took
five research runs and a session recording them, and nothing kept what they
used. analects never calls a model (D16, D49, D56), so it cannot measure a run: the
person or agent that ran it discloses it, in one shape whatever ran it.

- **One entry per model a run used:** its provider and model, how the numbers
  are known, and counts: requests, tokens by kind, searches and page fetches,
  active time. Every count may be null.
- **How it is known is said, including "not known".** An API or a CLI log
  gives exact counts (`measured`); a person reading a console reports them
  (`reported`); a guess is `estimated`. A chat app shows no tokens at all, so
  a run there is disclosed as its model and `known: unknown`: recorded, never
  skipped, never given invented numbers.
- **The token kinds are what every provider counts:** fresh input, input read
  from a cache, input written to one, and output, of which some may be
  reasoning. Output includes reasoning, as the providers bill it.
- **Counts only.** Nothing else is accepted: no prompt, no transcript, no path.
  A disclosure is signed and travels with the run's changeset like any sweep.

`analects footprint` turns these rows into an estimate. The rows are what was done;
the estimate is recomputed on every read, since its coefficients will improve.
"""

from __future__ import annotations

from typing import Any

from ..ids import new_id
from .store import STAGED_TABLES, Store, utcnow
from .writes import WriteError

KNOWN = ("measured", "reported", "estimated", "unknown")
TOKENS = ("input", "cached_input", "cache_write", "output", "reasoning")
TOOLS = ("web_searches", "page_fetches")
FIELDS = ("provider", "model", "known", "basis", "requests", "tokens", "tools",
          "active_seconds", "started_at", "ended_at", "note", "part")
#: What the work was: gathering this data, or mostly building the tool that
#: gathers it — a session can do both, and cannot be split. Shown apart.
PARTS = ("research", "tooling")

#: The provider a model name gives away, when a disclosure leaves it out.
PROVIDERS = (("claude", "anthropic"), ("gemini", "google"), ("gemma", "google"),
             ("gpt", "openai"), ("chatgpt", "openai"), ("o1", "openai"), ("o3", "openai"),
             ("o4", "openai"), ("mistral", "mistral"), ("magistral", "mistral"),
             ("codestral", "mistral"), ("command", "cohere"))

#: The shape, as the research prompt and the results skeleton give it.
SHAPE = {
    "provider": "<anthropic | google | openai | mistral | …>",
    "model": "<the model, as the tool names it>",
    "known": "<measured | reported | estimated | unknown>",
    "basis": "<how you know: API usage fields, a CLI's session log, a console, "
             "or 'the app shows none'>",
    "requests": "<model calls, or null>",
    "tokens": {"input": "<fresh input>", "cached_input": "<input read from a cache>",
               "cache_write": "<input written to a cache>",
               "output": "<output, reasoning included>", "reasoning": "<of which reasoning>"},
    "tools": {"web_searches": "<searches>", "page_fetches": "<pages read>"},
    "active_seconds": "<time the run spent working, or null>",
}

COLUMNS = {"input": "input_tokens", "cached_input": "cached_input_tokens",
           "cache_write": "cache_write_tokens", "output": "output_tokens",
           "reasoning": "reasoning_tokens"}


def provider_of(model: str) -> str | None:
    name = model.lower().split("/")[-1]
    for prefix, provider in PROVIDERS:
        if name == prefix or name.startswith(prefix + "-") or name.startswith(prefix + "."):
            return provider
    return None


def _placeholder(value: Any) -> bool:
    return isinstance(value, str) and value.strip().startswith("<")


def _count(what: str, value: Any) -> int | None:
    if value is None:
        return None
    if _placeholder(value):
        raise WriteError(f"{what} is still the placeholder {value}: give the count, or null "
                         "when it is not known")
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or value < 0 or value != int(value):
        raise WriteError(f"{what} is a count: a whole number, or null — not {value!r}")
    return int(value)


def check_usage(entries: Any) -> list[dict]:
    """One disclosure, checked and flattened into rows. Nothing but counts and
    how they are known gets through."""
    if isinstance(entries, dict):
        entries = [entries]
    if not isinstance(entries, list) or not entries:
        raise WriteError("usage is a list: one entry per model the run used")
    rows = []
    for e in entries:
        if not isinstance(e, dict):
            raise WriteError("each usage entry is an object: {model, known, tokens, …}")
        extra = sorted(set(e) - set(FIELDS))
        if extra:
            raise WriteError(f"usage carries counts only; unknown key(s) {', '.join(extra)}. "
                             f"Known: {', '.join(FIELDS)}")
        if _placeholder(e.get("model")):
            raise WriteError("usage is still the example shape: fill in the model and what "
                             "is known, or leave run.usage empty")
        model = str(e.get("model") or "").strip()
        if not model:
            raise WriteError("a usage entry names its model: every tool shows that much")
        tokens = e.get("tokens") or {}
        tools = e.get("tools") or {}
        for what, given, allowed in (("tokens", tokens, TOKENS), ("tools", tools, TOOLS)):
            if not isinstance(given, dict):
                raise WriteError(f"usage {what} is an object of counts")
            bad = sorted(set(given) - set(allowed))
            if bad:
                raise WriteError(f"unknown {what} kind(s) {', '.join(bad)}. "
                                 f"Known: {', '.join(allowed)}")
        counts = {k: _count(f"tokens.{k}", tokens.get(k)) for k in TOKENS}
        if counts["reasoning"] is not None and counts["output"] is not None \
                and counts["reasoning"] > counts["output"]:
            raise WriteError("reasoning is part of output: it cannot be larger")
        told = any(v is not None for k, v in counts.items())
        known = e.get("known") or ("reported" if told else "unknown")
        if known not in KNOWN:
            raise WriteError(f"known is one of {', '.join(KNOWN)}, not {known!r}")
        if known == "unknown" and told:
            raise WriteError("token counts with known: unknown — say how they are known "
                             "(measured, reported or estimated)")
        part = e.get("part") or "research"
        if part not in PARTS:
            raise WriteError(f"part is one of {', '.join(PARTS)}, not {part!r}")
        seconds = e.get("active_seconds")
        if seconds is not None and (isinstance(seconds, bool)
                                    or not isinstance(seconds, (int, float)) or seconds < 0):
            raise WriteError(f"active_seconds is a number of seconds, not {seconds!r}")
        rows.append({
            "provider": (str(e["provider"]).strip().lower() if e.get("provider")
                         else provider_of(model)),
            "model": model, "known": known, "part": part,
            "basis": str(e["basis"]).strip() if e.get("basis") else None,
            "requests": _count("requests", e.get("requests")),
            **{COLUMNS[k]: v for k, v in counts.items()},
            **{k: _count(f"tools.{k}", tools.get(k)) for k in TOOLS},
            "active_seconds": float(seconds) if seconds is not None else None,
            "started_at": e.get("started_at"), "ended_at": e.get("ended_at"),
            "note": " ".join(str(e["note"]).split()) if e.get("note") else None})
    return rows


def record_usage(store: Store, scope: str, rows: list[dict], *, changeset_id: str,
                 who, sweep_id: str | None = None, about: str | None = None,
                 label: str | None = None, local_only: bool = False) -> list[str]:
    ids = []
    for r in rows:
        id_ = new_id("usage")
        row = {"id": id_, "scope": scope, "sweep_id": sweep_id, "about_changeset": about,
               "changeset_id": changeset_id, "contributor": who.handle, "agent": who.agent,
               "label": label, **r, "local_only": int(local_only), "created_at": utcnow()}
        store.db.execute(f"INSERT INTO usage({', '.join(row)}) "
                         f"VALUES ({', '.join('?' for _ in row)})", tuple(row.values()))
        ids.append(id_)
    store.commit()
    return ids


def usage_add(store: Store, schema, scope: str, entries: Any, *, sweep: str | None = None,
              changeset: str | None = None, label: str | None = None) -> dict:
    """Disclose what a run used after it was recorded: a sweep, a changeset of
    work, or the scope's work in general (the session that recorded it)."""
    from .scopes import scope_get
    scope_get(store, schema, scope)
    rows = check_usage(entries)
    about, local_only = changeset, False
    if sweep:
        s = store.db.execute("SELECT scope, changeset_id, local_only FROM sweeps WHERE id=?",
                             (sweep,)).fetchone()
        if s is None:
            raise WriteError(f"no sweep {sweep}")
        if s["scope"] != scope:
            raise WriteError(f"sweep {sweep} is of {s['scope']}, not {scope}")
        about, local_only = s["changeset_id"], bool(s["local_only"])
    elif changeset and store.get("changesets", changeset) is None:
        raise WriteError(f"no changeset {changeset}")
    who = store.current_who()
    cs_id = store.new_changeset(f"usage {scope}" + (f": {label}" if label else ""),
                                scope=scope, who=who)
    ids = record_usage(store, scope, rows, changeset_id=cs_id, who=who, sweep_id=sweep,
                       about=about, label=label, local_only=local_only)
    if store.changeset_empty(cs_id):
        store.close_changeset(cs_id)        # a log, with nothing to decide
    return {"scope": scope, "changeset": cs_id, "ids": ids, "sweep": sweep,
            "about": about, "rows": rows}


def _outcome(store: Store, cs_id: str | None) -> str | None:
    """What became of the work a run paid for: rejected work still used energy."""
    if not cs_id:
        return None
    counts: dict[str, int] = {}
    for t in STAGED_TABLES:
        for status, n in store.db.execute(
                f"SELECT status, COUNT(*) FROM {t} WHERE changeset_id=? GROUP BY status",
                (cs_id,)):
            counts[status] = counts.get(status, 0) + n
    if not counts:
        return None
    if counts.get("rejected") and not counts.get("merged") and not counts.get("staged"):
        return "rejected"
    return "staged" if counts.get("staged") else "merged"


def usage_rows(store: Store, scope: str, also: list[str] | None = None, *,
               public: bool = False) -> list[dict]:
    """Every disclosure on a scope, oldest first, with what became of its work.
    `also` adds the scopes its data was worked through: a UK site's nations (D66f).
    `public` leaves out what was disclosed on runs kept local (D66)."""
    names = [scope, *(also or [])]
    marks = ",".join("?" for _ in names)
    out = []
    for r in store.db.execute("SELECT u.*, s.changeset_id AS sweep_cs FROM usage u "
                              "LEFT JOIN sweeps s ON s.id = u.sweep_id "
                              f"WHERE u.scope IN ({marks})"
                              # a run kept local, or on a sweep made local since
                              + (" AND u.local_only = 0 AND COALESCE(s.local_only, 0) = 0"
                                 # disclosed against a local sweep's changeset, not a sweep
                                 " AND (u.sweep_id IS NOT NULL OR NOT EXISTS (SELECT 1 FROM "
                                 "sweeps ls WHERE ls.changeset_id = u.about_changeset "
                                 "AND ls.local_only = 1))"
                                 if public else "")
                              + " ORDER BY u.created_at, u.id",
                              names):
        row = dict(r)
        row["work"] = _outcome(store, row.pop("sweep_cs") or row["about_changeset"])
        out.append(row)
    return out


def render_usage_added(out: dict) -> str:
    lines = [f"usage recorded on {out['scope']} in {out['changeset']}"
             + (f" for sweep {out['sweep']}" if out.get("sweep") else "")]
    for r in out["rows"]:
        lines.append("  " + describe(r))
    return "\n".join(lines)


def describe(r: dict) -> str:
    """One line: model, how known, and the counts that were given."""
    head = f"{r['model']} ({r['known']})"
    parts = []
    if r.get("requests") is not None:
        parts.append(f"{r['requests']} requests")
    for k, col in COLUMNS.items():
        if r.get(col) is not None and k != "reasoning":
            parts.append(f"{_short(r[col])} {k.replace('_', ' ')}")
    for k in TOOLS:
        if r.get(k) is not None:
            parts.append(f"{r[k]} {k.replace('_', ' ')}")
    return head + (": " + ", ".join(parts) if parts else ": no counts")


def _short(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 10_000:
        return f"{n / 1000:.0f}k"
    return str(n)
