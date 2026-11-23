"""The `analects` command.

A thin wrapper over analects.core — the MCP server (analects/mcp/server.py) wraps exactly the
same functions, so the two surfaces cannot drift (D17).
"""

from __future__ import annotations

import json as jsonlib
import os
import sys
from pathlib import Path
from typing import Any, Optional

import click
import typer

from ..packs.loader import (PackError, Schema, load_pack_file, load_schema, pack_files,
                            validate_fixtures)
from ..core import config as cfg
from ..core.config import load_config
from ..env import env, env_set
from ..core.read import entity_json, get_entity, history, render_entity, render_history
from ..core.trace import render_trace, trace
from ..core.review import (build_review, flag_duplicates, render_review)
from ..core.sources import (SourceError, add_event, audit_sources,
                            render_audit)
from ..core.fetch import FetchError, fetch
from ..core.store import Store, open_store, read_meta
from ..core.values import as_label
from ..core.brief import (brief_json, build_brief, build_set_brief, query, render_brief,
                          render_set_brief, set_brief_json, watch_add, watch_list,
                          watch_members, watch_rm)
from ..core.identity import merge_entities, not_same, unmerge
from ..core.importers import (ImportFailed, importers, render_import, run_import)
from ..core.notes import ask, close, defer, open_deferred, set_truth
from ..core.check import CheckError, check, load_mentions, render_check
from ..core.ops import OpsError, load_ops, run_ops
from ..core.paths import (DEFAULT_MAX_HOPS, DEFAULT_MAX_VISITS, find_paths,
                          render_paths)
from ..core.policy import unknown_escalations
from ..core.resolve import dupes, find, render_dupes, render_find
from ..core.relations import add_relation
from ..core.who import (WhoError, render_changesets, render_report, report,
                        set_flag, whoami)
from ..core.writes import (WriteError, add_claim, add_entity, declared_actor, merge,
                           reject, reject_from, resolve_ref)

app = typer.Typer(add_completion=False, help="Research knowledge graph with evidence "
                                             "attached to every value.")
schema_app = typer.Typer(help="Inspect and test the packs.")
add_app = typer.Typer(help="Stage events, entities and claims.")
app.add_typer(schema_app, name="schema")
app.add_typer(add_app, name="add")

DB_OPTION = typer.Option(None, "--db", help="Database file (default: ./graph.db)")
FROM_OPTION = typer.Option(
    None, "--from", metavar="HANDLE[/AGENT]",
    help="one contributor's work: ada, ada/tdlr, or /tdlr (D47b)")


@app.callback()
def _root(as_: Optional[str] = typer.Option(
              None, "--as", metavar="HANDLE[/AGENT]",
              help="who is writing: your handle, or handle/agent for an agent acting "
                   "for you (default $ANALECTS_AS, else analects.yaml me:, else $USER)"),
          mode: Optional[str] = typer.Option(
              None, "--mode", metavar="human|assisted|autonomous",
              help="how: default human, or assisted when an agent is named")) -> None:
    """Research knowledge graph with evidence attached to every value."""
    set_flag(as_, mode)            # every invocation, so nothing leaks between runs
    try:
        whoami()
    except WhoError as exc:
        _die(str(exc))
BY_OPTION = typer.Option(
    None, "--by", metavar="user|agent",
    help="who is deciding (declared, not verified; default $ANALECTS_ACTOR, else unknown)")


def _ctx(db: str | None) -> tuple[Store, Schema]:
    try:
        schema = cfg.graph_schema(db)
    except PackError as exc:
        _die(str(exc))
    return open_store(cfg.db_path(db)), schema


def _die(message: str) -> None:
    typer.secho(f"error: {message}", fg=typer.colors.RED, err=True)
    raise typer.Exit(1)


def _warn(warnings: list[str]) -> None:
    for w in warnings:
        typer.secho(f"warning: {w}", fg=typer.colors.YELLOW, err=True)


def _kv(pairs: list[str]) -> dict[str, str]:
    out = {}
    for pair in pairs:
        if "=" not in pair:
            _die(f"{pair!r} should be key=value")
        key, value = pair.split("=", 1)
        out[key.strip()] = value.strip()
    return out


# ------------------------------------------------------------------- init


@app.command()
def init(db: Optional[str] = DB_OPTION,
         me: Optional[str] = typer.Option(
             None, "--me", metavar="HANDLE",
             help="your handle, written to analects.yaml as `me:` (D47b)"),
         pack: list[str] = typer.Option(
             [], "--pack", metavar="PACK@VERSION",
             help="a pack this graph is built on; repeat for more. Recorded in the "
                  "graph, with what each imports; without any, every pack loads (D68)"),
         title: Optional[str] = typer.Option(
             None, "--title", help="what this graph is called, recorded in it (D68)"),
         about: Optional[str] = typer.Option(
             None, "--about", help="one sentence on what it holds, recorded in it (D68)"),
         ) -> None:
    """Create the database and a default analects.yaml, and record what the graph is:
    the packs it is built on, its title and what it is about. Run again to change
    them."""
    if pack:
        try:
            chosen = load_schema(cfg.pack_roots(), only=pack)
        except PackError as exc:
            _die(str(exc))
    if pack:
        # not the packs recorded before: they may clash, or be gone, and the
        # chosen ones must be recordable on their own
        store = open_store(cfg.db_path(db))
        # each entity says which pack wrote it: a chosen pack of the same type
        # name but another pack would read it with the wrong properties
        held = store.db.execute(
            "SELECT type, pack, MAX(pack_version), COUNT(*) FROM entities "
            "GROUP BY type, pack ORDER BY type, pack").fetchall()
        dropped = [(t, pk, v, n) for t, pk, v, n in held
                   if t not in chosen.entities or chosen.entity(t).pack != pk]
        if dropped:
            _die("this graph holds " + ", ".join(
                f"{n} {t} ({pk}@{v})" for t, pk, v, n in dropped)
                + ": keep the packs those come from")
        store.set_meta("packs", jsonlib.dumps(sorted(chosen.packs)))
        schema = chosen
    else:
        store, schema = _ctx(db)
    if title is not None:
        store.set_meta("title", title)
    if about is not None:
        store.set_meta("about", about)
    path = cfg.write_default_config()
    if me:
        import yaml
        from ..core.who import parse
        try:
            handle, agent = parse(me)
        except WhoError as exc:
            _die(str(exc))
        if agent or not handle:
            _die("--me is a handle alone; agents are named per run with --as")
        data = yaml.safe_load(path.read_text()) or {}
        data["me"] = handle
        path.write_text(yaml.safe_dump(data, sort_keys=False))
    typer.echo(f"database: {cfg.db_path(db)}")
    typer.echo(f"config:   {path}")
    typer.echo(f"packs:    {', '.join(str(r) for r in cfg.pack_roots())} "
               f"({len(schema.packs)} packs, {len(schema.concrete_types())} types)")
    recorded = cfg.recorded_packs(store.path)
    typer.echo("uses:     " + (", ".join(recorded) if recorded
                               else "every pack there (record some with --pack)"))
    for key in ("title", "about"):
        if store.meta(key):
            typer.echo(f"{key + ':':<10}{store.meta(key)}")
    typer.echo(f"you:      {whoami()}   (instance {store.instance_id()})")
    store.close()


# ------------------------------------------------------------------- who


@app.command("whoami")
def whoami_cmd(json_out: bool = typer.Option(False, "--json"),
               db: Optional[str] = DB_OPTION) -> None:
    """Who you are writing as, this database's instance id, and your open changeset."""
    store, _ = _ctx(db)
    r = report(store)
    typer.echo(jsonlib.dumps(r, indent=2) if json_out else render_report(r))


changeset_app = typer.Typer(help="A changeset is one contributor's session of work (D47b).")
app.add_typer(changeset_app, name="changeset")


@changeset_app.command("start")
def changeset_start(intent: str = typer.Option(..., "--intent",
                                               help="what this piece of work is for"),
                    scope: Optional[str] = typer.Option(None, "--scope"),
                    db: Optional[str] = DB_OPTION) -> None:
    """Say what your open changeset is for, opening one if you have none."""
    store, _ = _ctx(db)
    cs = store.start_changeset(intent, scope)
    typer.echo(f"{cs['id']}  {cs['by']} ({cs['mode']})  “{cs['intent']}”"
               + (f"  [scope {cs['scope']}]" if cs.get("scope") else ""))


@changeset_app.command("list")
def changeset_list(open_only: bool = typer.Option(False, "--open"),
                   from_: Optional[str] = FROM_OPTION,
                   json_out: bool = typer.Option(False, "--json"),
                   db: Optional[str] = DB_OPTION) -> None:
    """Every changeset: who owns it, what it is for, and what became of its rows."""
    store, _ = _ctx(db)
    try:
        rows = store.changeset_list(open_only=open_only, spec=from_)
    except WhoError as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(rows, indent=2) if json_out else render_changesets(rows))


# ----------------------------------------------------------------- schema


@schema_app.command("show")
def schema_show(type_name: Optional[str] = typer.Argument(None),
                json_out: bool = typer.Option(False, "--json"),
                db: Optional[str] = DB_OPTION) -> None:
    """Show a type's properties, edges, identity rules and resolution notes."""
    store, schema = _ctx(db)
    if type_name is None:
        for pack in schema.packs.values():
            types = ", ".join(sorted(pack.entities))
            typer.echo(f"{pack.ref}: {types}")
        typer.echo("(the packs this graph recorded, with what they import)"
                   if cfg.recorded_packs(store.path) else
                   "(this graph records no packs, so every pack loads: analects init --pack)")
        return

    spec = schema.entity(type_name)
    if json_out:
        typer.echo(jsonlib.dumps(spec.model_dump(exclude_none=True), indent=2))
        return

    typer.echo(f"{type_name}  [{spec.pack}@{spec.pack_version}]")
    if spec.description:
        typer.echo(f"  {spec.description}")
    typer.echo("\nproperties:")
    for name, prop in spec.properties.items():
        bits = [prop.type]
        if prop.values:
            bits.append("(" + "|".join(prop.values) + ")")
        if prop.unit:
            bits.append(prop.unit)
        if prop.required:
            bits.append("required")
        if prop.multi:
            bits.append("multi")
        if prop.max_age:
            bits.append(f"stale after {prop.max_age}d")
        typer.echo(f"  {name:<24} {' '.join(bits)}")
    if spec.edges:
        typer.echo("\nedges:")
        for name, edge in spec.edges.items():
            if edge.is_alias:
                typer.echo(f"  {name:<24} alias of {edge.inverse_of}")
            else:
                typer.echo(f"  {name:<24} -> {edge.to} ({edge.evidence_policy})")
    ident = spec.identity
    if ident.external_ids:
        typer.echo(f"\nexternal ids: {', '.join(ident.external_ids)}")
    if ident.create_requires:
        typer.echo(f"create requires: {ident.create_requires}")
    if ident.discriminators:
        typer.echo(f"discriminators: {', '.join(ident.discriminators)}")
    pack = next(p for p in schema.packs.values() if p.pack == spec.pack)
    if pack.resolution_notes:
        typer.echo(f"\nresolution notes:\n{pack.resolution_notes.rstrip()}")


@schema_app.command("new")
def schema_new(pack: str = typer.Argument(..., help="the new pack's name, e.g. birds"),
               type_name: str = typer.Option(..., "--type",
                                             help="its first entity type, e.g. colony"),
               about: Optional[str] = typer.Option(
                   None, "--about", help="one sentence on what the pack tracks"),
               into: Optional[str] = typer.Option(
                   None, "--into", help="the packs folder (default: $ANALECTS_PACKS, else "
                                        "this project's packs/)")) -> None:
    """Start a pack for a domain analects does not ship: a working pack.yaml whose every
    block says what to change, in this project's packs/ (D68b). Fill it in, then
    `analects schema test`, then `analects init --pack <name>@0.1`."""
    from ..packs.scaffold import ScaffoldError, new_pack
    root = Path(into) if into else (Path(env("PACKS")) if env_set("PACKS")
                                    else cfg.repo_root() / "packs")
    if root.resolve() == cfg.builtin_packs().resolve():
        _die(f"{root} holds the packs analects ships: give --into a project's packs/ folder")
    if [root.resolve()] == [r.resolve() for r in cfg.pack_roots()] \
            and not any(root.glob("_shared@0.1/pack.yaml")):
        _die(f"{root} is the only packs folder analects reads ($ANALECTS_PACKS), and it has no "
             f"_shared@0.1, which every new pack imports: copy "
             f"{cfg.builtin_packs() / '_shared@0.1'} into it, or unset ANALECTS_PACKS")
    try:
        path = new_pack(root, pack, type_name, about)
    except ScaffoldError as exc:
        _die(str(exc))
    typer.echo(f"wrote {path}")
    typer.echo(f"next:  fill it in, then `analects schema test` and `analects init --pack {pack}@0.1`")


@schema_app.command("test")
def schema_test(db: Optional[str] = DB_OPTION) -> None:
    """Validate the packs, and every fixture's fields: a project's own packs with
    what they import, else every pack (D68b).

    A fixture's fields are checked here, not its verdict: whether it resolves as it
    says is run by the test suite, for the packs Analects ships (D12).
    """
    roots = cfg.pack_roots()
    # the project's folder comes first; the shipped packs are always last
    mine = [p.parent.name for p in pack_files(roots[:-1])]
    try:
        schema = load_schema(roots, only=mine or None)
    except PackError as exc:
        _die(str(exc))

    problems = validate_fixtures(schema, roots, only=set(schema.packs))
    from ..core.views import validate_queries
    problems += validate_queries(schema)
    total = 0
    for path in pack_files(roots):
        if path.parent.name in schema.packs:
            total += len(load_pack_file(path).fixtures)
    for problem in problems:
        typer.secho(problem, fg=typer.colors.RED)
    if problems:
        raise typer.Exit(1)
    if mine:
        typer.echo(f"checked: {', '.join(sorted(schema.packs))} "
                   "(this project's packs, with what they import)")
    typer.echo(f"{len(schema.packs)} packs load; "
               f"{len(schema.concrete_types())} entity types; "
               f"{total} fixtures well-formed")
    typer.echo(f"{len(schema.queries())} pack queries compile")


# -------------------------------------------------------------------- add


@add_app.command("event")
def add_event_cmd(
    source: str = typer.Option(..., "--source", help="URL of the document"),
    type_: str = typer.Option(..., "--type", help="source type"),
    locator: str = typer.Option(..., "--locator", help="p.76, ¶3, t=12:34, row 12"),
    quote: str = typer.Option(..., "--quote", help="the exact words"),
    text_file: Optional[Path] = typer.Option(None, "--text-file",
                                             help="the page text you read; the quote "
                                                  "is checked against it"),
    text: Optional[str] = typer.Option(None, "--text"),
    fetch_page: bool = typer.Option(False, "--fetch",
                                    help="read --source over the network and check "
                                         "the quote against it (needs fetch: on)"),
    published_at: Optional[str] = typer.Option(None, "--published-at"),
    publisher: Optional[str] = typer.Option(None, "--publisher"),
    observed_at: Optional[str] = typer.Option(None, "--observed-at"),
    db: Optional[str] = DB_OPTION,
) -> None:
    """Stage an event: one observation inside one document."""
    store, schema = _ctx(db)
    body = text_file.read_text() if text_file else text
    if body is None and fetch_page:
        try:
            body = fetch(source, load_config())
        except FetchError as exc:
            _die(str(exc))
    try:
        event, reused, warnings = add_event(
            store, schema.source_types, url=source, source_type=type_, locator=locator,
            quote=quote, text=body, published_at=published_at, publisher=publisher,
            observed_at=observed_at)
    except SourceError as exc:
        _die(str(exc))
    _warn(warnings)
    typer.echo(f"{event.id}{'  (reused)' if reused else ''}")


@add_app.command("entity")
def add_entity_cmd(
    type_name: str = typer.Argument(...),
    fields: list[str] = typer.Option([], "--fields", "-f", help="key=value"),
    edges: list[str] = typer.Option([], "--edge", "-e",
                                    help="edge=<entity id or name>"),
    from_event: str = typer.Option(..., "--from", help="event id"),
    rejected_candidates: Optional[str] = typer.Option(None, "--rejected-candidates"),
    db: Optional[str] = DB_OPTION,
) -> None:
    """Stage a new entity, plus a claim per field and a relation per edge."""
    store, schema = _ctx(db)
    try:
        result = add_entity(store, schema, type_name=type_name, fields=_kv(fields),
                            edges=_kv(edges), from_event=from_event,
                            rejected_candidates=rejected_candidates)
    except (WriteError, PackError) as exc:
        _die(str(exc))
    _warn(result.warnings)
    typer.echo(result.id)


@add_app.command("claim")
def add_claim_cmd(
    entity: str = typer.Argument(..., help="entity id or exact name"),
    assignment: str = typer.Argument(..., help="property=value"),
    from_event: str = typer.Option(..., "--from", help="event id"),
    kind: str = typer.Option("stated", "--kind",
                             help="stated | projection | derived | rumoured"),
    method: Optional[str] = typer.Option(None, "--method", help="derived claims"),
    inputs: Optional[str] = typer.Option(None, "--inputs",
                                         help="derived claims: input claim ids"),
    low: Optional[str] = typer.Option(None, "--low"),
    high: Optional[str] = typer.Option(None, "--high"),
    retract: bool = typer.Option(False, "--retract",
                                 help="the source withdrew this value"),
    valid_from: Optional[str] = typer.Option(None, "--valid-from"),
    valid_to: Optional[str] = typer.Option(None, "--valid-to"),
    period: Optional[str] = typer.Option(None, "--period"),
    on: Optional[str] = typer.Option(None, "--on", help="date an EVENT happened"),
    ended_on: Optional[str] = typer.Option(None, "--ended-on",
                                           help="the value stopped being true on this date"),
    ended_by: Optional[str] = typer.Option(None, "--ended-by",
                                           help="the value had stopped by this date"),
    db: Optional[str] = DB_OPTION,
) -> None:
    """Stage a claim: one property value, citing one event."""
    store, schema = _ctx(db)
    if "=" not in assignment:
        _die("write the value as property=value")
    prop, raw = assignment.split("=", 1)
    try:
        entity_id = resolve_ref(store, schema, entity)
        result = add_claim(store, schema, entity_id=entity_id, prop=prop, raw=raw,
                           from_event=from_event, kind=kind, method=method,
                           inputs=[i.strip() for i in inputs.split(",")] if inputs else None,
                           low=low, high=high, retract=retract,
                           valid_from=valid_from, valid_to=valid_to, period=period,
                           on=on, ended_on=ended_on, ended_by=ended_by)
    except (WriteError, PackError, ValueError) as exc:
        _die(str(exc))
    _warn(result.warnings)
    typer.echo(result.id)


@add_app.command("relation")
def add_relation_cmd(
    subject: str = typer.Argument(..., help="entity id or exact name"),
    object_: str = typer.Argument(..., metavar="OBJECT",
                                  help="entity id or exact name"),
    edge: str = typer.Option(..., "--edge", help="edge name, or an inverse alias"),
    from_event: str = typer.Option(..., "--from", help="event id"),
    kind: str = typer.Option("stated", "--kind"),
    attrs: list[str] = typer.Option([], "--attr", help="key=value on the relation"),
    method: Optional[str] = typer.Option(None, "--method"),
    retract: bool = typer.Option(False, "--retract"),
    valid_from: Optional[str] = typer.Option(None, "--valid-from"),
    valid_to: Optional[str] = typer.Option(None, "--valid-to"),
    on: Optional[str] = typer.Option(None, "--on", help="date an EVENT happened"),
    ended_on: Optional[str] = typer.Option(None, "--ended-on",
                                           help="the relation stopped on this date"),
    ended_by: Optional[str] = typer.Option(None, "--ended-by",
                                           help="the relation had stopped by this date"),
    db: Optional[str] = DB_OPTION,
) -> None:
    """Stage a relation: `<subject> --edge--> <object>`, citing one event."""
    store, schema = _ctx(db)
    try:
        subject_id = resolve_ref(store, schema, subject)
        object_id = resolve_ref(store, schema, object_)
        result = add_relation(store, schema, subject=subject_id, edge=edge,
                              object_=object_id, from_event=from_event, kind=kind,
                              attributes=_kv(attrs), method=method, retract=retract,
                              valid_from=valid_from, valid_to=valid_to, on=on,
                              ended_on=ended_on, ended_by=ended_by)
    except (WriteError, PackError) as exc:
        _die(str(exc))
    _warn(result.warnings)
    typer.echo(result.id)


# ------------------------------------------------------------------- read


@app.command()
def get(entity: str = typer.Argument(...),
        include_staged: bool = typer.Option(False, "--include-staged"),
        as_of: Optional[str] = typer.Option(None, "--as-of",
                                            help="what was true on this date"),
        known_at: Optional[str] = typer.Option(None, "--known-at",
                                               help="what we believed on this date"),
        json_out: bool = typer.Option(False, "--json"),
        db: Optional[str] = DB_OPTION) -> None:
    """Show an entity's current template, with confidence."""
    store, schema = _ctx(db)
    try:
        entity_id = resolve_ref(store, schema, entity)
    except WriteError as exc:
        _die(str(exc))
    view = get_entity(store, schema, entity_id, include_staged=include_staged,
                      as_of=as_of, known_at=known_at)
    if json_out:
        typer.echo(jsonlib.dumps(entity_json(store, view), indent=2))
    else:
        typer.echo(render_entity(view, schema))


@app.command("history")
def history_cmd(entity: str = typer.Argument(...),
                prop: str = typer.Argument(..., metavar="PROPERTY"),
                json_out: bool = typer.Option(False, "--json"),
                db: Optional[str] = DB_OPTION) -> None:
    """Every claim ever made for one property, newest first."""
    store, schema = _ctx(db)
    try:
        entity_id = resolve_ref(store, schema, entity)
    except WriteError as exc:
        _die(str(exc))
    rows = history(store, entity_id, prop, load_config(), schema=schema)
    if json_out:
        typer.echo(jsonlib.dumps(rows, indent=2))
    else:
        typer.echo(render_history(rows))


@app.command("trace")
def trace_cmd(entity: str = typer.Argument(...),
              prop: Optional[str] = typer.Option(None, "--property", metavar="PROPERTY",
                                                 help="trace one property only"),
              json_out: bool = typer.Option(False, "--json"),
              db: Optional[str] = DB_OPTION) -> None:
    """Where every value came from, and who let it in (D44b).

    Every claim about the entity, rejected ones included: the source, the exact
    words, the saved capture they were checked against, and each decision that
    merged or rejected it — who (declared), through what, how, and why."""
    store, schema = _ctx(db)
    try:
        entity_id = resolve_ref(store, schema, entity)
    except WriteError as exc:
        _die(str(exc))
    result = trace(store, schema, entity_id, prop)
    if json_out:
        typer.echo(jsonlib.dumps(result, indent=2))
    else:
        typer.echo(render_trace(result))


@app.command("audit")
def audit_cmd(source: Optional[str] = typer.Option(None, "--source",
                                                   help="audit one source URL"),
              json_out: bool = typer.Option(False, "--json"),
              db: Optional[str] = DB_OPTION) -> None:
    """Re-check every stored quote against the archive it cites."""
    store, _schema = _ctx(db)
    try:
        audits = audit_sources(store, source)
    except SourceError as exc:
        _die(str(exc))
    if json_out:
        typer.echo(jsonlib.dumps([a.json() for a in audits], indent=2))
        return
    typer.echo(render_audit(audits))
    if any(a.unsupported for a in audits):
        raise typer.Exit(1)


@app.command("path")
def path_cmd(
    start: str = typer.Argument(..., metavar="FROM"),
    end: str = typer.Argument(..., metavar="TO"),
    max_hops: int = typer.Option(DEFAULT_MAX_HOPS, "--max-hops",
                                 help="how far to look"),
    limit: int = typer.Option(3, "--limit", help="routes to show, when several tie"),
    as_of: Optional[str] = typer.Option(None, "--as-of",
                                        help="how they were connected on this date"),
    known_at: Optional[str] = typer.Option(None, "--known-at",
                                           help="what we believed on this date"),
    include_rumoured: bool = typer.Option(False, "--include-rumoured",
                                          help="walk rumoured edges too, and mark them"),
    max_visits: int = typer.Option(DEFAULT_MAX_VISITS, "--max-visits",
                                   help="give up after this many entities"),
    max_degree: Optional[int] = typer.Option(
        None, "--max-degree",
        help="refuse to route through a node reaching more than this many entities"),
    json_out: bool = typer.Option(False, "--json"),
    db: Optional[str] = DB_OPTION,
) -> None:
    """How two entities are connected — every hop, with the weakest one named."""
    store, schema = _ctx(db)
    try:
        a = resolve_ref(store, schema, start)
        b = resolve_ref(store, schema, end)
    except WriteError as exc:
        _die(str(exc))
    result = find_paths(store, schema, a, b, max_hops=max_hops, limit=limit,
                        cfg=load_config(), as_of=as_of, known_at=known_at,
                        include_rumoured=include_rumoured, max_visits=max_visits,
                        max_degree=max_degree)
    typer.echo(jsonlib.dumps(result.json(), indent=2) if json_out
               else render_paths(result, schema))


# ------------------------------------------------------------------ brief


def _props(props: Optional[str]) -> list[str]:
    return [p.strip() for p in props.split(",") if p.strip()] if props else []


@app.command("brief")
def brief_cmd(
    entity: Optional[str] = typer.Argument(None, help="entity id or name"),
    full: bool = typer.Option(False, "--full", help="every value, both timelines"),
    set_: Optional[str] = typer.Option(None, "--set", help="brief a watchlist"),
    deferred: bool = typer.Option(False, "--deferred",
                                  help="deferred items attached to no entity"),
    props: Optional[str] = typer.Option(None, "--props",
                                        help="narrow to these properties (a sweep)"),
    since: Optional[str] = typer.Option(None, "--since",
                                        help="--full: only timeline entries from this date"),
    json_out: bool = typer.Option(False, "--json"),
    db: Optional[str] = DB_OPTION,
) -> None:
    """Read before researching: what needs attention on an entity, or a set."""
    store, schema = _ctx(db)
    if deferred:
        rows = open_deferred(store, unattached=True)
        if json_out:
            typer.echo(jsonlib.dumps([{"id": r.id, "text": r.text, "reason": r.reason,
                                       "source": r.source_url} for r in rows], indent=2))
        elif not rows:
            typer.echo("no open deferred items without an entity.")
        else:
            for r in rows:
                typer.echo(f"{r.id}  ({r.reason})  {r.text}"
                           + (f"  \u2014 {r.source_url}" if r.source_url else ""))
        return
    if set_:
        try:
            ids, saved_props = watch_members(store, schema, set_)
        except ValueError as exc:
            _die(str(exc))
        sb = build_set_brief(store, schema, set_, ids, _props(props) or saved_props)
        typer.echo(jsonlib.dumps(set_brief_json(sb), indent=2) if json_out
                   else render_set_brief(sb))
        return
    if not entity:
        _die("name an entity, or pass --set <watchlist> or --deferred")
    try:
        entity_id = resolve_ref(store, schema, entity)
    except WriteError as exc:
        _die(str(exc))
    wanted = set(_props(props)) or None
    b = build_brief(store, schema, entity_id, props=wanted, since=since)
    typer.echo(jsonlib.dumps(brief_json(b), indent=2) if json_out
               else render_brief(b, schema, full=full or bool(since)))


query_app = typer.Typer(help="Filter a type on current values, or run a saved query (D50b).")
app.add_typer(query_app, name="query")


def _params(pairs: list[str]) -> dict:
    out = {}
    for p in pairs:
        if "=" not in p:
            _die(f"--param takes name=value, not {p!r}")
        k, v = p.split("=", 1)
        # a command line has only text; a number compares as a number in SQL
        try:
            out[k.strip()] = int(v)
        except ValueError:
            try:
                out[k.strip()] = float(v)
            except ValueError:
                out[k.strip()] = v
    return out


@query_app.callback(invoke_without_command=True)
def query_cmd(
    ctx: typer.Context,
    type_name: Optional[str] = typer.Option(None, "--type"),
    where: list[str] = typer.Option([], "--where",
                                    help="field=value, field>=n, field~text, "
                                         "\"field in [a, b]\""),
    columns: Optional[str] = typer.Option(None, "--columns",
                                          help="properties or edges to show, with the "
                                               "claims behind them"),
    sort: Optional[str] = typer.Option(None, "--sort"),
    desc: bool = typer.Option(False, "--desc"),
    limit: Optional[int] = typer.Option(None, "--limit"),
    as_of: Optional[str] = typer.Option(None, "--as-of", help="what was true on that date"),
    known_at: Optional[str] = typer.Option(None, "--known-at",
                                           help="what we believed on that date"),
    json_out: bool = typer.Option(False, "--json"),
    csv_out: bool = typer.Option(False, "--csv"),
    db: Optional[str] = DB_OPTION,
) -> None:
    """Entities of a type whose CURRENT values match every --where."""
    if ctx.invoked_subcommand:
        return
    if not type_name:
        _die("say which type: --type T (or `analects query run <name>`, `analects sql`)")
    from ..core.brief import query_rows
    store, schema = _ctx(db)
    cols = _props(columns)
    try:
        views = query(store, schema, type_name, list(where), as_of=as_of, known_at=known_at)
        if sort and sort not in cols:
            cols.append(sort)
        rows = query_rows(views, cols, sort=sort, desc=desc, limit=limit)
    except (ValueError, PackError) as exc:
        _die(str(exc))
    if json_out:
        typer.echo(jsonlib.dumps(rows if cols else
                                 [{"id": r["id"], "name": r["name"]} for r in rows], indent=2))
        return
    if csv_out or cols:
        from ..core.views import render_csv, render_rows
        head = ["id", "name", *cols, "claim_ids" if csv_out else "claims"]
        table = {"columns": head, "truncated": False, "limit": None,
                 "rows": [[r.get(c) if c not in ("claim_ids", "claims") else
                           " ".join(r["claim_ids"]) if csv_out else len(r["claim_ids"])
                           for c in head] for r in rows]}
        typer.echo(render_csv(table) if csv_out else render_rows(table))
        return
    for r in rows:
        typer.echo(f"{r['id']}  {as_label(r['name'])}")
    typer.echo(f"({len(rows)} match{'es' if len(rows) != 1 else ''})")


@query_app.command("list")
def query_list_cmd(json_out: bool = typer.Option(False, "--json"),
                   db: Optional[str] = DB_OPTION) -> None:
    """Every saved query: the packs' diagnostics, and this graph's own (D50b)."""
    from ..core.views import queries, render_queries
    store, schema = _ctx(db)
    rows = queries(store, schema)
    typer.echo(jsonlib.dumps(rows, indent=2) if json_out else render_queries(rows))


@query_app.command("run")
def query_run_cmd(name: str = typer.Argument(...),
                  param: list[str] = typer.Option([], "--param", help="name=value"),
                  limit: int = typer.Option(200, "--limit"),
                  json_out: bool = typer.Option(False, "--json"),
                  csv_out: bool = typer.Option(False, "--csv"),
                  db: Optional[str] = DB_OPTION) -> None:
    """Run a saved query by name."""
    from ..core.views import SqlError, query_run, render_csv, render_rows
    store, schema = _ctx(db)
    try:
        r = query_run(store, schema, name, params=_params(param), limit=limit)
    except SqlError as exc:
        _die(str(exc))
    if r.get("shadows_pack"):
        _warn([f"{name} is saved in this graph and hides the pack's query of that name"])
    if json_out:
        typer.echo(jsonlib.dumps(r, indent=2))
    elif csv_out:
        typer.echo(render_csv(r), nl=False)
    else:
        typer.echo(f"{name}: {r['description'] or ''}\n" + render_rows(r))


@query_app.command("save")
def query_save_cmd(name: str = typer.Argument(...),
                   sql: str = typer.Option(..., "--sql"),
                   description: Optional[str] = typer.Option(None, "--description"),
                   db: Optional[str] = DB_OPTION) -> None:
    """Save a SELECT in this graph under a name. Never exported."""
    from ..core.views import SqlError, query_save
    store, schema = _ctx(db)
    try:
        r = query_save(store, schema, name, sql, description)
    except SqlError as exc:
        _die(str(exc))
    typer.echo(f"saved {name}" + (" (it hides the pack's query of that name)"
                                  if r["shadows_pack"] else "") + f" — `analects query run {name}`")


@query_app.command("rm")
def query_rm_cmd(name: str = typer.Argument(...), db: Optional[str] = DB_OPTION) -> None:
    """Forget a query saved in this graph."""
    from ..core.views import query_rm
    store, _ = _ctx(db)
    if not query_rm(store, name):
        _die(f"no query {name!r} saved in this graph (a pack's query is changed in its pack)")
    typer.echo(f"removed {name}")


@app.command("sql")
def sql_cmd(sql: Optional[str] = typer.Argument(None, help="one SELECT"),
            schema_out: bool = typer.Option(False, "--schema",
                                            help="the tables and views you can read"),
            param: list[str] = typer.Option([], "--param", help="name=value for :name"),
            limit: int = typer.Option(200, "--limit"),
            json_out: bool = typer.Option(False, "--json"),
            csv_out: bool = typer.Option(False, "--csv"),
            db: Optional[str] = DB_OPTION) -> None:
    """Read-only SQL over what we believe: `current_values`, one `v_<type>` view per
    type, and every table. A row cites claims; an answer is a pointer, not
    evidence (D50)."""
    from ..core.views import SqlError, render_csv, render_rows, render_schema, run_sql, sql_schema
    store, schema = _ctx(db)
    try:
        if schema_out:
            rows = sql_schema(store, schema)
            typer.echo(jsonlib.dumps(rows, indent=2) if json_out else render_schema(rows))
            return
        if not sql:
            _die('give one SELECT, e.g. analects sql "SELECT name, status FROM v_data_center"')
        r = run_sql(store, schema, sql, params=_params(param), limit=limit)
    except SqlError as exc:
        _die(str(exc))
    if json_out:
        typer.echo(jsonlib.dumps(r, indent=2))
    elif csv_out:
        typer.echo(render_csv(r), nl=False)
    else:
        typer.echo(render_rows(r))


@app.command("related")
def related_cmd(entity: str = typer.Argument(...),
                limit: int = typer.Option(10, "--limit"),
                edges: Optional[str] = typer.Option(None, "--edges",
                                                    help="walk only these edges"),
                type_name: Optional[str] = typer.Option(None, "--type",
                                                        help="rank only this type"),
                json_out: bool = typer.Option(False, "--json"),
                db: Optional[str] = DB_OPTION) -> None:
    """What sits closest to an entity over the relations we believe, ranked, each
    with the route that makes it related. Computed, never evidence (D50c)."""
    from ..core.related import related, render_related
    store, schema = _ctx(db)
    try:
        r = related(store, schema, resolve_ref(store, schema, entity), limit=limit,
                    edges=_props(edges) or None, type_name=type_name)
    except (ValueError, PackError, WriteError) as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(r, indent=2) if json_out else render_related(r))


views_app = typer.Typer(help="What we believe, as a file other tools can read (D50).",
                        no_args_is_help=True)
app.add_typer(views_app, name="views")


@views_app.command("export")
def views_export_cmd(dest: Path = typer.Argument(..., help="a new .db file, or with "
                                                 "--site a folder for the pages"),
                     force: bool = typer.Option(False, "--force",
                                                help="replace an earlier export"),
                     site: bool = typer.Option(
                         False, "--site", help="a public read-only site for one scope: "
                         "static pages, nothing kept local, no one who wrote in named (D57)"),
                     scope: Optional[str] = typer.Option(None, "--scope",
                                                         help="with --site: what it publishes"),
                     contact: Optional[str] = typer.Option(
                         None, "--contact", help="with --site: where a reader sends a "
                         "correction, an email address or a web page (D66g)"),
                     db: Optional[str] = DB_OPTION) -> None:
    """Write current values, a table per type and the saved queries to a standalone
    SQLite file, with metadata.json for Datasette. It may hold local-only rows:
    keep it on this machine. With --site, write a public read-only site for one
    scope instead, built only from what a dataset may carry."""
    if site:
        from ..core.privacy import PrivateError
        from ..core.site import SiteError, build_site
        if not scope:
            _die("--site publishes one scope: add --scope <name>")
        store, schema = _ctx(db)
        try:
            r = build_site(store, schema, dest, scope=scope, force=force, contact=contact)
        except (SiteError, PrivateError, ValueError) as exc:
            _die(str(exc))
        typer.echo(f"{r['dir']}: {r['pages']} pages — {r['sites']} site(s), "
                   f"{r['applications']} application(s), {r['open_for_comment']} open for "
                   "comment. Read it before you publish it.")
        if not r.get("contact"):
            _warn(["no --contact: a reader who finds a value wrong has nowhere to say so"])
        return
    from ..core.views import SqlError, export
    store, schema = _ctx(db)
    try:
        r = export(store, schema, dest, force=force)
    except SqlError as exc:
        _die(str(exc))
    typer.echo(f"{r['file']}: " + ", ".join(f"{t} {n}" for t, n in r["tables"].items()))
    typer.echo(f"{r['metadata']}: the saved queries, for `datasette {dest.name} -m "
               f"metadata.json`")
    _warn(["this file holds everything this graph believes, local-only rows included: "
           "do not publish it"])


@views_app.command("browse")
def views_browse_cmd(port: int = typer.Option(8001, "--port"),
                     db: Optional[str] = DB_OPTION) -> None:
    """Browse what the graph believes in Datasette, on this machine only
    (127.0.0.1): a page per type, every value with its standing, and each entity's
    values with the quotes behind them (D54). Needs the `serve` extra."""
    from ..serve import data
    if not data.available():
        _die("Datasette is not installed: `uv sync --extra serve`, or install "
             "analects[serve]")
    import uvicorn

    from ..core.store import open_store
    store, schema = _ctx(db)
    graph = Path(store.path)
    store.close()
    browse = data.browse(graph, schema, lambda: open_store(graph))
    typer.echo(f"http://127.0.0.1:{port}/  — Ctrl-C to stop")
    uvicorn.run(browse, host="127.0.0.1", port=port, log_level="warning")


watch_app = typer.Typer(help="Saved sets of entities for wide sweeps.")
app.add_typer(watch_app, name="watch")


@watch_app.command("add")
def watch_add_cmd(name: str = typer.Argument(...),
                  type_name: Optional[str] = typer.Option(None, "--type"),
                  where: list[str] = typer.Option([], "--where"),
                  ids: Optional[str] = typer.Option(None, "--ids",
                                                    help="comma-separated entity ids or names"),
                  props: Optional[str] = typer.Option(None, "--props"),
                  db: Optional[str] = DB_OPTION) -> None:
    """Save a watchlist: a query (re-run each time) and/or fixed entities."""
    store, schema = _ctx(db)
    try:
        resolved = [resolve_ref(store, schema, i.strip()) for i in ids.split(",")] if ids else []
        watch_add(store, name, type_name=type_name, where=list(where), ids=resolved,
                  props=_props(props))
    except (ValueError, WriteError) as exc:
        _die(str(exc))
    typer.echo(f"watchlist {name!r} saved")


@watch_app.command("list")
def watch_list_cmd(json_out: bool = typer.Option(False, "--json"),
                   db: Optional[str] = DB_OPTION) -> None:
    """List watchlists."""
    store, _ = _ctx(db)
    rows = watch_list(store)
    if json_out:
        typer.echo(jsonlib.dumps(rows, indent=2))
        return
    for w in rows:
        what = f"{w['type']} where {' and '.join(w['where'])}" if w["where"] else ""
        fixed = f"{len(w['ids'])} fixed" if w["ids"] else ""
        typer.echo(f"{w['name']}: {'; '.join(x for x in (what, fixed) if x)}"
                   + (f"  [props: {', '.join(w['props'])}]" if w["props"] else ""))
    if not rows:
        typer.echo("no watchlists.")


@watch_app.command("rm")
def watch_rm_cmd(name: str = typer.Argument(...), db: Optional[str] = DB_OPTION) -> None:
    """Remove a watchlist."""
    store, _ = _ctx(db)
    if not watch_rm(store, name):
        _die(f"no watchlist {name!r}")
    typer.echo(f"watchlist {name!r} removed")


# ---------------------------------------------------------- scopes and sweeps

scope_app = typer.Typer(help="Populations to keep complete: who belongs, where to look (D45).")
app.add_typer(scope_app, name="scope")
channel_app = typer.Typer(help="Where a scope's members and updates show up.")
scope_app.add_typer(channel_app, name="channel")
sweep_app = typer.Typer(help="Plan a sweep for a researcher, and record what came back.")
app.add_typer(sweep_app, name="sweep")
candidate_app = typer.Typer(help="What a channel pointed at, and what became of it.")
app.add_typer(candidate_app, name="candidate")
coverage_app = typer.Typer(help="\"The set is N, according to S\" — cited and staged.")
app.add_typer(coverage_app, name="coverage")


@scope_app.command("add")
def scope_add_cmd(name: str = typer.Argument(...),
                  type_name: str = typer.Option(..., "--type"),
                  where: list[str] = typer.Option([], "--where"),
                  ids: Optional[str] = typer.Option(None, "--ids",
                                                    help="comma-separated entity ids or names"),
                  anchor: Optional[str] = typer.Option(
                      None, "--anchor", help="members hold a current edge to this entity"),
                  anchor_edges: Optional[str] = typer.Option(
                      None, "--anchor-edges", help="which edges, e.g. developer,operator"),
                  criteria: Optional[str] = typer.Option(
                      None, "--criteria", help="who belongs, in words, for new candidates"),
                  exclude: list[str] = typer.Option(
                      [], "--exclude", help="a named exclusion: `country!=US` is checked "
                      "by machine; any other text is a judgement rule"),
                  props: Optional[str] = typer.Option(None, "--props"),
                  db: Optional[str] = DB_OPTION) -> None:
    """Define a population: its membership rule, criteria and exclusions."""
    store, schema = _ctx(db)
    from ..core.scopes import scope_add, scope_members
    try:
        resolved = [resolve_ref(store, schema, i.strip()) for i in ids.split(",")] if ids else []
        scope_add(store, schema, name, type_name=type_name, where=list(where), ids=resolved,
                  props=_props(props), anchor=anchor, anchor_edges=_props(anchor_edges),
                  criteria=criteria, exclusions=list(exclude))
        members, excluded = scope_members(store, schema, name)
    except (ValueError, WriteError) as exc:
        _die(str(exc))
    typer.echo(f"scope {name!r} saved: {len(members)} member(s)"
               + (f", {len(excluded)} held out by an exclusion" if excluded else ""))


@scope_app.command("show")
def scope_show_cmd(name: str = typer.Argument(...),
                   json_out: bool = typer.Option(False, "--json"),
                   db: Optional[str] = DB_OPTION) -> None:
    """The scope and where its sweep stands (the same as `analects sweep plan`)."""
    sweep_plan_cmd(name, json_out, db)


@scope_app.command("list")
def scope_list_cmd(db: Optional[str] = DB_OPTION) -> None:
    """List scopes and watchlists."""
    watch_list_cmd(False, db)


@scope_app.command("rm")
def scope_rm_cmd(name: str = typer.Argument(...), db: Optional[str] = DB_OPTION) -> None:
    """Remove a scope. Its sweeps and candidates are kept."""
    watch_rm_cmd(name, db)


@channel_app.command("add")
def channel_add_cmd(scope: str = typer.Argument(...), name: str = typer.Argument(...),
                    kind: str = typer.Option(..., "--kind",
                                             help="newsroom|tracker|register|press|importer|query|list"),
                    how: Optional[str] = typer.Option(None, "--how",
                                                      help="a URL, a query, an importer name"),
                    role: str = typer.Option("discovery", "--role",
                                             help="discovery (points at things) | evidence"),
                    cadence: Optional[int] = typer.Option(None, "--cadence",
                                                          help="days between checks"),
                    local_only: bool = typer.Option(
                        False, "--local-only",
                        help="private source: its candidates are kept here and never exported"),
                    note: Optional[str] = typer.Option(None, "--note"),
                    db: Optional[str] = DB_OPTION) -> None:
    """Add a place to look."""
    store, _ = _ctx(db)
    from ..core.scopes import channel_add
    try:
        channel_add(store, scope, name, kind=kind, how=how, role=role, cadence_days=cadence,
                    local_only=local_only, note=note)
    except ValueError as exc:
        _die(str(exc))
    typer.echo(f"channel {name!r} added to {scope}")


@channel_app.command("from-pack")
def channel_from_pack_cmd(scope: str = typer.Argument(...),
                          db: Optional[str] = DB_OPTION) -> None:
    """Add the pack's standard places to look for this type, filled in with the
    scope's anchor and its members' counties. Re-run to refresh them."""
    store, schema = _ctx(db)
    from ..core.scopes import channels_from_pack
    try:
        out = channels_from_pack(store, schema, scope)
    except (ValueError, WriteError) as exc:
        _die(str(exc))
    typer.echo(f"{len(out['added'])} channel(s) from the pack: "
               f"{', '.join(out['added']) or 'none'}")
    for skip in out["skipped"]:
        typer.echo(f"  skipped {skip['channel']}: {skip['why']}")


@channel_app.command("rm")
def channel_rm_cmd(scope: str = typer.Argument(...), name: str = typer.Argument(...),
                   db: Optional[str] = DB_OPTION) -> None:
    """Remove a channel. Past sweeps that checked it are kept."""
    store, _ = _ctx(db)
    from ..core.scopes import channel_rm
    try:
        removed = channel_rm(store, scope, name)
    except ValueError as exc:
        _die(str(exc))
    if not removed:
        _die(f"no channel {name!r} on {scope}")
    typer.echo(f"channel {name!r} removed from {scope}")


@sweep_app.command("plan")
def sweep_plan_cmd(scope: str = typer.Argument(...),
                   json_out: bool = typer.Option(False, "--json"),
                   db: Optional[str] = DB_OPTION) -> None:
    """Everything a researcher needs for one sweep: criteria, members, due channels,
    open candidates, coverage gaps and the evidence rules (D45d)."""
    store, schema = _ctx(db)
    from ..core.scopes import render_sweep_plan, sweep_plan
    try:
        plan = sweep_plan(store, schema, scope)
    except ValueError as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(plan, indent=2) if json_out else render_sweep_plan(plan))


@sweep_app.command("brief")
def sweep_brief_cmd(scope: str = typer.Argument(...),
                    channel: Optional[str] = typer.Option(
                        None, "--channel", help="one channel's brief, for work split by "
                        "channel; without it, one prompt for a research run over the scope"),
                    due: bool = typer.Option(False, "--due",
                                             help="a brief for every channel that is due"),
                    limit: Optional[int] = typer.Option(
                        None, "--limit", help="the prompt: at most this many gaps to find"),
                    out: Optional[Path] = typer.Option(
                        None, "--out", help="write the prompt to this file, or one brief "
                        "per channel into this directory"),
                    claim: bool = typer.Option(
                        False, "--claim", help="claim each channel for its researcher first, "
                        "so nothing else in this graph sweeps it (D47n)"),
                    hours: Optional[float] = typer.Option(None, "--hours",
                                                          help="how long a claim holds"),
                    researcher: Optional[str] = typer.Option(
                        None, "--researcher", help="the agent that sweeps (default: one "
                        "named for each channel); in a shared dataset, one it lists"),
                    json_out: bool = typer.Option(False, "--json"),
                    db: Optional[str] = DB_OPTION) -> None:
    """The prompt for a research run over a scope: what we hold, what to find, where
    to look and what was tried — to hand to any researcher, who answers with an
    ordinary report (D55). With --channel or --due, one brief per channel (D46b)."""
    store, schema = _ctx(db)
    from ..core.scopes import channels, render_sweep_brief, sweep_brief
    if not (channel or due):
        if claim:
            _die("--claim takes a channel: `--channel C --claim`, or `--due --claim`")
        from ..core.research import render_research_prompt, research_prompt
        try:
            prompt = research_prompt(store, schema, scope, limit=limit)
        except (ValueError, WriteError) as exc:
            _die(str(exc))
        text = jsonlib.dumps(prompt, indent=2) if json_out else render_research_prompt(prompt)
        if out:
            path = out / f"{scope}.prompt.{'json' if json_out else 'md'}" if out.is_dir() else out
            path.write_text(text + "\n")
            typer.echo(f"{path}")
            return
        typer.echo(text)
        return
    try:
        local = {c["name"] for c in channels(store, scope) if c["local_only"]}
        if channel:
            names = [channel]
        else:
            # due and not being swept: a claimed channel is someone else's now
            names = [c["name"] for c in channels(store, scope) if c["available"] or not due]
        if not names:
            _die(f"no channels on {scope}" + (" are due" if due else ""))
        peer = _peer() if claim else None
        # a local-only channel's name never goes to the peer: its lease stays here
        briefs = {n: sweep_brief(store, schema, scope, n,
                                 claim=claim and (not peer or n in local),
                                 hours=hours, researcher=researcher)
                  for n in names}
        for n, brief in briefs.items():
            if peer and n not in local:        # held by the peer, for everyone (D51c)
                brief["lease"] = _peer_call(peer, "write", {
                    "op": "sweep_claim", "scope": scope, "channel": n, "hours": hours,
                    "researcher": researcher or n})["lease"]
    except (ValueError, WriteError) as exc:
        _die(str(exc))
    if out:
        out.mkdir(parents=True, exist_ok=True)
        for name, brief in briefs.items():
            path = out / f"{scope}.{name}.{'json' if json_out else 'md'}"
            path.write_text(jsonlib.dumps(brief, indent=2) if json_out
                            else render_sweep_brief(brief))
            typer.echo(f"{path}")
        return
    for i, (name, brief) in enumerate(briefs.items()):
        if i:
            typer.echo("\n" + "\u2500" * 60 + "\n")
        typer.echo(jsonlib.dumps(brief, indent=2) if json_out else render_sweep_brief(brief))


@sweep_app.command("record")
def sweep_record_cmd(scope: str = typer.Argument(...),
                     results: Path = typer.Option(
                         ..., "--results", exists=True, dir_okay=False,
                         help="JSON: channels checked, candidates, documents, and what a "
                         "research run tried, left and learnt (outcomes, leads, lessons)"),
                     by: Optional[str] = BY_OPTION,
                     db: Optional[str] = DB_OPTION) -> None:
    """Record one sweep or research run: where it looked, what it found, the pages
    it cites (fetched under `fetch: record`), and what it taught (D55)."""
    store, schema = _ctx(db)
    from ..core.scopes import sweep_record
    try:
        out = sweep_record(store, schema, scope, jsonlib.loads(results.read_text()),
                           actor=declared_actor(by), surface="cli")
    except (ValueError, WriteError) as exc:
        _die(str(exc))
    typer.echo(f"sweep {out['sweep_id']}: checked {', '.join(out['checked']) or 'nothing'}"
               + (f"; gave back the claim on {', '.join(out['released'])}"
                  if out.get("released") else ""))
    if out.get("report_account"):
        from ..core.report import render_account
        typer.echo("  " + render_account(out["report_account"]))
        for left in out["report_account"]["left_over"]:
            typer.secho(f"    left over, kept as a lead: {left['url']}",
                        fg=typer.colors.YELLOW)
    if out.get("usage"):
        typer.echo(f"  what the run used: disclosed for {out['usage']} model(s)")
    elif out.get("usage") is None:
        typer.echo("  what the run used: not disclosed (`run.usage` in the results, or "
                   f"`analects usage add {scope} --sweep {out['sweep_id']}`)")
    if out.get("new_channels"):
        typer.echo(f"  new channel(s): {', '.join(out['new_channels'])}")
    if out.get("outcomes"):
        typer.echo("  searches: " + ", ".join(f"{n} {k.replace('_', ' ')}"
                                             for k, n in sorted(out["outcomes"].items())))
    if out.get("leads"):
        typer.echo(f"  leads kept for the next run: {len(out['leads'])}")
    for l in out.get("lessons") or []:
        typer.echo(f"  learnt about {l['channel']} ({l['kind']}): {l['text']}")
    for w in out.get("warnings") or []:
        typer.secho(f"  ! {w}", fg=typer.colors.YELLOW)
    for d in out.get("documents") or []:
        if d.get("error"):
            typer.secho(f"  {d['url']}: {d['error']}", fg=typer.colors.YELLOW)
            continue
        if d.get("nothing_recorded"):
            typer.echo(f"  {d['url']}: read, nothing to record")
            continue
        staged = ", ".join(f"{n} {t}" for t, n in (d.get("staged") or {}).items())
        typer.echo(f"  {d['url']}: {staged or 'nothing to stage'}"
                   + (" (fetched)" if d.get("fetched") else "")
                   + (f"  ({len(d['refused'])} refused)" if d.get("refused") else ""))
        for r in d.get("refused") or []:
            typer.secho(f"      refused {r['mention']}: {r['why']}", fg=typer.colors.YELLOW)
    for c in out["candidates"]:
        seen = "  (seen before)" if c.get("seen_before") else ""
        detail = c.get("rule") or c.get("entity_id") or ""
        typer.echo(f"  {c['id']}  {c['name']}: {c['disposition']}"
                   + (f" — {detail}" if detail else "") + seen)
        if c.get("looks_like"):
            like = c["looks_like"]
            typer.secho(f"      looks like earlier candidate {like['id']} {like['name']!r}: "
                        f"if it is the same, record it with same_as", fg=typer.colors.YELLOW)


def _peer():
    """The hosted peer this dataset names, if any: where claims go (D51c)."""
    from ..serve.client import PeerClient, peer_url
    url = peer_url(cfg.dataset_dir())
    return PeerClient(url) if url else None


def _peer_call(client, tool: str, args: dict) -> dict:
    from ..serve.client import PeerError
    try:
        out = client.call(tool, {k: v for k, v in args.items() if v is not None})
    except (PeerError, PermissionError, OSError) as exc:
        _die(f"the peer at {client.url}: {exc}")
    if not out.get("ok"):
        _die(out.get("error") or "the peer refused")
    return out


@sweep_app.command("import-list")
def sweep_import_list_cmd(
        scope: str = typer.Argument(...),
        channel: str = typer.Option(..., "--channel", help="the list's own channel"),
        file: Path = typer.Option(..., "--file", exists=True, dir_okay=False,
                                  help="CSV, or TSV when it ends .tsv, with a header row"),
        name: str = typer.Option(..., "--name", help="the column holding each name"),
        field: list[str] = typer.Option([], "--field", help="COLUMN=property: carried "
                                        "into the candidate, for the scope's exclusions"),
        compare: list[str] = typer.Option([], "--compare", help="COLUMN=property: "
                                          "checked against what we hold for a matched "
                                          "member; a difference is kept as a lead"),
        url: Optional[str] = typer.Option(None, "--url", help="where the list is published"),
        how: Optional[str] = typer.Option(None, "--how", help="what the list is, for a "
                                          "new channel"),
        by: Optional[str] = BY_OPTION,
        db: Optional[str] = DB_OPTION) -> None:
    """Record another organisation's list as candidates on a channel of its own,
    matched against the scope, and compared where you say (D67c). A list points;
    it is never evidence."""
    import csv
    store, schema = _ctx(db)
    from ..core.scopes import import_list, list_recall, render_recall

    def pairs(items: list[str], what: str) -> dict[str, str]:
        out = {}
        for item in items:
            col, _, prop = item.partition("=")
            if not col or not prop:
                _die(f"{what} is COLUMN=property, not {item!r}")
            out[col] = prop
        return out
    delimiter = "\t" if file.suffix.lower() == ".tsv" else ","
    with file.open(newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh, delimiter=delimiter))
    if rows and name not in rows[0]:
        _die(f"no column {name!r}; the file has {', '.join(rows[0])}")
    try:
        out = import_list(store, schema, scope, channel, rows, name_col=name,
                          fields=pairs(field, "--field"), compare=pairs(compare, "--compare"),
                          url=url, how=how, actor=declared_actor(by), surface="cli")
    except (ValueError, WriteError) as exc:
        _die(str(exc))
    counts: dict[str, int] = {}
    for c in out["candidates"]:
        counts[c["disposition"]] = counts.get(c["disposition"], 0) + 1
    typer.echo(f"{channel}: {len(out['candidates'])} row(s) — "
               + ", ".join(f"{n} {d}" for d, n in sorted(counts.items())))
    for row in list_recall(store, scope):
        if row["channel"] == channel:
            typer.echo("  " + render_recall(row))
    proposed = {p["candidate"]: p for p in out["proposals"]}
    for c in out["candidates"]:
        if c["disposition"] == "open":
            p = proposed.get(c["id"])
            like = (f"  — {p['status'].replace('_', ' ')} {p['entity_name']!r} "
                    f"({p['entity']}, {p['score']:.2f})" if p else
                    f"  looks like {c['looks_like']['name']!r}" if c.get("looks_like") else "")
            typer.echo(f"  open  {c['id']}  {c['name']}{like}")
    if out["proposals"]:
        typer.echo(f"  {len(out['proposals'])} open name(s) have a proposed member: decide "
                   "each with `analects candidate resolve <id> matched --entity <id>`")
    for d in out["differs"]:
        typer.secho(f"  differs  {d['name']}: the list says {d['property']} is "
                    f"{d['listed']!r}, we hold {d['held']} (kept as a lead)",
                    fg=typer.colors.YELLOW)


@sweep_app.command("claim")
def sweep_claim_cmd(scope: str = typer.Argument(...), channel: str = typer.Argument(...),
                    hours: Optional[float] = typer.Option(
                        None, "--hours", help="how long it holds (default 4)"),
                    researcher: Optional[str] = typer.Option(
                        None, "--researcher", help="the agent sweeping it (default: the "
                        "channel's name, as its brief names the researcher)"),
                    lease: Optional[str] = typer.Option(None, "--lease",
                                                        help="renew this lease"),
                    json_out: bool = typer.Option(False, "--json"),
                    db: Optional[str] = DB_OPTION) -> None:
    """Say you are sweeping a channel, so nothing else in this graph does. It runs
    out on its own; recording the sweep gives it back (D47n). When the dataset
    names a peer, the claim is held there, for everyone (D51c)."""
    peer = _peer()
    if peer:
        out = _peer_call(peer, "write", {"op": "sweep_claim", "scope": scope,
                                         "channel": channel, "hours": hours,
                                         "researcher": researcher, "lease": lease})["lease"]
    else:
        store, schema = _ctx(db)
        from ..core.scopes import sweep_claim
        try:
            out = sweep_claim(store, schema, scope, channel, hours=hours,
                              researcher=researcher, lease=lease)
        except (ValueError, WriteError) as exc:
            _die(str(exc))
    typer.echo(jsonlib.dumps(out, indent=2) if json_out else
               f"{'renewed' if out['renewed'] else 'claimed'} {scope}/{channel} for "
               f"{out['by']} until {out['until'][:16].replace('T', ' ')} (lease {out['id']})")


@sweep_app.command("release")
def sweep_release_cmd(scope: str = typer.Argument(...), channel: str = typer.Argument(...),
                      lease: Optional[str] = typer.Option(
                          None, "--lease", help="needed to release someone else's claim"),
                      db: Optional[str] = DB_OPTION) -> None:
    """Give a claim back before it runs out."""
    peer = _peer()
    if peer:
        out = _peer_call(peer, "write", {"op": "sweep_release", "scope": scope,
                                         "channel": channel, "lease": lease})["lease"]
        typer.echo(f"released {scope}/{channel} (lease {out['id']}, held by {out['by']})")
        return
    store, _ = _ctx(db)
    from ..core.scopes import sweep_release
    try:
        out = sweep_release(store, scope, channel, lease=lease)
    except (ValueError, WriteError) as exc:
        _die(str(exc))
    typer.echo(f"released {scope}/{channel} (lease {out['id']}, held by {out['by']})")


@candidate_app.command("list")
def candidate_list_cmd(scope: str = typer.Argument(...),
                       open_only: bool = typer.Option(False, "--open"),
                       json_out: bool = typer.Option(False, "--json"),
                       db: Optional[str] = DB_OPTION) -> None:
    """Candidates for a scope and their latest disposition."""
    store, _ = _ctx(db)
    from ..core.scopes import candidate_list
    rows = candidate_list(store, scope, open_only=open_only)
    if json_out:
        typer.echo(jsonlib.dumps(rows, indent=2))
        return
    for c in rows:
        detail = c.get("rule") or c.get("why") or c.get("entity_id") or ""
        typer.echo(f"{c['id']}  {c['name']}  [{c['disposition']}]  via {c['channel'] or '?'}"
                   + (f" — {detail}" if detail else ""))
    if not rows:
        typer.echo("no candidates.")


@candidate_app.command("resolve")
def candidate_resolve_cmd(candidate: str = typer.Argument(...),
                          disposition: str = typer.Argument(
                              ..., metavar="matched|added|excluded|unsourced|duplicate|open"),
                          entity: Optional[str] = typer.Option(None, "--entity"),
                          rule: Optional[str] = typer.Option(
                              None, "--rule", help="the scope exclusion it falls under"),
                          why: Optional[str] = typer.Option(None, "--why"),
                          by: Optional[str] = BY_OPTION,
                          db: Optional[str] = DB_OPTION) -> None:
    """Decide a candidate. Each decision is kept; the latest counts."""
    store, schema = _ctx(db)
    from ..core.scopes import candidate_resolve
    try:
        c = candidate_resolve(store, schema, candidate, disposition, entity=entity, rule=rule,
                              why=why, actor=declared_actor(by), surface="cli")
    except (ValueError, WriteError) as exc:
        _die(str(exc))
    typer.echo(f"{c['id']}  {c['name']}: {c['disposition']}")


@coverage_app.command("add")
def coverage_add_cmd(scope: str = typer.Argument(...),
                     count: int = typer.Argument(...),
                     from_event: str = typer.Option(..., "--from"),
                     qualifier: Optional[str] = typer.Option(
                         None, "--qualifier", help="what was counted, in the source's words"),
                     as_of: Optional[str] = typer.Option(None, "--as-of"),
                     db: Optional[str] = DB_OPTION) -> None:
    """Stage a cited statement of how many members the scope should have (D45b)."""
    store, schema = _ctx(db)
    from ..core.scopes import add_coverage
    try:
        r = add_coverage(store, schema, scope=scope, count=count, from_event=from_event,
                         qualifier=qualifier, as_of=as_of)
    except (ValueError, WriteError) as exc:
        _die(str(exc))
    typer.echo(f"{r.id} staged: {scope} = {count}"
               + (f" {qualifier}" if qualifier else ""))


# ------------------------------------------------------------------ notes


@app.command("truth")
def truth_cmd(entity: str = typer.Argument(...),
              set_: str = typer.Option(..., "--set", help="2-6 sentences"),
              db: Optional[str] = DB_OPTION) -> None:
    """Stage compiled truth: an analyst's current view. Inference, never evidence."""
    store, schema = _ctx(db)
    try:
        result = set_truth(store, entity_id=resolve_ref(store, schema, entity), text=set_)
    except WriteError as exc:
        _die(str(exc))
    _warn(result.warnings)
    typer.echo(result.id)


@app.command("defer")
def defer_cmd(
    args: list[str] = typer.Argument(..., help='"<text>"  |  resolve <id>  |  drop <id>'),
    reason: Optional[str] = typer.Option(None, "--reason",
                                         help="no_site | unsourced | ambiguous_entity | "
                                              "out_of_scope"),
    source: Optional[str] = typer.Option(None, "--source"),
    entity: Optional[str] = typer.Option(None, "--entity", help="the entity it belongs near"),
    into: Optional[str] = typer.Option(None, "--into", help="resolve: claim or entity id"),
    why: Optional[str] = typer.Option(None, "--why", help="drop: why"),
    db: Optional[str] = DB_OPTION,
) -> None:
    """Park what you cannot place — or close a parked item."""
    store, schema = _ctx(db)
    try:
        if args[0] in ("resolve", "drop"):
            if len(args) != 2:
                _die(f"usage: analects defer {args[0]} <df_id>")
            kind = "resolved" if args[0] == "resolve" else "dropped"
            result = close(store, target_id=args[1], kind=kind, into_id=into, why=why)
        else:
            if not reason:
                _die("say why it is deferred: --reason no_site|unsourced|"
                     "ambiguous_entity|out_of_scope")
            entity_id = resolve_ref(store, schema, entity) if entity else None
            result = defer(store, text=" ".join(args), reason=reason, source_url=source,
                           entity_id=entity_id)
    except WriteError as exc:
        _die(str(exc))
    typer.echo(result.id)


@app.command("ask")
def ask_cmd(entity: str = typer.Argument(...),
            question: str = typer.Argument(...),
            db: Optional[str] = DB_OPTION) -> None:
    """Stage an open question on an entity."""
    store, schema = _ctx(db)
    try:
        result = ask(store, entity_id=resolve_ref(store, schema, entity), text=question)
    except WriteError as exc:
        _die(str(exc))
    typer.echo(result.id)


@app.command("answer")
def answer_cmd(question: str = typer.Argument(..., help="qn_… id"),
               from_event: Optional[str] = typer.Option(None, "--from",
                                                        help="the event that answers it"),
               drop: bool = typer.Option(False, "--drop"),
               why: Optional[str] = typer.Option(None, "--why"),
               db: Optional[str] = DB_OPTION) -> None:
    """Close an open question: answered from an event, or dropped."""
    store, _ = _ctx(db)
    try:
        if drop:
            result = close(store, target_id=question, kind="dropped", why=why)
        else:
            if not from_event:
                _die("cite the event that answers it (--from), or --drop --why")
            result = close(store, target_id=question, kind="answered", event_id=from_event)
    except WriteError as exc:
        _die(str(exc))
    typer.echo(result.id)


# ---------------------------------------------------------------- identity


@app.command("read")
def read_cmd(url: str = typer.Argument(..., help="the page or document to read"),
             out: Path = typer.Option(..., "--out", help="where to save its text"),
             via: Optional[str] = typer.Option(
                 None, "--via", help="the page that lists it, opened first, as a browser "
                 "would (a portal's documents tab)"),
             db: Optional[str] = DB_OPTION) -> None:
    """Read a page through analects' own reader and save its text, for a quote to be
    checked against (`text_file`). It reads as a person's browser would and no
    further: the site's own cookies for this run, the listing before its
    document, a server's pace and refusals kept, a disclaimer agreed only if
    analects.yaml allows (D64c). It writes nothing to the graph."""
    from ..core.config import load_config
    from ..core.polite import Unread, read_page
    store, _ = _ctx(db)
    try:
        page = read_page(store, load_config(), url, via)
    except Unread as exc:
        _die(f"not read: {exc}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page["text"])
    typer.echo(f"{out}: {len(page['text']):,} characters from {url}")
    for link in page["links"]:
        typer.echo(f"  link: {link}")


@app.command("find")
def find_cmd(text: str = typer.Argument(..., help="a name, an alias, or an external id"),
             type_name: str = typer.Option(..., "--type"),
             fields: list[str] = typer.Option([], "--fields", "-f",
                                              help="k=v context: country, operator, ids…"),
             json_out: bool = typer.Option(False, "--json"),
             db: Optional[str] = DB_OPTION) -> None:
    """Is this an entity we already have? Candidates, with the layer that matched."""
    store, schema = _ctx(db)
    try:
        result = find(store, schema, text, type_name, fields=_kv(fields))
    except PackError as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(result.json(), indent=2) if json_out else render_find(result))


@app.command("dupes")
def dupes_cmd(type_name: Optional[str] = typer.Option(None, "--type"),
              stage: bool = typer.Option(False, "--stage",
                                         help="stage each pair as a merge awaiting confirmation"),
              json_out: bool = typer.Option(False, "--json"),
              db: Optional[str] = DB_OPTION) -> None:
    """Entities that look like the same thing. Read-only unless --stage."""
    store, schema = _ctx(db)
    pairs = dupes(store, schema, type_name)
    if stage:
        for pair in pairs:
            merge_entities(store, merged_away=pair.a, kept=pair.b, from_event=None,
                           why=f"analects dupes: {pair.layer} — {'; '.join(pair.reasons)}")
    if json_out:
        typer.echo(jsonlib.dumps([p.json() for p in pairs], indent=2))
    else:
        typer.echo(render_dupes(pairs))
        if stage and pairs:
            typer.echo(f"staged {len(pairs)} merge(s); each waits for `analects merge <id>`")


@app.command("merge-entities")
def merge_entities_cmd(a: str = typer.Argument(..., help="merged away"),
                       b: str = typer.Argument(..., help="kept"),
                       from_event: Optional[str] = typer.Option(None, "--from"),
                       why: Optional[str] = typer.Option(None, "--why"),
                       db: Optional[str] = DB_OPTION) -> None:
    """Stage a merge of A into B. It waits for `analects merge <id>` (hard rule 4)."""
    store, schema = _ctx(db)
    try:
        # merging needs the entities themselves, not what they may already resolve to
        ids = [x if store.get("entities", x) else resolve_ref(store, schema, x) for x in (a, b)]
        result = merge_entities(store, merged_away=ids[0], kept=ids[1],
                                from_event=from_event, why=why)
    except WriteError as exc:
        _die(str(exc))
    _warn(result.warnings)
    typer.echo(result.id)


@app.command("unmerge")
def unmerge_cmd(decision: str = typer.Argument(..., help="the dc_… id of the merge"),
                why: str = typer.Option(..., "--why"),
                db: Optional[str] = DB_OPTION) -> None:
    """Stage the undoing of an entity merge. It waits for `analects merge <id>`."""
    store, _ = _ctx(db)
    try:
        result = unmerge(store, same_as_id=decision, why=why)
    except WriteError as exc:
        _die(str(exc))
    _warn(result.warnings)
    typer.echo(result.id)


@app.command("not-same")
def not_same_cmd(a: str = typer.Argument(...), b: str = typer.Argument(...),
                 why: str = typer.Option(..., "--why"),
                 db: Optional[str] = DB_OPTION) -> None:
    """Record that two entities are different, so they are never proposed again."""
    store, schema = _ctx(db)
    try:
        ids = [x if store.get("entities", x) else resolve_ref(store, schema, x) for x in (a, b)]
        result = not_same(store, a=ids[0], b=ids[1], why=why)
    except WriteError as exc:
        _die(str(exc))
    typer.echo(result.id)


# ----------------------------------------------------------------- review


# ----------------------------------------------------------------- check


@app.command("check")
def check_cmd(document: Optional[Path] = typer.Argument(
                  None, help="the document you read; omit it with --fetch"),
              source: Optional[str] = typer.Option(None, "--source",
                                                   help="URL of the document"),
              type_: Optional[str] = typer.Option(None, "--type", help="source type"),
              mentions: Optional[str] = typer.Option(None, "--mentions", metavar="FILE",
                                                     help="JSON: one object per fact"),
              report: Optional[Path] = typer.Option(
                  None, "--report", exists=True, dir_okay=False,
                  help="a research run's report: read every page it cites, check its "
                       "quotes against them, and write a results skeleton (D56)"),
              scope: Optional[str] = typer.Option(None, "--scope",
                                                  help="with --report: the scope it is for"),
              out: Optional[Path] = typer.Option(
                  None, "--out", help="with --report: save the pages and results.json here"),
              published_at: Optional[str] = typer.Option(None, "--published-at"),
              publisher: Optional[str] = typer.Option(None, "--publisher"),
              ops_out: Optional[str] = typer.Option(
                  None, "--ops-out", metavar="FILE",
                  help="write the staged-ready batch here"),
              fetch_page: bool = typer.Option(False, "--fetch",
                                              help="read --source over the network "
                                                   "instead of passing a file"),
              json_out: bool = typer.Option(False, "--json"),
              db: Optional[str] = DB_OPTION) -> None:
    """Triage a document, or a research run's report, against the graph. Writes
    nothing to the graph."""
    store, schema = _ctx(db)
    if report:
        from ..core.report import ReportError, prepare_report, render_prepared
        if not scope:
            _die("--report needs --scope: the scope the run was for")
        try:
            prepared = prepare_report(store, schema, scope, report.read_text(),
                                      report_file=str(report.resolve()), out=out)
        except (ReportError, ValueError) as exc:
            _die(str(exc))
        if json_out:
            for pg in prepared["pages"]:
                pg.pop("text", None)
            typer.echo(jsonlib.dumps(prepared, indent=2))
        else:
            typer.echo(render_prepared(prepared))
        return
    if not (source and type_ and mentions):
        _die("check needs --source, --type and --mentions (or --report and --scope)")
    if document is None and not fetch_page:
        _die("pass the document you read, or --fetch to read --source now")
    try:
        body = fetch(source, load_config()) if document is None else document.read_text()
        result = check(store, schema, text=body, url=source,
                       source_type=type_, mentions=load_mentions(mentions),
                       published_at=published_at, publisher=publisher,
                       text_file=str(document) if document else None)
    except (CheckError, PackError, FetchError) as exc:
        _die(str(exc))
    except FileNotFoundError as exc:
        _die(str(exc))
    if ops_out:
        Path(ops_out).write_text(jsonlib.dumps({"ops": result.ops}, indent=2))
    if json_out:
        typer.echo(jsonlib.dumps(result.json(), indent=2))
        return
    typer.echo(render_check(result))
    if ops_out:
        typer.echo(f"\nops written to {ops_out} — read them, then "
                   f"`analects write --ops {ops_out}`")


# ----------------------------------------------------------- ops and import


@app.command("write")
def write_cmd(ops_file: str = typer.Option(..., "--ops", metavar="FILE",
                                           help="JSON: a list of ops, or {\"ops\": [...]}"),
              json_out: bool = typer.Option(False, "--json"),
              db: Optional[str] = DB_OPTION) -> None:
    """Stage a batch of writes from a file. All of it lands, or none of it does."""
    store, schema = _ctx(db)
    try:
        result = run_ops(store, schema, load_ops(ops_file))
    except (OpsError, SourceError, WriteError) as exc:
        _die(str(exc))
    if json_out:
        typer.echo(jsonlib.dumps(result.json(), indent=2))
        return
    typer.echo(f"staged in {result.changeset_id}: "
               + ", ".join(f"{n} {op}" for op, n in result.counts().items()))
    for name, id_ in result.refs.items():
        typer.echo(f"  {name} = {id_}")
    _warn(result.warnings)


@app.command("import")
def import_cmd(name: Optional[str] = typer.Argument(None, help="importer name"),
               path: Optional[str] = typer.Argument(None, help="file or directory"),
               list_: bool = typer.Option(False, "--list", help="list importers"),
               limit: Optional[int] = typer.Option(None, "--limit",
                                                   help="stop after N records"),
               stage: bool = typer.Option(False, "--stage",
                                          help="leave it staged for review"),
               dry_run: bool = typer.Option(False, "--dry-run",
                                            help="say what it would do; write nothing"),
               published_at: Optional[str] = typer.Option(
                   None, "--published-at", help="the date this copy was published"),
               new: list[str] = typer.Option(
                   None, "--new", help="a deferred subject you have checked and "
                                       "confirmed is its own entity (repeatable)"),
               refresh: bool = typer.Option(
                   False, "--refresh", help="read pages again even if read in the last "
                                            "refresh_hours (an importer that reads the web)"),
               verbose: bool = typer.Option(False, "--verbose", "-v"),
               json_out: bool = typer.Option(False, "--json"),
               db: Optional[str] = DB_OPTION) -> None:
    """Import a dataset: one event per record, resolved against what we hold."""
    if list_ or not name:
        for importer in sorted(importers().values(), key=lambda i: i.name):
            typer.echo(f"{importer.name}\n  {importer.description}")
        return
    store, schema = _ctx(db)
    try:
        result = run_import(store, schema, name, path, limit=limit,
                            merge_after=not stage, dry_run=dry_run,
                            published_at=published_at, accept_new=list(new or ()),
                            actor=declared_actor(None), surface="cli", refresh=refresh)
    except (ImportFailed, WriteError, SourceError, OpsError) as exc:
        _die(str(exc))
    if json_out:
        typer.echo(jsonlib.dumps(result.json(), indent=2))
        return
    typer.echo(render_import(result, verbose=verbose))
    if not dry_run and result.merged.get("entities"):
        for pair in dupes(store, schema):
            typer.secho(f"  ⚠ possible duplicate: {pair.a_name!r} ({pair.a}) ~ "
                        f"{pair.b_name!r} ({pair.b}) — {pair.layer}",
                        fg=typer.colors.YELLOW)


# ------------------------------------------------------------------ review


@app.command("review")
def review_cmd(changeset: Optional[str] = typer.Option(None, "--changeset"),
               from_: Optional[str] = FROM_OPTION,
               bundle: Optional[str] = typer.Option(None, "--bundle",
                                                    help="the changeset a pulled bundle carried"),
               diff: bool = typer.Option(False, "--diff",
                                         help="what a changeset already changed"),
               verbose: bool = typer.Option(False, "--verbose", "-v",
                                            help="every row in full, not its diff"),
               queue: bool = typer.Option(False, "--queue",
                                          help="one item per proposal: old, new, quote, "
                                               "support (D49c)"),
               interactive: bool = typer.Option(False, "--interactive", "-i",
                                                help="decide the queue one key at a time"),
               accept: bool = typer.Option(False, "--accept",
                                           help="accept every item the filters select"),
               reject_all: bool = typer.Option(False, "--reject",
                                               help="reject every item the filters select"),
               yes: bool = typer.Option(False, "--yes", help="apply --accept/--reject"),
               html_out: Optional[Path] = typer.Option(
                   None, "--html", help="write the queue as a page that saves decisions"),
               apply: Optional[Path] = typer.Option(
                   None, "--apply", exists=True, dir_okay=False,
                   help="apply a decisions file from the page"),
               advice: Optional[Path] = typer.Option(
                   None, "--advice", exists=True, dir_okay=False,
                   help="an agent's advice, shaped like a decisions file, shown on each "
                        "item for you to take or overrule (D49f)"),
               scope: Optional[str] = typer.Option(None, "--scope"),
               set_: Optional[str] = typer.Option(None, "--set"),
               type_name: Optional[str] = typer.Option(None, "--type"),
               props: Optional[str] = typer.Option(None, "--props"),
               support: Optional[str] = typer.Option(
                   None, "--support", help="supported, unclear, not_supported (comma-separated)"),
               source: Optional[str] = typer.Option(None, "--source",
                                                    help="part of the source URL"),
               change: Optional[str] = typer.Option(
                   None, "--change",
                   help="missing, changed, corroborates, alongside, withdrawn"),
               group: str = typer.Option("source", "--group", help="source or entity"),
               why: Optional[str] = typer.Option(None, "--why"),
               by: Optional[str] = BY_OPTION,
               json_out: bool = typer.Option(False, "--json"),
               db: Optional[str] = DB_OPTION) -> None:
    """Staged work, grouped by entity, with what it would change and what waits.
    With --queue: one item per proposal, decided one key at a time or in bulk."""
    store, schema = _ctx(db)
    if queue or apply or html_out or interactive or accept or reject_all or advice:
        _review_queue(store, schema, changeset=changeset, from_=from_, bundle=bundle,
                      interactive=interactive, accept=accept, reject_all=reject_all, yes=yes,
                      html_out=html_out, apply=apply, advice=advice, scope=scope or set_,
                      type_name=type_name, props=props, support=support, source=source,
                      change=change, group=group, why=why, by=by, json_out=json_out)
        return
    for typo in unknown_escalations(load_config()):
        _warn([f'analects.yaml has escalate.{typo}, which this build does not know — '
               f'it does nothing'])
    target = changeset
    if bundle:
        row = store.db.execute("SELECT changeset_id FROM bundles WHERE id LIKE ?",
                               (bundle + "%",)).fetchone()
        if not row or not row[0]:
            _die(f"no pulled changeset bundle {bundle!r} in this graph")
        target = row[0]
    if from_:
        try:
            target = store.changesets_from(from_)
        except WhoError as exc:
            _die(str(exc))
    reviews = build_review(store, schema, target, merged=diff)
    if not diff:
        for r in reviews:
            flag_duplicates(store, schema, r)
    if json_out:
        typer.echo(jsonlib.dumps([r.json() for r in reviews], indent=2))
    else:
        typer.echo(render_review(store, reviews, verbose=verbose, merged=diff))




def _review_queue(store, schema, *, changeset, from_, bundle, interactive, accept,
                  reject_all, yes, html_out, apply, scope, type_name, props, support, source,
                  change, group, why, by, json_out, advice=None) -> None:
    from ..core.queue import (QueueError, apply_decisions, build_queue, render_applied,
                              render_html, render_queue, run_keys, summarise)
    actor = declared_actor(by)
    if apply and advice:
        _die("--advice is shown on the queue; --apply applies decisions. Take the advice "
             "on the page (t, or Take all advice), then apply what it saves")
    if apply:
        try:
            decisions = jsonlib.loads(apply.read_text())
            decisions = decisions.get("decisions", decisions) \
                if isinstance(decisions, dict) else decisions
            out = apply_decisions(store, schema, decisions, actor=actor, surface="cli",
                                  why=why)
        except (QueueError, WriteError, ValueError) as exc:
            _die(str(exc))
        typer.echo(jsonlib.dumps(out, indent=2) if json_out else render_applied(out))
        return
    if accept and reject_all:
        _die("--accept or --reject, not both")
    if bundle:
        row = store.db.execute("SELECT changeset_id FROM bundles WHERE id LIKE ?",
                               (bundle + "%",)).fetchone()
        if not row or not row[0]:
            _die(f"no pulled changeset bundle {bundle!r} in this graph")
        changeset = row[0]
    members = None
    try:
        if scope or type_name:
            _, members = _gap_members(store, schema, scope, None, type_name, None)
        advised = None
        if advice:
            try:
                advised = jsonlib.loads(advice.read_text())
            except ValueError as exc:
                raise QueueError(f"{advice}: not JSON ({exc})") from exc
        q = build_queue(store, schema, changeset=changeset, from_=from_, members=members,
                        props=_props(props) or None, support=_props(support) or None,
                        source=source, change=_props(change) or None, group_by=group,
                        advice=advised)
    except (QueueError, ValueError, WriteError, WhoError) as exc:
        _die(str(exc))
    items = q["items"]
    if html_out:
        html_out.write_text(render_html(q))
        typer.echo(f"{html_out}: {len(items)} proposal(s). Open it, decide, download the "
                   f"decisions, then `analects review --apply <decisions.json>`")
        return
    if accept or reject_all:
        action = "accept" if accept else "reject"
        if not items:
            _die("the filters select nothing")
        if not yes:
            typer.echo(render_queue(q, limit=40))
            typer.echo(f"\nwould {action} {len(items)} proposal(s); add --yes to do it")
            return
        try:
            out = apply_decisions(store, schema,
                                  [{"id": i["id"], "action": action} for i in items],
                                  actor=actor, surface="cli", why=why)
        except (QueueError, WriteError) as exc:
            _die(str(exc))
        typer.echo(jsonlib.dumps(out, indent=2) if json_out else render_applied(out))
        return
    if interactive:
        if not items:
            typer.echo("the queue is empty.")
            return
        decisions = run_keys(items, getchar=_getchar, echo=typer.echo,
                             prompt=lambda text, default: typer.prompt(
                                 text, default=default, show_default=bool(default)))
        typer.echo("\n" + summarise(decisions, len(items)))
        act = [d for d in decisions if d["action"] != "skip"]
        if not act:
            return
        typer.echo("apply these? [y/n] ", nl=False)
        if (_getchar() or "").lower() != "y":
            typer.echo("\nnothing applied.")
            return
        typer.echo("")
        try:
            out = apply_decisions(store, schema, decisions, actor=actor, surface="cli",
                                  why=why)
        except (QueueError, WriteError) as exc:
            _die(str(exc))
        typer.echo(render_applied(out))
        return
    typer.echo(jsonlib.dumps(q, indent=2) if json_out else render_queue(q))


def _getchar() -> str:
    """One key, without Enter, when there is a terminal; one line per key
    otherwise, so decisions can be piped in, one key (or reason) per line."""
    import sys
    if sys.stdin.isatty():
        return click.getchar()
    line = sys.stdin.readline()
    return line.strip()[:1] if line else "q"


@app.command("merge")
def merge_cmd(ids: list[str] = typer.Argument(None),
              all_: bool = typer.Option(
                  False, "--all", help="every waiting row in the graph, from every changeset "
                                       "and contributor; never with --changeset or --from (D33g)"),
              changeset: Optional[str] = typer.Option(None, "--changeset"),
              from_: Optional[str] = FROM_OPTION,
              confirm: list[str] = typer.Option(
                  None, "--confirm", metavar="OP",
                  help="an op you have reviewed and accept in bulk, e.g. entity"),
              by: Optional[str] = BY_OPTION,
              why: Optional[str] = typer.Option(
                  None, "--why", help="the instruction or reason this merge acts on"),
              db: Optional[str] = DB_OPTION) -> None:
    """Apply staged changes to the main graph. Every row merged is logged (D44)."""
    store, schema = _ctx(db)
    from ..core.store import utcnow
    started = utcnow()
    try:
        counts = merge(store, list(ids) if ids else None, changeset_id=changeset,
                       all_=all_, schema=schema, confirm=list(confirm or ()),
                       actor=declared_actor(by), surface="cli", why=why, from_=from_)
    except WriteError as exc:
        _die(str(exc))
    if not counts:
        typer.echo("nothing to merge.")
        return
    typer.echo("merged " + ", ".join(f"{n} {t}" for t, n in counts.items()))
    if counts.get("held for review"):
        typer.echo(f"  {counts['held for review']} row(s) wait for you \u2014 "
                   f"`analects review` says why")
    if counts.get("held for confirmation"):
        typer.echo("  entity merges wait for a human: `analects review`, then `analects merge <dc_id>`")
    if counts.get("entities"):
        # D21: every newly merged entity is checked against what was already there
        for pair in dupes(store, schema, since=started):
            typer.secho(f"  \u26a0 possible duplicate: {pair.a_name!r} ({pair.a}) ~ "
                        f"{pair.b_name!r} ({pair.b}) \u2014 {pair.layer}, "
                        f"{'; '.join(pair.reasons)}", fg=typer.colors.YELLOW)


@app.command("reject")
def reject_cmd(id_: Optional[str] = typer.Argument(None),
               why: Optional[str] = typer.Option(None, "--why"),
               from_: Optional[str] = FROM_OPTION,
               by: Optional[str] = BY_OPTION,
               db: Optional[str] = DB_OPTION) -> None:
    """Reject a staged row and everything depending on it — or, with --from, all
    of one contributor's staged work. Nothing is deleted, and the reason is kept
    with the decision (D44)."""
    if bool(id_) == bool(from_):
        _die("name one staged row, or --from <handle[/agent]>, not both")
    store, schema = _ctx(db)
    try:
        if from_:
            counts = reject_from(store, from_, why, actor=declared_actor(by),
                                 surface="cli")
        else:
            counts = reject(store, id_, why, actor=declared_actor(by), surface="cli")
    except (WriteError, WhoError) as exc:
        _die(str(exc))
    if not counts:
        typer.echo("nothing staged to reject.")
        return
    typer.echo("rejected " + ", ".join(f"{n} {t}" for t, n in counts.items()))


@app.command("revert")
def revert_cmd(target: str = typer.Argument(..., help="a changeset, or a bundle that carried one"),
               why: str = typer.Option(..., "--why"),
               json_out: bool = typer.Option(False, "--json"),
               db: Optional[str] = DB_OPTION) -> None:
    """Undo merged work: stage a revert of a changeset, which waits for a person
    (`analects merge <dc_id>`) and then rejects everything the changeset merged (D49e)."""
    from ..core.revert import render_staged_revert, stage_revert
    store, _ = _ctx(db)
    try:
        out = stage_revert(store, target, why)
    except WriteError as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(out, indent=2) if json_out else render_staged_revert(out))


# ---------------------------------------------------------------- the log

DATASET_OPTION = typer.Option(
    None, "--dataset", metavar="DIR",
    help="the dataset (default $ANALECTS_DATASET, else `dataset:` in analects.yaml)")
dataset_app = typer.Typer(help="A dataset: the log a graph is rebuilt from (D47c).")
app.add_typer(dataset_app, name="dataset")
bundle_app = typer.Typer(help="Changesets written out as plain files (D47c).")
app.add_typer(bundle_app, name="bundle")


def _ds(dataset: Optional[str]):
    return dataset or cfg.dataset_dir()


def _belong_to(dataset: Optional[str]) -> Optional[str]:
    """A graph pulled from or made into a dataset belongs to it: remember it in
    analects.yaml, so review knows who may contribute (D47k) and settings come from it
    (D47e). Never overrides a dataset already configured."""
    import yaml
    if not dataset or cfg.dataset_dir() is not None:
        return None
    conf = cfg.config_path()
    data = (yaml.safe_load(conf.read_text()) or {}) if conf.exists() else {}
    data["dataset"] = str(Path(dataset).resolve())
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(yaml.safe_dump(data, sort_keys=False))
    return data["dataset"]


@dataset_app.command("init")
def dataset_init_cmd(path: str = typer.Argument(..., help="directory to make a dataset"),
                     ci: bool = typer.Option(False, "--ci",
                                             help="also write the GitHub Actions check"),
                     json_out: bool = typer.Option(False, "--json")) -> None:
    """Make a dataset carrying the settings in force now, so nothing changes value."""
    from ..core.bundles import BundleError, dataset_init, render_dataset, write_ci
    try:
        schema = cfg.graph_schema()
        info = dataset_init(Path(path), schema, load_config(),
                            topic={k: read_meta(cfg.db_path(), k) for k in ("title", "about")})
        if ci:
            info["ci"] = write_ci(Path(path))
    except (BundleError, PackError) as exc:
        _die(str(exc))
    joined = _belong_to(path)
    typer.echo(jsonlib.dumps(info, indent=2) if json_out else render_dataset(info)
               + (f"\nci:        {', '.join(info['ci'])} — set the repository variable ANALECTS_SOURCE "
                  "to pin the analects it verifies with"
                  if ci and not json_out else "")
               + (f"\nthis graph now belongs to it (analects.yaml dataset: {joined})"
                  if joined and not json_out else ""))


@dataset_app.command("show")
def dataset_show_cmd(dataset: Optional[str] = DATASET_OPTION,
                     json_out: bool = typer.Option(False, "--json")) -> None:
    """Its packs, shared settings, bundles and captures — and any of your analects.yaml
    settings it overrides (D47e)."""
    from ..core.bundles import BundleError, dataset_info, render_dataset
    try:
        ds = _ds(dataset)
        info = dataset_info(ds, cfg.dataset_schema(ds))
    except (BundleError, PackError) as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(info, indent=2) if json_out else render_dataset(info))


@bundle_app.command("export")
def bundle_export_cmd(changeset: Optional[str] = typer.Option(
                          None, "--changeset", help="one changeset (default: all)"),
                      dataset: Optional[str] = DATASET_OPTION,
                      json_out: bool = typer.Option(False, "--json"),
                      db: Optional[str] = DB_OPTION) -> None:
    """Write what the dataset does not hold yet. Exporting seals a changeset: it
    takes no more writes, and your next write opens a new one."""
    from ..core.bundles import BundleError, export, render_export
    store, schema = _ctx(db)
    try:
        result = export(store, schema, _ds(dataset), changeset=changeset)
    except BundleError as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(result, indent=2) if json_out else render_export(result))


@bundle_app.command("list")
def bundle_list_cmd(dataset: Optional[str] = DATASET_OPTION,
                    json_out: bool = typer.Option(False, "--json")) -> None:
    """Every bundle in the dataset, oldest first."""
    from ..core.bundles import BundleError, bundle_list, render_list
    try:
        rows = bundle_list(_ds(dataset))
    except BundleError as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(rows, indent=2) if json_out else render_list(rows))


@bundle_app.command("show")
def bundle_show_cmd(ref: str = typer.Argument(..., help="a bundle id (or its prefix)"),
                    dataset: Optional[str] = DATASET_OPTION,
                    json_out: bool = typer.Option(False, "--json")) -> None:
    """One bundle: whose, what it holds, and which readings it did not share."""
    from ..core.bundles import BundleError, bundle_show, render_show
    try:
        m = bundle_show(_ds(dataset), ref)
    except BundleError as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(m, indent=2) if json_out else render_show(m))


@bundle_app.command("verify")
def bundle_verify_cmd(ids: list[str] = typer.Argument(None, help="bundle ids (default: all)"),
                      since: Optional[str] = typer.Option(
                          None, "--since", help="only bundles a git ref lacks, e.g. origin/main"),
                      dataset: Optional[str] = DATASET_OPTION,
                      json_out: bool = typer.Option(False, "--json")) -> None:
    """Check bundles before a person looks: intact, signed by a listed contributor,
    within the rules, and the dataset still rebuilds (D47i). Exits 1 on failure."""
    from ..core.bundles import BundleError
    from ..core.verify import render_verify, verify
    try:
        ds = _ds(dataset)
        result = verify(ds, cfg.dataset_schema(ds), since=since,
                        ids=list(ids) if ids else None)
    except (BundleError, PackError) as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(result, indent=2) if json_out else render_verify(result))
    if not result["ok"]:
        raise typer.Exit(1)


@app.command("pull")
def pull_cmd(dataset: Optional[str] = DATASET_OPTION,
             stage: bool = typer.Option(False, "--stage",
                                        help="propose possible duplicates as merges"),
             no_git: bool = typer.Option(False, "--no-git", help="do not run git pull"),
             json_out: bool = typer.Option(False, "--json"),
             db: Optional[str] = DB_OPTION) -> None:
    """Bring the dataset's new bundles into this graph, keeping everything local."""
    from ..core.bundles import BundleError, pull, render_pull
    store, schema = _ctx(db)
    joined = _belong_to(dataset)
    try:
        result = pull(store, schema, _ds(dataset), git=not no_git, stage_dupes=stage)
    except BundleError as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(result, indent=2) if json_out else render_pull(result))
    if joined and not json_out:
        typer.echo(f"this graph now belongs to {joined} (analects.yaml dataset:): review "
                   f"applies its contributors, and its settings apply here")


@scope_app.command("share")
def scope_share_cmd(name: str = typer.Argument(...),
                    dataset: Optional[str] = DATASET_OPTION,
                    json_out: bool = typer.Option(False, "--json"),
                    db: Optional[str] = DB_OPTION) -> None:
    """Write a scope into the dataset so others can work in it. From then on the
    file is its definition; local-only channels stay here (D47l)."""
    from ..core.bundles import BundleError
    from ..core.privacy import private_terms
    from ..core.scopes import scope_share
    store, schema = _ctx(db)
    terms = private_terms()
    try:
        out = scope_share(store, schema, name, _ds(dataset), terms=terms)
    except (ValueError, BundleError, WriteError) as exc:
        _die(str(exc))
    if json_out:
        typer.echo(jsonlib.dumps(out, indent=2))
        return
    h = out["history"]
    typer.echo(f"shared {name} as {out['file']}: {len(out['channels'])} channel(s)"
               + (f"; kept here: {', '.join(out['local_channels'])} (local only)"
                  if out["local_channels"] else ""))
    if any(h.values()):
        typer.echo(f"  its history travels with the next export: {h['sweeps']} sweep(s), "
                   f"{h['candidates']} candidate(s), {h['dispositions']} decision(s)"
                   + (f"; {out['kept_local_sweeps']} sweep(s) that also looked at a "
                      "local-only channel stay here" if out["kept_local_sweeps"] else ""))
    typer.echo("  commit scopes/ and open a pull request: a scope changes like "
               "contributors.yaml does")


@app.command("log")
def log_cmd(scope: Optional[str] = typer.Option(None, "--scope"),
            by: Optional[str] = typer.Option(None, "--by",
                                             help="ada, ada/tdlr or /tdlr"),
            since: Optional[str] = typer.Option(None, "--since", help="YYYY-MM-DD"),
            json_out: bool = typer.Option(False, "--json"),
            db: Optional[str] = DB_OPTION) -> None:
    """Who contributed what: changesets and what became of them, decisions,
    sweeps and candidates, per contributor and agent (D47p)."""
    from ..core.contributors import Registry
    from ..core.log import build_log, render_log
    store, _ = _ctx(db)
    out = build_log(store, scope=scope, by=by, since=since,
                    registry=Registry.load(cfg.dataset_dir()))
    typer.echo(jsonlib.dumps(out, indent=2) if json_out else render_log(out))


gaps_app = typer.Typer(help="What is missing, stale or suspect across a set (D48).",
                       invoke_without_command=True)
app.add_typer(gaps_app, name="gaps")


def _gap_members(store, schema, scope, set_, type_name, ids):
    from ..core.gaps import members_of
    return members_of(store, schema, scope=scope or set_, type_name=type_name,
                      ids=[i.strip() for i in ids.split(",")] if ids else None)


@gaps_app.callback()
def gaps_cmd(ctx: typer.Context,
             scope: Optional[str] = typer.Option(None, "--scope"),
             set_: Optional[str] = typer.Option(None, "--set", help="a watchlist"),
             type_name: Optional[str] = typer.Option(None, "--type", help="every entity of a type"),
             ids: Optional[str] = typer.Option(None, "--ids", help="comma-separated"),
             rule: list[str] = typer.Option([], "--rule",
                                            help="e.g. expect, expect.range, stale"),
             prop: list[str] = typer.Option([], "--property"),
             include_dismissed: bool = typer.Option(False, "--include-dismissed"),
             detail: bool = typer.Option(False, "--detail",
                                         help="every finding, grouped by rule"),
             save: Optional[str] = typer.Option(
                 None, "--save", help="keep the entities listed as a watchlist"),
             json_out: bool = typer.Option(False, "--json"),
             db: Optional[str] = DB_OPTION) -> None:
    """Every gap across a scope, a watchlist or a type: counted per rule, ranked as a
    worklist, with what most peers have and one lacks (D48b)."""
    if ctx.invoked_subcommand:
        return
    from ..core.brief import watch_add
    from ..core.gaps import GapError, gap_report, render_report, report_ids
    store, schema = _ctx(db)
    try:
        label, members = _gap_members(store, schema, scope, set_, type_name, ids)
        report = gap_report(store, schema, members, label=label, rules=list(rule) or None,
                            props=list(prop) or None, include_dismissed=include_dismissed)
    except (GapError, ValueError, WriteError, KeyError) as exc:
        _die(str(exc))
    if save:
        listed = report_ids(report)
        if not listed:
            _die("nothing to save: the report lists no entities")
        watch_add(store, save, ids=listed)
    typer.echo(jsonlib.dumps(report, indent=2) if json_out
               else render_report(report, detail=detail)
               + (f"\nsaved {len(report_ids(report))} entities as watchlist {save!r} "
                  f"(`analects brief --set {save}`)" if save else ""))


@gaps_app.command("coverage")
def gaps_coverage_cmd(by: str = typer.Option(..., "--by", help="a property or an edge"),
                      scope: Optional[str] = typer.Option(None, "--scope"),
                      set_: Optional[str] = typer.Option(None, "--set"),
                      type_name: Optional[str] = typer.Option(None, "--type"),
                      props: Optional[str] = typer.Option(None, "--props"),
                      json_out: bool = typer.Option(False, "--json"),
                      db: Optional[str] = DB_OPTION) -> None:
    """A grid of groups against properties: how many hold each (D48b)."""
    from ..core.gaps import GapError, coverage, render_coverage
    store, schema = _ctx(db)
    try:
        label, members = _gap_members(store, schema, scope, set_, type_name, None)
        grid = coverage(store, schema, members, by, props=_props(props) or None, label=label)
    except (GapError, ValueError, KeyError) as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(grid, indent=2) if json_out else render_coverage(grid))


@gaps_app.command("dismiss")
def gaps_dismiss_cmd(entity: str = typer.Argument(...), rule: str = typer.Argument(...),
                     prop: Optional[str] = typer.Option(None, "--property"),
                     why: str = typer.Option(..., "--why"),
                     db: Optional[str] = DB_OPTION) -> None:
    """Say a finding does not apply here, and why. It comes back when the entity
    changes (D48c)."""
    from ..core.gaps import dismiss
    store, schema = _ctx(db)
    try:
        out = dismiss(store, schema, entity, rule, prop=prop, why=why)
    except (ValueError, WriteError) as exc:
        _die(str(exc))
    typer.echo(f"dismissed {rule}" + (f" ({prop})" if prop else "") + f" on {entity}: "
               f"hidden until it changes ({out['id']})")


@gaps_app.command("rules")
def gaps_rules_cmd(type_name: Optional[str] = typer.Option(None, "--type"),
                   json_out: bool = typer.Option(False, "--json"),
                   db: Optional[str] = DB_OPTION) -> None:
    """What each type expects, and what else is checked (D48)."""
    from ..core.gaps import render_rules, rules_of
    _, schema = _ctx(db)
    try:
        rows = rules_of(schema, type_name)
    except (ValueError, KeyError, PackError) as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(rows, indent=2) if json_out else render_rules(rows))


refresh_app = typer.Typer(help="Send a set's gaps out as research tasks, and record what "
                                "comes back as one batch of proposals (D49).",
                           no_args_is_help=True)
app.add_typer(refresh_app, name="refresh")


@refresh_app.command("brief")
def refresh_brief_cmd(scope: Optional[str] = typer.Option(None, "--scope"),
                      set_: Optional[str] = typer.Option(None, "--set"),
                      type_name: Optional[str] = typer.Option(None, "--type"),
                      ids: Optional[str] = typer.Option(None, "--ids", help="comma-separated"),
                      props: Optional[str] = typer.Option(None, "--props"),
                      rule: list[str] = typer.Option([], "--rule"),
                      limit: Optional[int] = typer.Option(None, "--limit",
                                                          help="at most this many tasks"),
                      split: int = typer.Option(1, "--split",
                                                help="deal the tasks into this many briefs"),
                      out: Optional[Path] = typer.Option(
                          None, "--out", help="write one brief per part into this directory"),
                      retry: bool = typer.Option(
                          False, "--retry", help="send tasks searched recently anyway"),
                      researcher: Optional[str] = typer.Option(None, "--researcher"),
                      claim: bool = typer.Option(
                          False, "--claim", help="take a lease on each task handed out"),
                      hours: Optional[float] = typer.Option(None, "--hours"),
                      json_out: bool = typer.Option(False, "--json"),
                      db: Optional[str] = DB_OPTION) -> None:
    """The research tasks a set's gaps make: what we hold, why it needs work, and
    the JSON to hand back (D49)."""
    from ..core.refresh import (RefreshError, refresh_brief, render_refresh,
                                render_refresh_brief)
    store, schema = _ctx(db)
    peer = _peer() if claim else None
    try:
        r = refresh_brief(store, schema, scope=scope or set_, type_name=type_name,
                          ids=[i.strip() for i in ids.split(",")] if ids else None,
                          props=_props(props) or None, rules=list(rule) or None,
                          limit=limit, split=split, retry=retry, researcher=researcher,
                          claim=claim and not peer, hours=hours)
    except (RefreshError, ValueError, WriteError, KeyError) as exc:
        _die(str(exc))
    if peer:
        # the claims are held by the peer, so two people never take one task (D51c)
        from ..core.refresh import keep_tasks
        tasks = [{"entity": t["entity"], "property": t["property"]}
                 for b in r["briefs"] for t in b["tasks"]]
        got = _peer_call(peer, "write", {"op": "task_claim", "results": {"tasks": tasks},
                                         "researcher": researcher, "hours": hours})
        r = keep_tasks(r, got["claimed"], got["refused"])
    if out:
        out.mkdir(parents=True, exist_ok=True)
        typer.echo(render_refresh(r))
        name = (scope or set_ or type_name or "entities").replace("/", "-")
        for n, brief in enumerate(r["briefs"], 1):
            path = out / f"refresh.{name}.{n}.{'json' if json_out else 'md'}"
            path.write_text(jsonlib.dumps(brief, indent=2) if json_out
                            else render_refresh_brief(brief))
            typer.echo(f"{path}")
        return
    if json_out:
        typer.echo(jsonlib.dumps(r, indent=2))
        return
    typer.echo(render_refresh(r))
    for brief in r["briefs"]:
        typer.echo("\n" + "\u2500" * 60 + "\n")
        typer.echo(render_refresh_brief(brief))


@refresh_app.command("record")
def refresh_record_cmd(results: Path = typer.Option(..., "--results", exists=True,
                                                    dir_okay=False),
                       json_out: bool = typer.Option(False, "--json"),
                       db: Optional[str] = DB_OPTION) -> None:
    """Record what a refresh researcher returned: documents through `analects check` into
    one changeset, and an outcome per task (D49)."""
    from ..core.refresh import RefreshError, refresh_record, render_refresh_record
    store, schema = _ctx(db)
    try:
        r = refresh_record(store, schema, jsonlib.loads(results.read_text()))
    except (RefreshError, ValueError, WriteError) as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(r, indent=2) if json_out else render_refresh_record(r))


@refresh_app.command("support-brief")
def support_brief_cmd(changeset: Optional[str] = typer.Option(None, "--changeset"),
                      from_: Optional[str] = FROM_OPTION,
                      include_not_supported: bool = typer.Option(
                          False, "--include-not-supported",
                          help="send what the rules found against, too"),
                      researcher: Optional[str] = typer.Option(None, "--researcher"),
                      json_out: bool = typer.Option(False, "--json"),
                      db: Optional[str] = DB_OPTION) -> None:
    """Proposals whose quote the rules could not read against the value, for a
    checker agent (D49b)."""
    from ..core.refresh import render_support_brief, support_brief
    store, schema = _ctx(db)
    try:
        b = support_brief(store, schema, changeset=changeset, from_=from_,
                          include_not_supported=include_not_supported, researcher=researcher)
    except (ValueError, WhoError) as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(b, indent=2) if json_out else render_support_brief(b))


@refresh_app.command("support-record")
def support_record_cmd(results: Path = typer.Option(..., "--results", exists=True,
                                                    dir_okay=False),
                       json_out: bool = typer.Option(False, "--json"),
                       db: Optional[str] = DB_OPTION) -> None:
    """Record a checker's judgements, beside the rules' (D49b). Nothing merges."""
    from ..core.refresh import RefreshError, render_support_record, support_record
    store, schema = _ctx(db)
    try:
        r = support_record(store, schema, jsonlib.loads(results.read_text()))
    except (RefreshError, ValueError) as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(r, indent=2) if json_out else render_support_record(r))


keys_app = typer.Typer(help="The key your bundles are signed with (D47g).")
app.add_typer(keys_app, name="keys")
contributor_app = typer.Typer(help="Who may contribute to a dataset (D47g).")
app.add_typer(contributor_app, name="contributor")


@keys_app.command("init")
def keys_init_cmd(path: Optional[str] = typer.Option(
                      None, "--path", help="default ~/.analects/signing_key")) -> None:
    """Make a signing key (ed25519, kept apart from git), and use it for exports."""
    import yaml
    from ..core.contributors import ContributorError, keys_init
    try:
        k = keys_init(Path(path) if path else None, comment=f"analects {whoami().handle}")
    except ContributorError as exc:
        _die(str(exc))
    conf = cfg.config_path()
    data = (yaml.safe_load(conf.read_text()) or {}) if conf.exists() else {}
    data["signing_key"] = k["private"]
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(yaml.safe_dump(data, sort_keys=False))
    typer.echo(("made " if k["created"] else "using ") + k["private"])
    typer.echo(f"public key (for contributors.yaml):\n{k['public']}")


@contributor_app.command("add")
def contributor_add_cmd(handle: str = typer.Argument(...),
                        role: str = typer.Option(..., "--role", help="maintainer | researcher"),
                        key: str = typer.Option(..., "--key", help="a .pub file or key line"),
                        dataset: Optional[str] = DATASET_OPTION) -> None:
    """List a person in the dataset's contributors.yaml."""
    from ..core.bundles import BundleError, _dataset
    from ..core.contributors import ContributorError, contributor_add
    try:
        c = contributor_add(_dataset(_ds(dataset)), handle, role, key)
    except (ContributorError, BundleError) as exc:
        _die(str(exc))
    typer.echo(f"{c['handle']}: {c['role']}, {len(c['keys'])} key(s)")


@contributor_app.command("agent")
def contributor_agent_cmd(spec: str = typer.Argument(..., help="handle/agent"),
                          scope: list[str] = typer.Option(None, "--scope",
                                                          help="a scope it may work in; * for any"),
                          pause: bool = typer.Option(False, "--pause"),
                          resume: bool = typer.Option(False, "--resume"),
                          dataset: Optional[str] = DATASET_OPTION) -> None:
    """List an agent under a person, with where it may work; pause or resume it."""
    from ..core.bundles import BundleError, _dataset
    from ..core.contributors import ContributorError, agent_set
    try:
        a = agent_set(_dataset(_ds(dataset)), spec, scopes=list(scope or []),
                      paused=True if pause else (False if resume else None))
    except (ContributorError, BundleError) as exc:
        _die(str(exc))
    typer.echo(f"{a['agent']}: scopes {', '.join(a['scopes']) or 'none'}"
               + ("  (paused)" if a.get("paused") else ""))


@app.command("keep-local")
def keep_local_cmd(ids: list[str] = typer.Argument(..., help="rows to keep in this graph"),
                   why: str = typer.Option(..., "--why", help="why they may not leave"),
                   db: Optional[str] = DB_OPTION) -> None:
    """Never write these rows — or anything depending on them — to a dataset (D47f)."""
    from ..core.bundles import BundleError, keep_local
    store, _ = _ctx(db)
    try:
        r = keep_local(store, list(ids), why)
    except BundleError as exc:
        _die(str(exc))
    typer.echo(f"kept local: {', '.join(k['id'] for k in r['kept'])}"
               + (f" (and {len(r['with_dependents'])} row(s) that depend on them)"
                  if r["with_dependents"] else ""))


@app.command("rebuild")
def rebuild_cmd(dataset: str = typer.Argument(..., help="the dataset to rebuild from"),
                into: str = typer.Option(..., "--into", help="the new graph file"),
                force: bool = typer.Option(False, "--force",
                                           help="move an existing file to .bak first"),
                json_out: bool = typer.Option(False, "--json")) -> None:
    """Build a new graph from a dataset. It never writes over a graph unless told to."""
    from ..core.bundles import BundleError, rebuild, render_rebuild
    try:
        result = rebuild(Path(dataset), Path(into), cfg.dataset_schema(dataset),
                         force=force)
    except (BundleError, PackError) as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(result, indent=2) if json_out else render_rebuild(result))


# -------------------------------------------------------------------- mcp


@app.command("mcp")
def mcp_cmd() -> None:
    """Run the MCP server on stdio (read / check / write / review)."""
    from ..mcp.server import build_server
    try:
        server = build_server()          # imports the SDK lazily
    except ImportError:
        _die("the MCP SDK is not installed. Run `uv sync` first.")
    server.run()


@app.command("serve")
def serve_cmd(config: Optional[Path] = typer.Option(
        None, "--config", dir_okay=False,
        help="default analects-serve.yaml, else an old kg-serve.yaml (D69)")) -> None:
    """Run a hosted peer: the MCP tools over HTTP, for people who sign in with GitHub
    and are listed in the dataset's contributors.yaml (D51)."""
    from ..serve.app import serve
    from ..serve.config import ServeError
    if config is None:
        config = next((p for p in (Path("analects-serve.yaml"), Path("kg-serve.yaml"))
                       if p.is_file()), Path("analects-serve.yaml"))
    if not config.is_file():
        _die(f"no settings file at {config}")
    try:
        serve(config)
    except ServeError as exc:
        _die(str(exc))


peer_app = typer.Typer(help="The hosted peer your dataset names (D51c).",
                       no_args_is_help=True)
app.add_typer(peer_app, name="peer")


def _peer_or_die(url: Optional[str]):
    from ..serve.client import PeerClient, peer_url
    url = url or peer_url(cfg.dataset_dir())
    if not url:
        _die("the dataset names no peer (`peer:` in dataset.yaml); pass --url")
    return PeerClient(url)


@peer_app.command("login")
def peer_login_cmd(url: Optional[str] = typer.Option(None, "--url")) -> None:
    """Sign in to the peer with GitHub, in your browser."""
    from ..serve.client import PeerError
    client = _peer_or_die(url)
    typer.echo(f"signing in to {client.url} — a browser window opens")
    try:
        me = client.login()
    except (PeerError, OSError) as exc:
        _die(str(exc))
    typer.echo(f"signed in as {me.get('as')}")


@peer_app.command("status")
def peer_status_cmd(url: Optional[str] = typer.Option(None, "--url")) -> None:
    """Who the peer knows you as."""
    client = _peer_or_die(url)
    me = _peer_call(client, "read", {"op": "whoami"})
    typer.echo(f"{client.url}: signed in as {me.get('as')}")


@peer_app.command("logout")
def peer_logout_cmd(url: Optional[str] = typer.Option(None, "--url")) -> None:
    """Forget the sign-in, and tell the peer to revoke it."""
    client = _peer_or_die(url)
    typer.echo("signed out" if client.logout() else "not signed in")


# ------------------------------------------------------------------ usage

usage_app = typer.Typer(help="What a research run used, as whoever ran it says (D60).")
app.add_typer(usage_app, name="usage")


@usage_app.command("read")
def usage_read_cmd(reader: str = typer.Argument(..., help="claude-code | gemini-cli | api"),
                   files: list[Path] = typer.Argument(..., help="the tool's log file(s)"),
                   since: Optional[str] = typer.Option(None, "--since",
                                                       help="from this time (ISO)"),
                   until: Optional[str] = typer.Option(None, "--until",
                                                       help="before this time (ISO)")) -> None:
    """Read what a run used out of a tool's own log, as the disclosure `analects usage add`
    takes. Counts only. Check it before recording it."""
    from ..core.usage_readers import as_disclosure, read_usage
    try:
        entries = read_usage(reader, files, since=since, until=until)
    except WriteError as exc:
        _die(str(exc))
    if not entries:
        _die("no model call in that log" + (" in that window" if since or until else ""))
    typer.echo(as_disclosure(entries))


@usage_app.command("add")
def usage_add_cmd(scope: str = typer.Argument(...),
                  usage: Optional[Path] = typer.Option(
                      None, "--usage", exists=True, dir_okay=False,
                      help="the disclosure: JSON, one entry per model (see `analects usage read`)"),
                  read: Optional[str] = typer.Option(
                      None, "--read", help="or read it from a tool's log: claude-code | "
                      "gemini-cli | api"),
                  files: Optional[list[Path]] = typer.Option(None, "--file",
                                                            help="the log, with --read"),
                  since: Optional[str] = typer.Option(None, "--since"),
                  until: Optional[str] = typer.Option(None, "--until"),
                  sweep: Optional[str] = typer.Option(None, "--sweep",
                                                      help="the run it describes"),
                  changeset: Optional[str] = typer.Option(
                      None, "--changeset", help="or the work it paid for"),
                  label: Optional[str] = typer.Option(None, "--label",
                                                      help="what the run was, in a few words"),
                  part: Optional[str] = typer.Option(
                      None, "--part", help="research (default), or tooling: a session "
                      "mostly spent building the tool, shown apart"),
                  json_out: bool = typer.Option(False, "--json"),
                  db: Optional[str] = DB_OPTION) -> None:
    """Disclose what a run used, after it was recorded: counts and how they are
    known, "not known" included. It travels with the dataset like a sweep (D60)."""
    store, schema = _ctx(db)
    from ..core.usage import render_usage_added, usage_add
    if bool(usage) == bool(read):
        _die("give the disclosure with --usage, or read it with --read and --file")
    try:
        if read:
            if not files:
                _die("--read takes the log: --file <path>")
            from ..core.usage_readers import read_usage
            entries = read_usage(read, files, since=since, until=until)
        else:
            entries = jsonlib.loads(usage.read_text())
        if part:
            entries = [{**e, "part": part} for e in
                       (entries if isinstance(entries, list) else [entries])]
        out = usage_add(store, schema, scope, entries, sweep=sweep, changeset=changeset,
                        label=label)
    except (ValueError, WriteError) as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(out, indent=2) if json_out else render_usage_added(out))


@app.command("footprint")
def footprint_cmd(scope: str = typer.Argument(...),
                  zone: Optional[str] = typer.Option(
                      None, "--zone", help="count every run on this grid (GBR, SWE, WOR …) "
                      "instead of its provider's"),
                  json_out: bool = typer.Option(False, "--json"),
                  db: Optional[str] = DB_OPTION) -> None:
    """What making a scope's data cost: energy, CO2e and water, as ranges, from
    what each run disclosed. Estimated on every read, never stored (D60)."""
    store, schema = _ctx(db)
    from ..core.footprint import footprint, render_footprint
    from ..core.scopes import scope_get
    try:
        scope_get(store, schema, scope)
        fp = footprint(store, scope, zone=zone)
    except (ValueError, WriteError) as exc:
        _die(str(exc))
    typer.echo(jsonlib.dumps(fp, indent=2, default=str) if json_out else render_footprint(fp))


# ------------------------------------------------------------------- help


@app.command("help")
def _agent_command(name: str, args: list[str] | None) -> dict[str, Any]:
    """One command in `help --agent`: its arguments as written for an agent, and
    every option the command takes, read from the CLI (D71)."""
    cmd: Any = typer.main.get_command(app)
    for word in name.split()[1:]:
        cmd = cmd.commands[word]
    options = [next(o for o in p.opts if o.startswith("--")) for p in cmd.params
               if p.param_type_name == "option" and not getattr(p, "hidden", False)
               and any(o.startswith("--") for o in p.opts)]
    entry: dict[str, Any] = {"args": args} if args else {}
    if options:
        entry["options"] = options
    return entry


@app.command("help")
def help_cmd(agent: bool = typer.Option(False, "--agent",
                                        help="print the live command surface as JSON")) -> None:
    """Print the command surface an agent can rely on (D28)."""
    if not agent:
        typer.echo(app.info.help)
        return
    surface: dict[str, Any] = {
        "slice": 40,
        "global_options": ["--as", "--mode"],
        "commands": {name: _agent_command(name, args) for name, args in {
            # each command and its positional arguments; its options are read
            # from the CLI itself, so none can be left out (D71)
            "analects init": None,
            "analects whoami": None,
            "analects changeset start": None,
            "analects changeset list": None,
            "analects dataset init": ["dir"],
            "analects dataset show": None,
            "analects bundle export": None,
            "analects bundle list": None,
            "analects bundle show": ["bundle"],
            "analects rebuild": ["dataset"],
            "analects keep-local": ["ids"],
            "analects bundle verify": ["ids?"],
            "analects pull": None,
            "analects keys init": None,
            "analects contributor add": ["handle"],
            "analects contributor agent": ["handle/agent"],
            "analects schema show": ["type?"],
            "analects schema test": None,
            "analects schema new": ["pack"],
            "analects add event": None,
            "analects add entity": ["type"],
            "analects add relation": ["subject", "object"],
            "analects add claim": ["entity", "property=value"],
            "analects get": ["entity"],
            "analects history": ["entity", "property"],
            "analects audit": None,
            "analects trace": ["entity"],
            "analects scope add": ["name"],
            "analects scope show": ["name"],
            "analects scope list": None,
            "analects scope rm": ["name"],
            "analects scope channel add": ["scope", "name"],
            "analects scope channel from-pack": ["scope"],
            "analects scope channel rm": ["scope", "name"],
            "analects sweep plan": ["scope"],
            "analects sweep brief": ["scope"],
            "analects sweep record": ["scope"],
            "analects sweep import-list": ["scope"],
            "analects usage read": ["reader", "files"],
            "analects usage add": ["scope"],
            "analects footprint": ["scope"],
            "analects sweep claim": ["scope", "channel"],
            "analects sweep release": ["scope", "channel"],
            "analects scope share": ["scope"],
            "analects log": None,
            "analects gaps": None,
            "analects gaps coverage": None,
            "analects gaps dismiss": ["entity", "rule"],
            "analects gaps rules": None,
            "analects refresh brief": None,
            "analects refresh record": None,
            "analects refresh support-brief": None,
            "analects refresh support-record": None,
            "analects revert": ["target"],
            "analects candidate list": ["scope"],
            "analects candidate resolve": ["candidate", "disposition"],
            "analects coverage add": ["scope", "count"],
            "analects path": ["from", "to"],
            "analects brief": ["entity?"],
            "analects query": None,
            "analects query list": None,
            "analects query run": ["name"],
            "analects query save": ["name"],
            "analects query rm": ["name"],
            "analects sql": ["sql?"],
            "analects related": ["entity"],
            "analects views export": ["dest"],
            "analects views browse": None,
            "analects serve": None,
            "analects peer login": None,
            "analects peer status": None,
            "analects peer logout": None,
            "analects watch add": ["name"],
            "analects watch list": None,
            "analects watch rm": ["name"],
            "analects truth": ["entity"],
            "analects defer": ["text | resolve <id> | drop <id>"],
            "analects ask": ["entity", "question"],
            "analects find": ["text"],
            "analects read": ["url"],
            "analects dupes": None,
            "analects merge-entities": ["a (merged away)", "b (kept)"],
            "analects unmerge": ["dc_id"],
            "analects not-same": ["a", "b"],
            "analects answer": ["question id"],
            "analects check": ["document"],
            "analects write": None,
            "analects import": ["importer?", "file|dir?"],
            "analects review": None,
            "analects merge": ["ids?"],
            "analects reject": ["id?"],
            "analects help": None,
            "analects mcp": None,
        }.items()},
        "claim_kinds": ["stated", "projection", "derived", "rumoured"],
        "not_yet_built": [],
    }
    typer.echo(jsonlib.dumps(surface, indent=2))


def main() -> None:                     # pragma: no cover - entry point
    try:
        app()
    except BrokenPipeError:
        sys.exit(0)


if __name__ == "__main__":              # pragma: no cover
    main()
