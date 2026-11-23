"""MCP server: the four tools `read`, `check`, `write`, `review` (D17).

The handlers below are plain functions over analects.core — the same functions the CLI
calls — so the two surfaces cannot drift. They are importable without the `mcp`
package, which is what lets the tests exercise every op; `build_server()` imports
the SDK lazily and is the only part that needs it.

Ops that a later slice adds return a "not built yet" message naming the slice,
rather than a bare error, so an agent is never left guessing.
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..core import config as cfg
from ..core.config import load_config
from ..core.fetch import FetchError, fetch as fetch_page
from ..core.values import as_label
from ..core.read import entity_json, get_entity, history
from ..core.review import build_review, flag_duplicates
from ..core.sources import SourceError, audit_sources, render_audit
from ..core.store import open_store
from ..core.brief import (brief_json, build_brief, build_set_brief, query, render_brief,
                          set_brief_json, watch_list, watch_members)
from ..core.notes import open_deferred, open_questions
from ..core.paths import (DEFAULT_MAX_HOPS, DEFAULT_MAX_VISITS, find_paths,
                          render_paths)
from ..core.importers import ImportFailed, importers, run_import
from ..core.bundles import BundleError
from ..core.check import CheckError, check
from ..core.ops import OpsError, apply_op, run_ops
from ..core.resolve import dupes, find
from ..core.trace import render_trace, trace
from ..core.writes import (WriteError, declared_actor, merge, reject, reject_from,
                           resolve_ref)
from ..packs.loader import PackError, load_schema

NOT_YET: dict[str, int] = {}


@dataclass
class Hosted:
    """A hosted peer's fixed places, set by `analects serve` (D51). With it set, the
    graph is the peer's, whoever signed in is who writes, and no call may name a
    file on the host."""
    graph: Path
    dataset: Path
    publish: Callable[..., dict] | None = None


HOSTED: Hosted | None = None
#: Arguments that name files on the machine the server runs on.
PATH_ARGS = ("db", "dataset", "into", "path", "text_file")
#: Ops that act on the host's copy of the dataset, not on someone's research.
MAINTAINER_OPS = {"pull", "bundle_export", "publish", "import", "keep_local", "scope_share"}
#: Ops a hosted peer does not offer at all.
HOSTED_OFF = {"rebuild"}
_opened: ContextVar[list | None] = ContextVar("analects_opened_stores", default=None)


def _ctx(db: str | None = None, who: str | None = None):
    """The store, acting as whoever the call names (`who`), else the server's
    own identity: `$ANALECTS_AS`, and an agent called `mcp` if none is named (D47b).
    On a hosted peer, the peer's graph, as whoever signed in (D51b)."""
    from ..core.who import whoami
    schema = cfg.graph_schema(HOSTED.graph if HOSTED is not None else db)
    if HOSTED is not None:
        store = open_store(HOSTED.graph, wal=True)
        opened = _opened.get()
        if opened is not None:
            opened.append(store)
    else:
        store = open_store(cfg.db_path(db))
    store.who = whoami(who, surface="mcp")
    return store, schema


def _dispatch(tool: str, fn: Callable[..., dict], op: str, *, _token: Any = None,
              **kw: Any) -> dict[str, Any]:
    """Run one tool call: directly over stdio; on a hosted peer, as the person
    the request's token names, refusing what a hosted call may not do (D51).
    `_token` stands in for the request's token in tests and goldens."""
    if HOSTED is None:
        return fn(op, **kw)
    from ..core.contributors import Registry
    from ..core.who import signed_in
    if _token is None:
        from mcp.server.auth.middleware.auth_context import get_access_token
        _token = get_access_token()
    token = _token
    if token is None or not token.subject:
        return {"ok": False, "error": "sign in first"}
    named = [k for k in PATH_ARGS if kw.get(k)]
    if named:
        return {"ok": False, "error": f"this server keeps its own files: {', '.join(named)} "
                                      "cannot be given here. Pass the text itself."}
    if tool == "write" and op in HOSTED_OFF:
        return {"ok": False, "error": f"{op} is not offered by a hosted peer; run it on "
                                      "your own machine"}
    if tool == "write" and op in MAINTAINER_OPS:
        registry = Registry.load(HOSTED.dataset)
        if not (registry and registry.is_maintainer(token.subject)):
            return {"ok": False, "error": f"{op} acts on the peer's copy of the dataset: "
                                          "maintainers only"}
    stores = _opened.set([])
    try:
        with signed_in(token.subject, token.client_id):
            return fn(op, **kw)
    finally:
        for store in _opened.get() or []:
            store.close()
        _opened.reset(stores)


def _pending(op: str) -> dict[str, Any]:
    return {"ok": False,
            "error": f"op {op!r} is not built yet (arrives in slice {NOT_YET[op]})"}


def _fail(exc: Exception) -> dict[str, Any]:
    return {"ok": False, "error": str(exc)}


def handle_read(op: str, db: str | None = None, **kw: Any) -> dict[str, Any]:
    if op in NOT_YET:
        return _pending(op)
    try:
        # a dataset is not the server's graph: these never open it, so a graph
        # whose packs do not load together cannot stop them (D68b)
        if op == "verify":
            from ..core.verify import render_verify, verify
            # a dataset is checked against the packs it pins, not the default
            # graph's, as `analects bundle verify` does (D68)
            ds = kw.get("dataset") or cfg.dataset_dir()
            r = verify(ds, cfg.dataset_schema(ds),
                       since=kw.get("since"),
                       ids=kw.get("ids"))
            # `ok` is whether the call worked; whether the bundles pass is `verified`
            return {**r, "ok": True, "verified": r["ok"], "text": render_verify(r)}
        if op == "contributors":
            from ..core.contributors import Registry
            reg = Registry.load(kw.get("dataset") or cfg.dataset_dir())
            return {"ok": True, "contributors": reg.people if reg else {},
                    "probation_rows": reg.probation_rows if reg else None}
        if op in ("bundles", "dataset"):
            from ..core.bundles import bundle_list, dataset_info, render_dataset, render_list
            ds = kw.get("dataset") or cfg.dataset_dir()
            if op == "bundles":
                rows = bundle_list(ds)
                return {"ok": True, "bundles": rows, "text": render_list(rows)}
            info = dataset_info(ds, cfg.dataset_schema(ds))
            return {"ok": True, **info, "text": render_dataset(info)}
        store, schema = _ctx(db, kw.pop("who", None))
        if op == "page":
            # a page's text, read as a person's browser would (D64c): for a
            # researcher with no shell, what `analects read` saves
            from ..core.polite import Unread, read_page
            try:
                page = read_page(store, load_config(), kw["url"], kw.get("via"))
            except Unread as exc:
                return {"ok": False, "error": f"not read: {exc}"}
            return {"ok": True, "url": kw["url"], **page}
        if op == "whoami":
            from ..core.who import render_report, report
            r = report(store)
            return {"ok": True, **r, "text": render_report(r)}
        if op == "changesets":
            return {"ok": True, "changesets": store.changeset_list(
                open_only=kw.get("open_only", False), spec=kw.get("staged_by"))}
        if op == "schema":
            type_name = kw.get("type")
            if type_name:
                return {"ok": True, "schema":
                        schema.entity(type_name).model_dump(exclude_none=True)}
            return {"ok": True, "types": schema.concrete_types(),
                    "packs": sorted(schema.packs)}
        if op == "get":
            entity_id = resolve_ref(store, schema, kw["entity"], kw.get("type"))
            view = get_entity(store, schema, entity_id,
                              include_staged=kw.get("include_staged", False),
                              as_of=kw.get("as_of"), known_at=kw.get("known_at"))
            return {"ok": True, **entity_json(store, view)}
        if op == "brief":
            if kw.get("set"):
                ids, saved = watch_members(store, schema, kw["set"])
                props = kw.get("props") or saved
                return {"ok": True, **set_brief_json(
                    build_set_brief(store, schema, kw["set"], ids, props))}
            entity_id = resolve_ref(store, schema, kw["entity"])
            b = build_brief(store, schema, entity_id,
                            props=set(kw["props"]) if kw.get("props") else None,
                            since=kw.get("since"))
            # both forms: structured for tools, text for reading
            return {"ok": True, **brief_json(b),
                    "text": render_brief(b, schema, full=kw.get("full", False))}
        if op == "query":
            from ..core.brief import query_rows
            views = query(store, schema, kw["type"], kw.get("where") or [],
                          as_of=kw.get("as_of"), known_at=kw.get("known_at"))
            columns = list(kw.get("columns") or [])
            if kw.get("sort") and kw["sort"] not in columns:
                columns.append(kw["sort"])
            rows = query_rows(views, columns, sort=kw.get("sort"),
                              desc=kw.get("desc", False), limit=kw.get("limit"))
            if not columns:
                return {"ok": True, "matches": [{"id": r["id"], "name": as_label(r["name"])}
                                                for r in rows]}
            return {"ok": True, "matches": rows}
        if op in ("sql", "sql_schema", "queries", "query_run"):
            from ..core import views as v
            if op == "sql_schema":
                rows = v.sql_schema(store, schema)
                return {"ok": True, "tables": rows, "text": v.render_schema(rows)}
            if op == "queries":
                rows = v.queries(store, schema)
                return {"ok": True, "queries": rows, "text": v.render_queries(rows)}
            if op == "query_run":
                r = v.query_run(store, schema, kw["name"], params=kw.get("params"),
                                limit=kw.get("limit") or v.ROW_LIMIT)
            else:
                r = v.run_sql(store, schema, kw.get("text") or "", params=kw.get("params"),
                              limit=kw.get("limit") or v.ROW_LIMIT)
            return {"ok": True, **r, "text": v.render_rows(r)}
        if op == "related":
            from ..core.related import related, render_related
            r = related(store, schema, resolve_ref(store, schema, kw["entity"]),
                        limit=kw.get("limit") or 10, edges=kw.get("edges"),
                        type_name=kw.get("type"))
            return {"ok": True, **r, "text": render_related(r)}
        if op == "deferred":
            entity_id = resolve_ref(store, schema, kw["entity"]) if kw.get("entity") else None
            rows = open_deferred(store, entity_id, unattached=entity_id is None)
            return {"ok": True, "deferred": [{"id": r.id, "text": r.text, "reason": r.reason,
                                              "source": r.source_url} for r in rows]}
        if op == "questions":
            entity_id = resolve_ref(store, schema, kw["entity"]) if kw.get("entity") else None
            return {"ok": True, "questions": [{"id": q.id, "entity": q.entity_id,
                                               "text": q.text}
                                              for q in open_questions(store, entity_id)]}
        if op == "find":
            result = find(store, schema, kw.get("text") or kw.get("entity") or "",
                          kw["type"], fields=kw.get("fields") or {})
            return {"ok": True, **result.json()}
        if op == "path":
            start = resolve_ref(store, schema, kw["entity"])
            end = resolve_ref(store, schema, kw["to"])
            result = find_paths(
                store, schema, start, end, cfg=load_config(),
                max_hops=kw.get("max_hops") or DEFAULT_MAX_HOPS,
                limit=kw.get("limit") or 3, as_of=kw.get("as_of"),
                known_at=kw.get("known_at"),
                include_rumoured=kw.get("include_rumoured", False),
                max_visits=kw.get("max_visits") or DEFAULT_MAX_VISITS,
                max_degree=kw.get("max_degree"))
            return {"ok": True, **result.json(),
                    "text": render_paths(result, schema)}
        if op == "audit":
            audits = audit_sources(store, kw.get("source"))
            return {"ok": True, "sources": [a.json() for a in audits],
                    "unsupported": sum(len(a.unsupported) for a in audits),
                    "vague": sum(len(a.vague) for a in audits),
                    "text": render_audit(audits)}
        if op == "dupes":
            return {"ok": True, "pairs": [p.json() for p in dupes(store, schema,
                                                                   kw.get("type"))]}
        if op == "importers":
            return {"ok": True, "importers": [
                {"name": i.name, "description": i.description}
                for i in sorted(importers().values(), key=lambda i: i.name)]}
        if op == "watchlists":
            return {"ok": True, "watchlists": watch_list(store)}
        if op == "history":
            entity_id = resolve_ref(store, schema, kw["entity"])
            return {"ok": True, "claims": history(store, entity_id, kw["property"],
                                                  load_config(), schema=schema)}
        if op in ("sweep_plan", "scope"):
            from ..core.scopes import render_sweep_plan, sweep_plan
            plan = sweep_plan(store, schema, kw["set"])
            return {"ok": True, **plan, "text": render_sweep_plan(plan)}
        if op == "sweep_brief":
            if not kw.get("channel"):
                # the prompt for a research run over the scope (D55)
                from ..core.research import render_research_prompt, research_prompt
                prompt = research_prompt(store, schema, kw["set"], limit=kw.get("limit"))
                return {"ok": True, **prompt, "text": render_research_prompt(prompt)}
            from ..core.scopes import render_sweep_brief, sweep_brief
            brief = sweep_brief(store, schema, kw["set"], kw["channel"])
            return {"ok": True, **brief, "text": render_sweep_brief(brief)}
        if op in ("gaps", "coverage", "gap_rules"):
            from ..core import gaps
            if op == "gap_rules":
                rows = gaps.rules_of(schema, kw.get("type"))
                return {"ok": True, "types": rows, "text": gaps.render_rules(rows)}
            label, members = gaps.members_of(store, schema, scope=kw.get("set"),
                                             type_name=kw.get("type"), ids=kw.get("ids"))
            if op == "coverage":
                grid = gaps.coverage(store, schema, members, kw["by"],
                                     props=kw.get("props"), label=label)
                return {"ok": True, **grid, "text": gaps.render_coverage(grid)}
            r = gaps.gap_report(store, schema, members, label=label, rules=kw.get("rules"),
                                props=kw.get("props"),
                                include_dismissed=kw.get("include_dismissed", False))
            return {"ok": True, **r, "text": gaps.render_report(r)}
        if op == "refresh_brief":
            from ..core.refresh import refresh_brief, render_refresh, render_refresh_brief
            r = refresh_brief(store, schema, scope=kw.get("set"), type_name=kw.get("type"),
                              ids=kw.get("ids"), props=kw.get("props"),
                              rules=kw.get("rules"), limit=kw.get("limit"),
                              split=kw.get("split") or 1, retry=kw.get("retry", False),
                              researcher=kw.get("researcher"))
            return {"ok": True, **r, "text": "\n\n".join(
                [render_refresh(r)] + [render_refresh_brief(b) for b in r["briefs"]])}
        if op == "support_brief":
            from ..core.refresh import render_support_brief, support_brief
            b = support_brief(store, schema, changeset=kw.get("changeset"),
                              from_=kw.get("staged_by"),
                              include_not_supported=kw.get("include_not_supported", False),
                              researcher=kw.get("researcher"))
            return {"ok": True, **b, "text": render_support_brief(b)}
        if op == "log":
            from ..core.contributors import Registry
            from ..core.log import build_log, render_log
            r = build_log(store, scope=kw.get("set"), by=kw.get("staged_by"),
                          since=kw.get("since"),
                          registry=Registry.load(kw.get("dataset") or cfg.dataset_dir()))
            return {"ok": True, **r, "text": render_log(r)}
        if op == "footprint":
            from ..core.footprint import footprint, render_footprint
            from ..core.scopes import scope_get
            scope_get(store, schema, kw["set"])
            fp = footprint(store, kw["set"], zone=kw.get("zone"))
            return {"ok": True, **fp, "text": render_footprint(fp)}
        if op == "candidates":
            from ..core.scopes import candidate_list
            return {"ok": True, "candidates": candidate_list(
                store, kw["set"], open_only=kw.get("open_only", False))}
        if op == "trace":
            entity_id = resolve_ref(store, schema, kw["entity"])
            result = trace(store, schema, entity_id, kw.get("property"))
            return {"ok": True, **result, "text": render_trace(result)}
        return {"ok": False, "error": f"unknown read op {op!r}"}
    except (WriteError, PackError, SourceError, KeyError, ValueError, BundleError) as exc:
        return _fail(exc)


def handle_write(op: str, db: str | None = None, **kw: Any) -> dict[str, Any]:
    """Every write op goes through the one dispatcher in core.ops (D17)."""
    kw = {k: v for k, v in kw.items() if v is not None}
    try:
        if op == "rebuild":
            # a new graph from the dataset alone: the server's graph is not opened (D68b)
            from ..core.bundles import rebuild, render_rebuild
            r = rebuild(Path(kw["dataset"]), Path(kw["into"]), cfg.dataset_schema(kw["dataset"]),
                        force=kw.get("force", False))
            return {"ok": True, **r, "text": render_rebuild(r)}
        store, schema = _ctx(db, kw.pop("who", None))
        if op == "pull":
            from ..core.bundles import pull, render_pull
            r = pull(store, schema, kw.get("dataset") or cfg.dataset_dir(),
                     git=kw.get("git", True), stage_dupes=kw.get("stage", False))
            return {"ok": True, **r, "text": render_pull(r)}
        if op == "keep_local":
            from ..core.bundles import keep_local
            return {"ok": True, **keep_local(store, kw.get("ids") or [kw["id"]], kw["why"])}
        if op == "bundle_export":
            from ..core.bundles import export, render_export
            r = export(store, schema, kw.get("dataset") or cfg.dataset_dir(),
                       changeset=kw.get("changeset"))
            return {"ok": True, **r, "text": render_export(r)}
        if op == "changeset_start":
            return {"ok": True, "changeset": store.start_changeset(
                kw.get("intent") or kw.get("text"), kw.get("scope"))}
        if op == "ops":
            result = run_ops(store, schema, kw.get("ops") or [])
            return {"ok": True, **result.json()}
        if op == "event" and kw.pop("fetch", False) and not kw.get("text"):
            # The same gate the CLI uses, so neither surface can fetch when the
            # other would refuse (D39).
            kw["text"] = fetch_page(kw["source"], load_config())
        if op == "import":
            outcome = run_import(store, schema, kw["name"], kw.get("path"),
                                 limit=kw.get("limit"),
                                 merge_after=kw.get("merge", True),
                                 published_at=kw.get("published_at"),
                                 accept_new=kw.get("accept_new"),
                                 actor=declared_actor(None, default="agent"),
                                 surface="mcp", refresh=bool(kw.get("refresh")))
            return {"ok": True, **outcome.json()}
        if op == "publish":
            if HOSTED is None or HOSTED.publish is None:
                return {"ok": False, "error": "publish is a hosted peer's: locally, "
                                              "`analects bundle export` and open a pull request"}
            r = HOSTED.publish(store, schema)
            return {"ok": True, **r}
        if op == "refresh_claim":
            from ..core.refresh import refresh_brief, render_refresh, render_refresh_brief
            r = refresh_brief(store, schema, scope=kw.get("scope"), type_name=kw.get("type"),
                              ids=kw.get("ids"), props=kw.get("props"),
                              limit=kw.get("limit"), researcher=kw.get("researcher"),
                              claim=True, hours=kw.get("hours"))
            return {"ok": True, **r, "text": "\n\n".join(
                [render_refresh(r)] + [render_refresh_brief(b) for b in r["briefs"]])}
        if op == "task_claim":
            # claim named refresh tasks for someone refreshing from their own graph
            from ..core.refresh import TASK_SCOPE, _researcher, task_key
            from ..core.scopes import LEASE_HOURS, take_lease
            who = _researcher(store, kw.get("researcher"))
            claimed, refused = [], []
            for t in kw.get("results", {}).get("tasks") or []:
                try:
                    take_lease(store, TASK_SCOPE, task_key(t["entity"], t["property"]), who,
                               hours=kw.get("hours") or LEASE_HOURS, what="refreshed")
                    claimed.append(t)
                except WriteError as exc:
                    refused.append({**t, "why": str(exc)})
            return {"ok": True, "claimed": claimed, "refused": refused}
        if op in ("refresh_record", "support_record"):
            from ..core import refresh
            if op == "refresh_record":
                r = refresh.refresh_record(store, schema, kw["results"])
                return {"ok": True, **r, "text": refresh.render_refresh_record(r)}
            r = refresh.support_record(store, schema, kw["results"])
            return {"ok": True, **r, "text": refresh.render_support_record(r)}
        if op in ("query_save", "query_rm"):
            from ..core import views as v
            if op == "query_rm":
                if not v.query_rm(store, kw["name"]):
                    return {"ok": False, "error": f"no query {kw['name']!r} saved in this graph"}
                return {"ok": True, "removed": kw["name"]}
            return {"ok": True, **v.query_save(store, schema, kw["name"], kw.get("text") or "",
                                               kw.get("note"))}
        if op == "revert":
            from ..core.revert import render_staged_revert, stage_revert
            r = stage_revert(store, kw.get("changeset") or kw["id"], kw.get("why") or "")
            return {"ok": True, **r, "text": render_staged_revert(r)}
        if op == "gap_dismiss":
            from ..core.gaps import dismiss
            return {"ok": True, **dismiss(store, schema, kw["entity"], kw["rule"],
                                          prop=kw.get("property"), why=kw.get("why") or "")}
        if op == "usage_add":
            from ..core.usage import render_usage_added, usage_add
            out = usage_add(store, schema, kw["scope"], kw.get("usage"),
                            sweep=kw.get("sweep"), changeset=kw.get("changeset"),
                            label=kw.get("label"))
            return {"ok": True, **out, "text": render_usage_added(out)}
        if op in ("scope_add", "channel_add", "channels_from_pack", "sweep_record",
                  "sweep_import_list", "candidate_resolve", "scope_share", "sweep_claim",
                  "sweep_release"):
            return _scope_write(store, schema, op, kw)
        result = apply_op(store, schema, {"op": op, **kw})
        return {"ok": True, "id": result.id, "reused": result.reused,
                "warnings": result.warnings}
    except (OpsError, ImportFailed, WriteError, SourceError, PackError, ValueError,
            KeyError, FetchError, BundleError) as exc:      # WhoError is a ValueError
        return _fail(exc)


def _scope_write(store, schema, op: str, kw: dict) -> dict[str, Any]:
    """Scopes, channels, sweeps and candidates (D45). Configuration and working
    state, not graph data, so they do not go through the ops dispatcher."""
    from ..core import scopes
    actor = declared_actor(kw.get("by"), default="agent")
    if op == "scope_add":
        sc = scopes.scope_add(store, schema, kw["name"], type_name=kw["type"],
                              where=kw.get("where"), ids=kw.get("ids"),
                              props=kw.get("props"), anchor=kw.get("anchor"),
                              anchor_edges=kw.get("anchor_edges"),
                              criteria=kw.get("criteria"), exclusions=kw.get("exclusions"))
        members, excluded = scopes.scope_members(store, schema, kw["name"])
        return {"ok": True, "scope": sc, "members": len(members), "excluded": len(excluded)}
    if op == "channel_add":
        id_ = scopes.channel_add(store, kw["scope"], kw["name"], kind=kw["channel_kind"],
                                 how=kw.get("how"), role=kw.get("role", "discovery"),
                                 cadence_days=kw.get("cadence_days"),
                                 local_only=kw.get("local_only", False), note=kw.get("note"))
        return {"ok": True, "id": id_}
    if op == "channels_from_pack":
        return {"ok": True, **scopes.channels_from_pack(store, schema, kw["scope"])}
    if op == "sweep_record":
        return {"ok": True, **scopes.sweep_record(store, schema, kw["scope"], kw["results"],
                                                   actor=actor, surface="mcp")}
    if op == "sweep_import_list":
        return {"ok": True, **scopes.import_list(
            store, schema, kw["scope"], kw["channel"], kw["rows"], name_col=kw["name_col"],
            fields=kw.get("fields"), compare=kw.get("compare"), url=kw.get("url"),
            how=kw.get("how"), actor=actor, surface="mcp")}
    if op == "scope_share":
        from ..core.privacy import private_terms
        terms = private_terms()
        return {"ok": True, **scopes.scope_share(
            store, schema, kw.get("scope") or kw["name"],
            kw.get("dataset") or cfg.dataset_dir(), terms=terms)}
    if op == "sweep_claim":
        if kw.get("brief"):
            brief = scopes.sweep_brief(store, schema, kw["scope"], kw["channel"], claim=True,
                                       hours=kw.get("hours"), researcher=kw.get("researcher"))
            return {"ok": True, **brief, "text": scopes.render_sweep_brief(brief)}
        return {"ok": True, "lease": scopes.sweep_claim(
            store, schema, kw["scope"], kw["channel"], hours=kw.get("hours"),
            researcher=kw.get("researcher"), lease=kw.get("lease"))}
    if op == "sweep_release":
        return {"ok": True, "lease": scopes.sweep_release(store, kw["scope"], kw["channel"],
                                                          lease=kw.get("lease"))}
    c = scopes.candidate_resolve(store, schema, kw["id"], kw["disposition"],
                                 entity=kw.get("entity"), rule=kw.get("rule"),
                                 why=kw.get("why"), actor=actor, surface="mcp")
    return {"ok": True, "candidate": c}


def handle_review(op: str, db: str | None = None, **kw: Any) -> dict[str, Any]:
    if op in NOT_YET:
        return _pending(op)
    try:
        store, schema = _ctx(db, kw.pop("who", None))
        staged_by = kw.get("staged_by")
        if op in ("list", "diff"):
            target = store.changesets_from(staged_by) if staged_by else kw.get("changeset")
            reviews = build_review(store, schema, target, merged=(op == "diff"))
            if op == "list":
                for r in reviews:
                    flag_duplicates(store, schema, r)
            return {"ok": True, "changesets": [r.json() for r in reviews]}
        if op == "merge":
            counts = merge(store, kw.get("ids"), changeset_id=kw.get("changeset"),
                           all_=kw.get("all", False), schema=schema, from_=staged_by,
                           confirm=kw.get("confirm"), why=kw.get("why"),
                           actor=declared_actor(kw.get("by"), default="agent"),
                           surface="mcp")
            return {"ok": True, "merged": counts}
        if op == "confirm_match":
            # a human confirms one staged entity merge, by id (hard rule 4)
            decision = store.get("decisions", kw["id"])
            if decision is None or decision.kind not in ("same_as", "unmerge", "revert"):
                return {"ok": False, "error": f"{kw['id']} is not a staged entity merge "
                                              "or revert"}
            return {"ok": True, "merged": merge(
                store, [kw["id"]], why=kw.get("why"), surface="mcp",
                actor=declared_actor(kw.get("by"), default="agent"))}
        if op in ("queue", "decide"):
            return _queue(store, schema, op, kw)
        if op == "reject" and staged_by and not kw.get("id"):
            return {"ok": True, "rejected": reject_from(
                store, staged_by, kw.get("why"), surface="mcp",
                actor=declared_actor(kw.get("by"), default="agent"))}
        if op == "reject":
            return {"ok": True, "rejected": reject(
                store, kw["id"], kw.get("why"), surface="mcp",
                actor=declared_actor(kw.get("by"), default="agent"))}
        return {"ok": False, "error": f"unknown review op {op!r}"}
    except (WriteError, PackError, ValueError) as exc:
        return _fail(exc)


def _queue(store, schema, op: str, kw: dict) -> dict[str, Any]:
    """The review queue (D49c): list it with filters, or decide — a list of
    decisions, or one action for everything the filters select."""
    from ..core import queue
    members = None
    if kw.get("set") or kw.get("type"):
        from ..core.gaps import members_of
        _, members = members_of(store, schema, scope=kw.get("set"), type_name=kw.get("type"))
    decisions = kw.get("decisions")
    if op == "decide" and decisions:
        out = queue.apply_decisions(store, schema, decisions, why=kw.get("why"),
                                    actor=declared_actor(kw.get("by"), default="agent"),
                                    surface="mcp")
        return {"ok": True, **out, "text": queue.render_applied(out)}
    q = queue.build_queue(store, schema, changeset=kw.get("changeset"),
                          from_=kw.get("staged_by"), members=members, props=kw.get("props"),
                          support=kw.get("support"), source=kw.get("source"),
                          change=kw.get("change"), group_by=kw.get("group") or "source",
                          advice=kw.get("advice") if op == "queue" else None)
    if op == "queue":
        return {"ok": True, **q, "text": queue.render_queue(q)}
    action = kw.get("action")
    if action not in ("accept", "reject"):
        return {"ok": False, "error": "decide takes `decisions`, or `action` accept or reject "
                                      "for everything the filters select"}
    if not q["items"]:
        return {"ok": False, "error": "the filters select nothing"}
    out = queue.apply_decisions(store, schema, [{"id": i["id"], "action": action}
                                                for i in q["items"]],
                                why=kw.get("why"), surface="mcp",
                                actor=declared_actor(kw.get("by"), default="agent"))
    return {"ok": True, **out, "text": queue.render_applied(out)}


def handle_check(op: str = "check", db: str | None = None,
                 **kw: Any) -> dict[str, Any]:
    try:
        store, schema = _ctx(db)
        if op == "report":
            # a research run's report: every cited page read, its quotes checked,
            # and a results skeleton, with the pages' text inline (D56)
            from ..core.report import ReportError, prepare_report, render_prepared
            if not kw.get("report") or not kw.get("scope"):
                return {"ok": False, "error": "op=report needs `report` (its text) and "
                                              "`scope`"}
            try:
                prepared = prepare_report(store, schema, kw["scope"], kw["report"])
            except ReportError as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, **prepared, "text": render_prepared(prepared)}
        text = kw.get("text")
        if text is None and kw.get("text_file"):
            text = Path(kw["text_file"]).read_text()
        if text is None and kw.get("fetch"):
            text = fetch_page(kw["source"], load_config())
        if text is None:
            return {"ok": False,
                    "error": "pass the document you read, as `text` or `text_file`, "
                             "or fetch=true to read `source` now"}
        result = check(store, schema, text=text, url=kw["source"],
                       source_type=kw["type"], mentions=kw.get("mentions") or [],
                       published_at=kw.get("published_at"),
                       publisher=kw.get("publisher"),
                       text_file=kw.get("text_file"))
        return {"ok": True, **result.json()}
    except (CheckError, PackError, FetchError, KeyError) as exc:
        detail = f"missing argument {exc}" if isinstance(exc, KeyError) else exc
        return {"ok": False, "error": str(detail)}


def build_server(**hosted: Any):                     # pragma: no cover - needs the SDK
    """Build the server: over stdio with no arguments; with `auth=` and
    `auth_server_provider=`, the hosted peer's (D51).

    The SDK is v2, where FastMCP became MCPServer; v1 is still accepted so the
    server runs on either. Tool parameters are declared explicitly rather than
    with **kwargs, so the schema the agent sees is the real one.
    """
    try:
        from mcp.server import MCPServer as Server          # SDK v2
    except ImportError:                                      # pragma: no cover
        from mcp.server.fastmcp import FastMCP as Server     # SDK v1

    server = Server("analects", instructions=(
        "A research knowledge graph where every value cites a source. Read before "
        "writing; every write is staged and merged under the user's write policy."),
        **hosted)

    @server.tool()
    def read(op: str, entity: str | None = None, type: str | None = None,
             property: str | None = None, include_staged: bool = False,
             as_of: str | None = None, known_at: str | None = None,
             full: bool = False, set: str | None = None,
             props: list[str] | None = None, where: list[str] | None = None,
             since: str | None = None, text: str | None = None,
             fields: dict | None = None, to: str | None = None,
             max_hops: int | None = None, limit: int | None = None,
             include_rumoured: bool = False, max_visits: int | None = None,
             max_degree: int | None = None, source: str | None = None,
             open_only: bool = False, channel: str | None = None,
             staged_by: str | None = None, who: str | None = None,
             dataset: str | None = None, ids: list[str] | None = None,
             by: str | None = None, rules: list[str] | None = None,
             include_dismissed: bool = False, split: int | None = None,
             retry: bool = False, researcher: str | None = None,
             changeset: str | None = None, include_not_supported: bool = False,
             columns: list[str] | None = None, sort: str | None = None, desc: bool = False,
             params: dict | None = None, name: str | None = None,
             edges: list[str] | None = None, zone: str | None = None,
             url: str | None = None, via: str | None = None,
             db: str | None = None) -> dict:
        """Read the graph. Start every session with op="brief".

        ops: brief (entity, or set=<watchlist>; full; props; since), get, history,
        query (type, where), find (text, type, fields) — before creating anything,
        sweep_plan (set=<scope>: criteria, members, due channels, open candidates,
        coverage gaps and the evidence rules — the brief for a discovery sweep),
        candidates (set, open_only?), sweep_brief (set, limit?: the prompt for a
        research run over the scope — what we hold, what to find, where to look,
        what was tried — to hand to any researcher, who answers with an ordinary
        cited report; with channel: that channel's brief and the JSON to hand back),
        path (entity, to; max_hops), audit (source?), trace (entity, property?:
        every claim with its source, words, capture and who merged or rejected
        it, and why), dupes (type), deferred,
        questions, watchlists,
        importers, schema, whoami (who you are writing as, and your open
        changeset), changesets (open_only?, staged_by?: each changeset's owner,
        intent and counts), dataset (dataset?: its packs, shared settings, bundles,
        captures), bundles (dataset?: every bundle, oldest first), verify (dataset?,
        since? | ids?: the CI check on bundles; `verified` says whether they pass),
        contributors (dataset?: who may contribute, their roles and agents),
        gaps (set? = a scope or watchlist | type | ids, rules?, props?,
        include_dismissed?: every gap across the set, counted per rule and ranked as
        a worklist), coverage (set | type, by, props?: a grid of groups against
        properties), gap_rules (type?: what each type expects),
        log (set? = a scope, staged_by?, since?: who contributed what — changesets
        and what became of them, decisions, sweeps, candidates, channels being
        swept now). refresh_brief (set | type | ids, props?, rules?, limit?,
        split?, retry?, researcher?: a set's gaps as research tasks, dealt into
        `split` briefs, each with the JSON to hand back — write(op="refresh_record")
        records it) (D49). support_brief (changeset? | staged_by?,
        include_not_supported?: proposals whose quote the rules could not read
        against the value, for a checker; write(op="support_record")) (D49b).
        query (type, where, columns?, sort?, desc?, limit?, as_of?, known_at?:
        rows with the claims behind each column). sql (text = one SELECT, params?,
        limit?: read-only SQL over `current_values` — what we believe, one row per
        value with its claim ids — the per-type views `v_<type>` and every table),
        sql_schema (the tables and views you can read), queries (the packs' named
        diagnostics and this graph's saved ones), query_run (name, params?)
        (D50, D50b). related (entity, limit?, edges?, type?: what sits closest to
        it over current relations, ranked, each with its route — computed, never
        evidence) (D50c). A SQL answer is a pointer for research, not evidence.
        footprint (set = a scope, zone?: what making its data cost — energy, CO2e
        and water as ranges, estimated from what each run disclosed; runs that
        said "not known" are counted, never given numbers) (D60).
        page (url, via?: a page's text and its links, read through analects as a person's browser
        would — the page listing it first when `via` names one — at the server's
        pace; under fetch: record or on; nothing is written) (D64c).
        `as_of` asks what was true on a date; `known_at` what
        we believed then. `who` is "handle" or "handle/agent" to act as (D47b).
        """
        return _dispatch("read", handle_read, op, db=db, entity=entity, type=type, property=property,
                           include_staged=include_staged, as_of=as_of,
                           known_at=known_at, full=full, set=set, props=props,
                           where=where, since=since, text=text, fields=fields,
                           to=to, max_hops=max_hops, limit=limit,
                           include_rumoured=include_rumoured, max_visits=max_visits,
                           max_degree=max_degree, source=source, open_only=open_only,
                           channel=channel, staged_by=staged_by, who=who,
                           dataset=dataset, ids=ids, by=by, rules=rules,
                           include_dismissed=include_dismissed, split=split, retry=retry,
                           researcher=researcher, changeset=changeset,
                           include_not_supported=include_not_supported, columns=columns,
                           sort=sort, desc=desc, params=params, name=name, edges=edges,
                           zone=zone, url=url, via=via)

    @server.tool()
    def write(op: str, source: str | None = None, type: str | None = None,
              locator: str | None = None, quote: str | None = None,
              text: str | None = None, text_file: str | None = None,
              fetch: bool = False,
              published_at: str | None = None, publisher: str | None = None,
              observed_at: str | None = None, entity: str | None = None,
              property: str | None = None, value: str | None = None,
              from_event: str | None = None, kind: str = "stated",
              method: str | None = None, inputs: list[str] | None = None,
              low: str | None = None, high: str | None = None,
              retract: bool = False, on: str | None = None,
              valid_from: str | None = None,
              valid_to: str | None = None, period: str | None = None,
              ended_on: str | None = None, ended_by: str | None = None,
              fields: dict | None = None, edges: dict | None = None,
              subject: str | None = None, object: str | None = None,
              edge: str | None = None, attributes: dict | None = None,
              rejected_candidates: str | None = None,
              reason: str | None = None,
              id: str | None = None, into: str | None = None, why: str | None = None,
              drop: bool = False, name: str | None = None,
              ids: list[str] | None = None, where: list[str] | None = None,
              props: list[str] | None = None, a: str | None = None,
              b: str | None = None,
              ops: list | None = None, path: str | None = None,
              limit: int | None = None, merge: bool = True,
              accept_new: list[str] | None = None,
              scope: str | None = None, count: int | None = None,
              qualifier: str | None = None, as_of: str | None = None,
              anchor: str | None = None, anchor_edges: list[str] | None = None,
              criteria: str | None = None, exclusions: list[str] | None = None,
              channel_kind: str | None = None, how: str | None = None,
              role: str | None = None, cadence_days: int | None = None,
              local_only: bool = False, note: str | None = None,
              results: dict | None = None, disposition: str | None = None,
              rule: str | None = None, by: str | None = None,
              intent: str | None = None, who: str | None = None,
              dataset: str | None = None, changeset: str | None = None,
              force: bool = False, stage: bool = False, git: bool = True,
              channel: str | None = None, hours: float | None = None,
              lease: str | None = None, researcher: str | None = None,
              brief: bool = False, refresh: bool = False,
              usage: list[dict] | None = None, sweep: str | None = None,
              label: str | None = None,
              db: str | None = None) -> dict:
        """Stage a write. Always staged; nothing reaches the graph unmerged.

        ops: event, entity, claim, relation, truth (entity, text), defer (text,
        reason, entity?, source?), defer_resolve (id, into), defer_drop (id, why),
        ask (entity, text), answer (id, from_event | drop+why), watch_add (name,
        type+where | ids, props), watch_rm (name), merge_entities (a merged into
        b; from_event or why — waits for review confirm_match), unmerge (id, why),
        not_same (a, b, why), coverage (scope, count, from_event, qualifier?, as_of?:
        a cited "the set is N"). Scopes (D45): scope_add (name, type, anchor +
        anchor_edges | where | ids, criteria, exclusions), channel_add (scope, name,
        channel_kind, how, role, cadence_days, local_only), channels_from_pack
        (scope: the pack's standard places to look, filled in; returns added and
        skipped), sweep_import_list (scope, channel, rows: [{column: value}],
        name_col, fields?: {column: property}, compare?: {column: property}, url?,
        how?: another organisation's list as candidates on its own channel; returns
        proposals for open names and differs, kept as leads — D67c), sweep_record (scope,
        results={checked:[{channel, note}], candidates:[{name, channel, url?, fields?,
        member?, same_as?}], documents:[{url, source_type, text?, mentions}],
        outcomes:[{entity, property, outcome, note}], leads:[{text, url?, entity?}],
        lessons:[{channel, kind: playbook|trap, text}], new_channels:[{name, kind,
        how}], skipped:[{url, why}], report?, run?: {usage:[{provider, model,
        known: measured|reported|estimated|unknown, basis, requests, tokens:{input,
        cached_input, cache_write, output, reasoning}, tools:{web_searches,
        page_fetches}, active_seconds}]}} — how a research run's report is
        recorded (D55); every URL the report cites must land somewhere, and one
        that does not is kept as a lead (D56): documents
        go through `check` and are staged under the write policy, one with no text
        is fetched when analects.yaml says `fetch: record`),
        candidate_resolve (id, disposition, entity? | rule+why | why).
        usage_add (scope, usage=[{model, known, tokens?, tools?, …}], sweep? |
        changeset?, label?): say what a run used after it was recorded. You can
        say what model you are and how many searches and pages you read; if you
        cannot see your token counts, say known="unknown" rather than guess (D60).
        sweep_claim (scope, channel, hours?, researcher?, lease? to renew, brief?):
        claim a channel before sweeping it so nothing else in this graph does;
        brief=true claims and returns the researcher's brief in one step. A live
        claim refuses every other, yours included. sweep_release (scope, channel,
        lease?). Recording the sweep gives its researcher's claims back (D47n).
        gap_dismiss (entity, rule, property?, why): a gap does not apply here; it
        comes back when the entity changes (D48c).
        refresh_record (results={researcher, refresh, outcomes:[{entity, property,
        outcome: updated|confirmed|nothing_newer|unreachable, note}], documents}):
        what a refresh researcher returned, staged as one changeset (D49).
        support_record (results={researcher, judgements:[{target, verdict, why}]}):
        a checker's word on whether quotes support their values; merges nothing.
        revert (changeset, why): undo merged work; it waits for a person, then
        rejects everything that changeset merged (D49e).
        query_save (name, text = one SELECT, note? = its description): save a query
        in this graph; query_rm (name) (D50b).
        refresh_claim (scope | type | ids, props?, researcher?, hours?): a refresh
        brief whose tasks are leased to you, leaving out what someone else holds;
        task_claim (results={tasks:[{entity, property}]}, researcher?): claim named
        tasks (D51c). publish (a hosted peer's maintainers): send everyone's new work
        to the dataset, a pull request per person, signed by the peer (D51d).
        On a hosted peer you are whoever signed in: `who` may only name your agent
        ("/scout"), and no argument may name a file on the host (D51b).
        scope_share (scope, dataset?): write the scope into the dataset as
        scopes/<name>.yaml for others to work in; local-only channels stay here
        (D47l).
        changeset_start (intent, scope?): say what your open changeset is for.
        bundle_export (dataset?, changeset?): write what the dataset does not hold
        yet; exporting seals a changeset. rebuild (dataset, into, force?): build a
        NEW graph file from a dataset; it refuses to overwrite one unless force.
        keep_local (ids | id, why): never export these rows or what depends on them.
        pull (dataset?, stage?): bring the dataset's new bundles into this graph,
        keeping local work; a non-maintainer's rows arrive staged for review.
        `who` ("handle" or "handle/agent") stages as that contributor, in a
        changeset of its own; unset, you are the server's identity, agent `mcp`.
        Name the researcher in sweep_record results (`researcher`) and its work
        is staged as that agent (D47b).
        Creating an entity runs the resolver: a match must be
        used, or named in rejected_candidates.

        op="ops" applies a whole batch at once and is the main write path: pass
        `ops` as a list of the same operations, in order. An op names what it
        creates with "as": "$site", and later ops in the batch use "$site" where
        an entity id would go. The batch is all-or-nothing.

        op="import" runs a named importer over a dataset (name, path, limit?,
        published_at?, merge?, accept_new?, refresh?). Read read(op="importers")
        first. An importer that reads the web does not read a page again within
        refresh_hours of reading it; refresh=true reads it anyway (D58).

        `from_event` is the id returned by a previous write(op="event").

        op="event" with fetch=true reads `source` over the network and checks the
        quote against what the page actually said. It is off unless the config
        allows it, and it refuses saying so (D39).
        """
        return _dispatch(
            "write", handle_write, op, db=db, ops=ops, path=path, limit=limit, merge=merge,
            accept_new=accept_new, name=name,
            source=source, type=type, locator=locator, quote=quote,
            text=text, text_file=text_file, fetch=fetch, published_at=published_at,
            publisher=publisher, observed_at=observed_at, entity=entity,
            property=property, value=value, from_event=from_event, kind=kind,
            method=method, inputs=inputs, low=low, high=high, retract=retract, on=on,
            valid_from=valid_from, valid_to=valid_to, period=period,
            ended_on=ended_on, ended_by=ended_by,
            fields=fields or {}, edges=edges or {}, subject=subject, object=object,
            edge=edge, attributes=attributes,
            rejected_candidates=rejected_candidates, reason=reason, into=into,
            why=why, drop=drop, ids=ids, where=where, props=props, id=id,
            a=a, b=b, scope=scope, count=count, qualifier=qualifier, as_of=as_of,
            anchor=anchor, anchor_edges=anchor_edges, criteria=criteria,
            exclusions=exclusions, channel_kind=channel_kind, how=how, role=role,
            cadence_days=cadence_days, local_only=local_only, note=note,
            results=results, disposition=disposition, rule=rule, by=by,
            intent=intent, who=who, dataset=dataset, changeset=changeset,
            force=force, stage=stage, git=git, channel=channel, hours=hours,
            lease=lease, researcher=researcher, brief=brief, refresh=refresh,
            usage=usage, sweep=sweep, label=label)

    @server.tool()
    def review(op: str, ids: list[str] | None = None, changeset: str | None = None,
               all: bool = False, id: str | None = None, why: str | None = None,
               confirm: list[str] | None = None, by: str | None = None,
               staged_by: str | None = None, who: str | None = None,
               set: str | None = None, type: str | None = None,
               props: list[str] | None = None, support: list[str] | None = None,
               source: str | None = None, change: list[str] | None = None,
               group: str | None = None, decisions: list | None = None,
               action: str | None = None, advice: dict | list | None = None,
               db: str | None = None) -> dict:
        """Staged work, grouped by entity.

        ops: list (what waits and why, with a diff against current values),
        diff (changeset: what that changeset already changed), merge (ids |
        changeset | all — naming ids lands them; a bulk merge applies the write
        policy and holds back what needs you; `confirm=["entity"]` accepts every
        row of that op, which is how you say "I have read these"), confirm_match
        (id: confirm one entity merge or revert), reject (id, why).
        queue (changeset? | staged_by?, set? | type?, props?, support?, source?,
        change?, group?: every staged claim as one item — what we hold, what is
        proposed, the quote, the source, and whether the quote supports it) and
        decide (decisions=[{id, action: accept|reject|edit|skip, why?, value?,
        valid_from?}], or action + the same filters) (D49c). A person decides the
        queue: an agent lists it, and decides only on the person's instruction.
        queue takes `advice` ({"decisions": [{id, action, value?, valid_from?, why?,
        confidence?}]}): put on each item, by id, for the person to take or
        overrule; it decides nothing (D49f).

        Every merge and rejection is logged (D44). `by` is who is deciding —
        "agent" unless you say "user" — and `why` is the reason, or the person's
        instruction you are acting on: merge them with why="user: <their words>".

        `staged_by` ("handle", "handle/agent" or "/agent") narrows list, merge and
        reject to one contributor's work: merge(staged_by=...) lands it under the
        policy, reject(staged_by=..., why=...) drops all of it (D47b)."""
        return _dispatch("review", handle_review, op, db=db, ids=ids, changeset=changeset, all=all,
                             id=id, why=why, confirm=confirm, by=by,
                             staged_by=staged_by, who=who, set=set, type=type, props=props,
                             support=support, source=source, change=change, group=group,
                             decisions=decisions, action=action, advice=advice)

    @server.tool()
    def check(op: str = "check", source: str | None = None,
              type: str | None = None, mentions: list | None = None,
              text: str | None = None, text_file: str | None = None,
              fetch: bool = False,
              published_at: str | None = None, publisher: str | None = None,
              report: str | None = None, scope: str | None = None,
              db: str | None = None) -> dict:
        """Triage a document against the graph. Writes nothing.

        op="report" (report = a research run's report as text, scope): reads every
        page the report cites (analects.yaml `fetch: record`), checks each of its quotes
        against the pages cited beside it, lists the scope's members each page
        names, and returns the pages' text and a results skeleton to fill in and
        record with write(op="sweep_record") (D56).

        Pass the document (`text` or `text_file`), where it came from (`source`,
        `type`), and `mentions`: one object per fact you read, each with
        entity_text, type, property (or edge), value, quote and locator.

        Every quote is checked against the document and a quote that is not
        there is refused. What comes back is a verdict per mention — refused,
        unmatchable, new, stale, missing, corroborates, unchanged — and an `ops`
        batch. Read it, drop what you cannot stand behind, then
        write(op="ops", ops=[...]).
        """
        return _dispatch("check", handle_check, op, db=db, source=source, type=type, mentions=mentions,
                            text=text, text_file=text_file, fetch=fetch,
                            published_at=published_at, publisher=publisher,
                            report=report, scope=scope)

    return server


def main() -> None:                                  # pragma: no cover
    build_server().run()
