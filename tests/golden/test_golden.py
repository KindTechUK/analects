"""Golden sessions: replay a recorded op script, diff the rendered output.

This is the primary regression check (D26). A session script runs through the MCP
handlers — the same core the CLI calls — so a golden session proves both surfaces.

Re-approve a deliberate change with:  UPDATE_GOLDEN=1 uv run pytest tests/golden
"""

from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path

import pytest

from analects.core.brief import (build_brief, build_set_brief, render_brief,
                           render_set_brief, watch_members)
from analects.core.claims import history
from analects.core.notes import open_deferred
from analects.core.resolve import dupes, find, render_dupes, render_find
from analects.core.config import load_config
from analects.core.read import get_entity, render_entity, render_history
from analects.core.trace import render_trace, trace
from analects.core.store import open_store
from analects.core.values import as_label
from analects.core.writes import resolve_ref
from analects.core import config as cfg
from analects.mcp import server as mcp
from analects.packs.loader import load_schema

from ..conftest import scrub_ids

REF_RE = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*")
GOLDEN_DIR = Path(__file__).parent
SESSIONS = sorted(GOLDEN_DIR.glob("*.json"))


def _name_of(db: Path, entity_id: str) -> str:
    from analects.core.relations import entity_label
    store = open_store(db)
    try:
        return entity_label(store, entity_id)
    finally:
        store.close()


def run_session(session: dict, db_path: Path) -> str:
    refs: dict[str, str] = {}
    # A document is inline text, or {"file": "sources/..."} — a captured real
    # source replayed byte for byte, so the quote check runs against the real
    # text (D29).
    docs = {name: (GOLDEN_DIR / doc["file"]).read_text() if isinstance(doc, dict) else doc
            for name, doc in session.get("documents", {}).items()}
    transcript: list[str] = []

    def deref(value):
        """`$name` is a reference; `$3.4bn` is money.

        A reference name is an identifier (letter or underscore first), which is
        what keeps the placeholder syntax from swallowing data. The same rule
        applies to `write --ops` in slice 5.
        """
        if isinstance(value, list):
            return [deref(v) for v in value]
        if isinstance(value, dict):
            return {k: deref(v) for k, v in value.items()}
        if isinstance(value, str) and REF_RE.fullmatch(value):
            name = value[1:]
            if name not in refs:
                raise AssertionError(f"unknown reference {value!r}")
            return refs[name]
        return value

    people: dict[str, dict] = {}
    peers: dict[str, str] = {}

    def deep(value):
        """`$name` anywhere in a nested op, for names this session has bound."""
        if isinstance(value, dict):
            return {k: deep(v) for k, v in value.items()}
        if isinstance(value, list):
            return [deep(v) for v in value]
        if isinstance(value, str) and REF_RE.fullmatch(value) and value[1:] in refs:
            return refs[value[1:]]
        return value

    def contribution_ops(op) -> bool:
        """Slice 23: people, their pull requests, and the maintainer's side (D47g-k)."""
        import shutil
        import yaml
        from analects.core.bundles import (_manifests, dataset_init, export, pull, render_export,
                                     render_pull)
        from analects.core.contributors import agent_set, contributor_add, keys_init
        from analects.core.ops import run_ops as apply_batch
        from analects.core.store import open_store as _open
        from analects.core.verify import render_verify, verify
        from analects.core.who import whoami
        from analects.core.writes import merge as merge_rows
        schema = load_schema(cfg.packs_dir())
        dataset = db_path.parent / "dataset"
        main_cfg = Path(os.environ["ANALECTS_CONFIG"])
        if op["op"] == "contributors":
            if not dataset.exists():
                dataset_init(dataset, schema, load_config())
            keys = db_path.parent / "keys"
            for handle, role in op["people"].items():
                k = keys_init(keys / handle, comment=handle)
                conf = db_path.parent / f"{handle}.yaml"
                conf.write_text(yaml.safe_dump({"signing_key": k["private"],
                                                "write_policy": "auto"}))
                people[handle] = {"key": k, "config": conf, "role": role}
                if role != "unlisted":
                    contributor_add(dataset, handle, role, k["public"])
            for spec, scopes in (op.get("agents") or {}).items():
                agent_set(dataset, spec, scopes=scopes)
            doc = yaml.safe_load((dataset / "contributors.yaml").read_text())
            doc["probation_rows"] = op.get("probation_rows", 25)
            (dataset / "contributors.yaml").write_text(yaml.safe_dump(doc))
            me = os.environ["ANALECTS_AS"].split("/")[0]
            mine = yaml.safe_load(main_cfg.read_text()) or {}
            mine.update({"signing_key": people[me]["key"]["private"],
                         "dataset": str(dataset)})
            main_cfg.write_text(yaml.safe_dump(mine))
            transcript.append("contributors: " + ", ".join(
                f"{h} ({p['role']})" for h, p in people.items())
                + "".join(f"; agent {a} in {', '.join(s)}"
                          for a, s in (op.get("agents") or {}).items()))
            return True
        if op["op"] == "snapshot":
            # the dataset as it stood: two people who both start from here have
            # not seen each other's work (independent pull requests)
            shutil.copytree(dataset, db_path.parent / f"snap-{op['name']}")
            return True
        if op["op"] == "contribute":
            person = op["person"]
            spec = op.get("as", person)
            pr = db_path.parent / f"pr-{len(list(db_path.parent.glob('pr-*')))}"
            base = db_path.parent / f"snap-{op['from']}" if op.get("from") else dataset
            shutil.copytree(base, pr)
            os.environ["ANALECTS_CONFIG"] = str(people[person]["config"])
            mine = db_path.parent / f"{person}.db"
            try:
                store = _open(mine)
                pull(store, schema, pr, git=False)
                before = {m["id"] for _, m in _manifests(pr)}
                store.close()
                if op.get("calls"):
                    # slice 24: what they do in their own graph, through the same
                    # tools as anyone — claim a channel, record a sweep (D47n)
                    transcript.append(f"{spec}, in their own graph:")
                    run_ops(op["calls"], db=mine, acting=spec)
                store = _open(mine)
                store.who = whoami(spec)
                if op.get("intent") or op.get("scope"):
                    store.start_changeset(op.get("intent"), op.get("scope"))
                batch = []
                for item in deep(op.get("ops") or []):
                    item = dict(item)
                    if "document" in item:
                        item["text"] = docs[item.pop("document")]
                    batch.append(item)
                if batch:
                    result = apply_batch(store, schema, batch)
                    refs.update({k.lstrip("$"): v for k, v in result.refs.items()})
                if op.get("merge_own"):
                    merge_rows(store, all_=True, schema=schema, policy="auto", actor="user")
                export(store, schema, pr)
                store.close()
            finally:
                os.environ["ANALECTS_CONFIG"] = str(main_cfg)
            new = [m["id"] for _, m in _manifests(pr) if m["id"] not in before]
            check = verify(pr, schema, ids=new)
            transcript.append(f"pull request by {spec}"
                              + (f" — “{op['intent']}”" if op.get("intent") else "") + ":")
            transcript.append("  CI: " + render_verify(check).replace("\n", "\n  "))
            if check["ok"]:
                for d, m in _manifests(pr):
                    if m["id"] in new:
                        shutil.copytree(d, dataset / d.relative_to(pr))
                for f in (pr / "captures").glob("*"):
                    if not (dataset / "captures" / f.name).exists():
                        shutil.copy(f, dataset / "captures" / f.name)
                transcript.append("  merged into the dataset")
            else:
                transcript.append("  not merged: CI failed")
            return True
        if op["op"] == "pull":
            store = _open(db_path)
            transcript.append("pull:")
            transcript.append(render_pull(pull(store, schema, dataset, git=False,
                                               stage_dupes=op.get("stage", False))))
            store.close()
            return True
        if op["op"] == "peer":
            # slice 28: a hosted peer, listed in the dataset, signing people in
            # through GitHub; later ops say who is signed in (D51)
            from analects.mcp import server as mcp_server
            doc = yaml.safe_load((dataset / "contributors.yaml").read_text())
            k = keys_init(db_path.parent / "keys" / "peer", comment="peer")
            doc["peers"] = {op["name"]: {"key": k["public"], "url": "https://peer.example"}}
            for handle, login in (op.get("github") or {}).items():
                doc["contributors"][handle]["github"] = login
            (dataset / "contributors.yaml").write_text(yaml.safe_dump(doc))
            peers.update(name=op["name"], key=k["private"])
            mcp_server.HOSTED = mcp_server.Hosted(graph=db_path, dataset=dataset)
            transcript.append(f"peer {op['name']}: listed in the dataset, people sign in "
                              "with GitHub — " + ", ".join(
                                  f"{h} as {g}" for h, g in (op.get('github') or {}).items()))
            return True
        if op["op"] == "peer_publish":
            # what the peer sends, per person, signed for them; CI verifies (D51d)
            store = _open(db_path)
            owners = sorted({r[0] for r in store.db.execute(
                "SELECT DISTINCT contributor FROM changesets WHERE contributor IS NOT NULL")})
            transcript.append(f"the peer {peers['name']} publishes:")
            for owner in owners + owners:           # decisions on others' work follow it
                r = export(store, schema, dataset, owner=owner,
                           peer={"name": peers["name"], "key": peers["key"], "via": "github"})
                if r["written"]:
                    transcript.append(f"  for {owner}: " + ", ".join(
                        f"{w['kind']} ({w['rows']} rows, {w['reviews']} reviews)"
                        for w in r["written"]))
            store.close()
            transcript.append("  CI: " + render_verify(verify(dataset, schema)).replace(
                "\n", "\n  "))
            return True
        if op["op"] == "publish":
            store = _open(db_path)
            transcript.append("publish (export, signed):")
            transcript.append(render_export(export(store, schema, dataset)))
            store.close()
            transcript.append("  CI: " + render_verify(verify(dataset, schema)).replace(
                "\n", "\n  "))
            return True
        return False

    def pick(spec):
        """The one staged claim on an entity's property (and value, if given)."""
        store = open_store(db_path)
        rows = store.query("SELECT * FROM claims WHERE entity_id=? AND property=? "
                           "AND status='staged'", (deref(spec["entity"]), spec["property"]))
        if "value" in spec:
            rows = [r for r in rows if json.loads(r.value).get("raw") == spec["value"]]
        store.close()
        assert len(rows) == 1, f"{spec} names {len(rows)} staged claims"
        return rows[0].id

    def run_ops(ops, db=None, acting=None):
        """`db` and `acting`: another person's graph, and who they are (slice 24)."""
        graph = db or db_path
        for op in ops:
            if db is None and "tool" not in op and contribution_ops(op):
                continue
            if op["op"] == "roundtrip":
                # D47c: write the graph out as bundles, rebuild it into a new file,
                # and carry on from the REBUILT graph — every later read is of it
                import shutil
                from analects.core.bundles import dataset_init, export, rebuild, render_export
                from analects.core.store import open_store as _open
                schema = load_schema(cfg.packs_dir())
                dataset = db_path.parent / "dataset"
                if not dataset.exists():
                    dataset_init(dataset, schema, load_config())
                store = _open(db_path)
                transcript.append("bundle export:")
                transcript.append(render_export(export(store, schema, dataset)))
                store.close()
                rebuilt = db_path.parent / "rebuilt.db"
                rebuilt.unlink(missing_ok=True)
                r = rebuild(dataset, rebuilt, schema)
                transcript.append(f"rebuilt from {r['bundles']} bundle(s): "
                                  f"{r['captures']['held']} reading(s) held, "
                                  f"{r['captures']['withheld']} not shared")
                shutil.copyfile(rebuilt, db_path)
                continue
            if op.get("tool") == "show":
                # a read in the middle of the work, where the story needs one
                run_reads([{k: v for k, v in op.items() if k != "tool"}], on)
                continue
            if op["op"] in ("support_record", "decide"):
                # a staged proposal is named by what it says, since its id is minted
                # during the run: {"entity": "$x", "property": "status"}
                for item in (op.get("results") or {}).get("judgements") or op.get("decisions") or []:
                    for key in ("target", "id"):
                        if isinstance(item.get(key), dict):
                            item[key] = pick(item[key])
            if op["op"] == "staged_check":
                from analects.core.ops import run_ops as apply_batch
                from analects.core.store import open_store as _open
                from analects.packs.loader import load_schema as _schema
                store = _open(db_path)
                result = apply_batch(store, _schema(cfg.packs_dir()),
                                     refs[op["from_check"]])
                transcript.append("write --ops: "
                                  + ", ".join(f"{n} {k}"
                                              for k, n in result.counts().items()))
                store.close()
                continue
            if op["op"] == "import":
                # a captured dataset, replayed from the repo with its date
                # pinned, so the forecast rows stay forecasts (D31e)
                result = mcp.handle_write(
                    "import", db=str(db_path), name=op["name"],
                    path=str(GOLDEN_DIR / op["path"]), limit=op.get("limit"),
                    published_at=op["published_at"], merge=op.get("merge", True),
                    accept_new=op.get("accept_new"))
                assert result.get("ok"), result
                transcript.append(
                    f"import {op['name']}: "
                    + "  ".join(f"{k} {v}" for k, v in result["counts"].items()))
                for text, n in sorted(result["warnings"].items()):
                    transcript.append(f"  {n} x warning: {text}")
                if result.get("reused"):
                    transcript.append(f"  {result['reused']} page(s) read recently, not read again")
                for placed in result.get("derived") or []:
                    # who is behind each company (D61), who represents each site
                    # (D62), what was not read: the line the CLI prints
                    from analects.core.importers import report_line
                    line = report_line(placed)
                    if line:
                        transcript.append(line)
                        continue
                    where = (f"at {placed['coordinates']}" if "coordinates" in placed
                             else f"{placed['property']}={placed['value']}")
                    transcript.append(f"  placed {_name_of(db_path, placed['entity'])} "
                                      f"{where} ({placed['method']})")
                held: dict[tuple, list[str]] = {}
                for record in result["records"]:
                    if record["outcome"] in ("deferred", "skipped"):
                        held.setdefault((record["outcome"], record.get("detail", "")),
                                        []).append(record["subject"])
                for (outcome, detail), subjects in held.items():
                    who = (subjects[0] if len(subjects) == 1
                           else f"{len(subjects)} records ({subjects[0]} … "
                                f"{subjects[-1]})")
                    transcript.append(f"  {outcome}: {who} — {detail}")
                continue
            kwargs = {k: deref(v) for k, v in op.items()
                      if k not in {"tool", "op", "as", "comment", "op_comment", "document",
                                   "expect_error", "expect_reused", "fields",
                                   "edges"}}
            if "fields" in op:
                kwargs["fields"] = op["fields"]
            if "edges" in op:
                kwargs["edges"] = {k: deref(v) for k, v in op["edges"].items()}
            if "document" in op:
                kwargs["text"] = docs[op["document"]]
            if op["op"] == "candidate_resolve" and "candidate" in kwargs:
                # a candidate is named in the script; its id is minted at run time
                s_ = open_store(graph)
                try:
                    kwargs["id"] = s_.query("SELECT id FROM candidates WHERE name=?",
                                            (kwargs.pop("candidate"),))[0].id
                finally:
                    s_.close()
            kwargs["db"] = str(graph)
            if acting and "who" not in kwargs:
                kwargs["who"] = acting

            if op["op"] in ("sweep_record", "refresh_record"):
                # a document in a sweep result names a fixture, like any other op
                for doc in (kwargs.get("results") or {}).get("documents") or []:
                    if "document" in doc:
                        doc["text"] = docs[doc.pop("document")]
                # and so may the report itself
                if "report_document" in (kwargs.get("results") or {}):
                    kwargs["results"]["report"] = docs[kwargs["results"].pop("report_document")]
            handler = {"read": mcp.handle_read, "write": mcp.handle_write,
                       "review": mcp.handle_review, "check": mcp.handle_check}[op["tool"]]
            if op.get("signed_in"):
                # slice 28: through the hosted peer, as whoever signed in (D51b)
                from types import SimpleNamespace
                kwargs.pop("signed_in", None)
                if "db" in kwargs and not op.get("db"):
                    kwargs.pop("db")
                result = mcp._dispatch(op["tool"], handler, op["op"],
                                       _token=SimpleNamespace(subject=op["signed_in"],
                                                              client_id=f"client-{op['signed_in']}"),
                                       **kwargs)
            else:
                result = handler(op["op"], **kwargs)
            if op["tool"] == "review" and op["op"] == "list":
                store = open_store(db_path)
                schema = load_schema(cfg.packs_dir())
                from analects.core.review import build_review, render_review
                target = store.changesets_from(op["staged_by"]) \
                    if op.get("staged_by") else None
                transcript.append("review" + (f" --from {op['staged_by']}"
                                              if op.get("staged_by") else "") + ":")
                reviews = build_review(store, schema, target)
                if op.get("flag"):           # what `analects review` itself runs (D33c)
                    from analects.core.review import flag_duplicates
                    for r in reviews:
                        flag_duplicates(store, schema, r)
                transcript.append(render_review(store, reviews))
                store.close()
                continue

            if op.get("expect_error"):
                assert not result["ok"], f"expected a refusal: {op}"
                assert op["expect_error"] in result["error"], result["error"]
                who = f"{op['signed_in']}, signed in to the peer: " if op.get("signed_in") else ""
                transcript.append(f"refused: {who}{op['op']} — {result['error']}")
                continue

            assert result.get("ok"), f"{op} -> {result}"
            if op.get("signed_in"):
                # ops that write their own transcript line below say it once
                own = op["op"] in ("refresh_record", "support_record", "revert", "decide",
                                   "sweep_claim", "sweep_release", "gap_dismiss",
                                   "query_save", "merge", "confirm_match", "reject")
                said = [] if own else (result.get("text") or "").strip().splitlines()
                detail = " — " + said[0] if said else ""
                transcript.append(f"{op['signed_in']}, signed in to the peer: "
                                  f"{op['tool']} {op['op']}{detail}")
                for line in said[1:op.get("lines", 1)]:
                    transcript.append(f"  {line}")
            if op.get("expect_reused"):
                assert result.get("reused"), f"expected event reuse: {op}"
                transcript.append("reused: event")
            if "as" in op:
                refs[op["as"]] = result.get("id") or result.get("decision") \
                    or result.get("changeset")
            for warning in result.get("warnings", []):
                transcript.append(f"warning: {warning}")
            if op["op"] in ("merge", "confirm_match"):
                counts = ", ".join(f"{n} {t}" for t, n in sorted(result["merged"].items()))
                transcript.append(f"merged: {counts}")
            if op["op"] == "channels_from_pack":
                transcript.append("channels from the pack: "
                                  + ", ".join(result["added"]))
                for skip in result.get("skipped") or []:
                    transcript.append(f"  skipped {skip['channel']}: {skip['why']}")
            if op["op"] == "sweep_record":
                transcript.append("sweep: checked " + ", ".join(result["checked"]))
                for c in result.get("candidates") or []:
                    detail = c.get("rule") or c.get("entity_id") or ""
                    transcript.append(f"  candidate {c['name']}: {c['disposition']}"
                                      + (f" — {detail}" if detail else "")
                                      + ("  (seen before)" if c.get("seen_before") else ""))
                for d in result.get("documents") or []:
                    if d.get("error"):
                        transcript.append(f"  document {d['url']}: error — {d['error']}")
                        continue
                    if d.get("nothing_recorded"):
                        transcript.append(f"  document {d['url']}: read, nothing to record")
                        continue
                    staged = ", ".join(f"{n} {t}" for t, n in sorted(
                        (d.get("staged") or {}).items()))
                    transcript.append(f"  document {d['url']}: "
                                      + ("fetched, " if d.get("fetched") else "")
                                      + (f"staged {staged}" if staged else "nothing staged"))
                    for r in d.get("refused") or []:
                        transcript.append(f"    refused {r['mention']}: {r['why']}")
                # what a research run leaves for the next one (D55)
                if result.get("new_channels"):
                    transcript.append("  new channel(s): " + ", ".join(result["new_channels"]))
                if result.get("outcomes"):
                    transcript.append("  searches: " + ", ".join(
                        f"{n} {k.replace('_', ' ')}" for k, n in sorted(result["outcomes"].items())))
                for lead in result.get("leads") or []:
                    transcript.append(f"  lead kept: {lead['text']}")
                for lesson in result.get("lessons") or []:
                    transcript.append(f"  learnt about {lesson['channel']} ({lesson['kind']}): "
                                      f"{lesson['text']}")
                for placed in result.get("located") or []:
                    transcript.append(f"  placed {_name_of(db_path, placed['entity'])} at "
                                      f"{placed['coordinates']} ({placed['method']})")
                if result.get("usage"):
                    transcript.append(f"  what the run used: disclosed for {result['usage']} "
                                      "model(s)")
                if result.get("report"):
                    transcript.append("  report kept with the sweep")
                if result.get("report_account"):
                    from analects.core.report import render_account
                    transcript.append("  " + render_account(result["report_account"]))
                    for left in result["report_account"]["left_over"]:
                        transcript.append(f"    left over, kept as a lead: {left['url']}")
            if op["op"] == "sweep_record":
                if result.get("released"):
                    transcript.append("  gave back the claim on "
                                      + ", ".join(result["released"]))
                for w in result.get("warnings") or []:
                    transcript.append(f"  ! {w}")
            if op["op"] == "candidate_resolve":
                c = result["candidate"]
                transcript.append(f"candidate {c['name']}: {c['disposition']}"
                                  + (f" — {c.get('rule') or c.get('why')}"
                                     if c.get("rule") or c.get("why") else ""))
            if op["op"] in ("sweep_claim", "sweep_release"):
                lease = result["lease"]
                verb = ("released" if op["op"] == "sweep_release"
                        else "renewed" if lease.get("renewed") else "claimed")
                transcript.append(f"{verb} {lease['scope']}/{lease['channel']} for "
                                  f"{lease['by']} until {lease['until'][11:16]}")
            if op["op"] == "gap_dismiss":
                transcript.append(f"dismissed {result['rule']}"
                                  + (f" ({result['property']})" if result.get("property")
                                     else "") + f": “{result['why']}”")
            if op["op"] == "scope_share":
                transcript.append(f"shared {result['scope']}: scopes/{result['scope']}.yaml "
                                  f"with {', '.join(result['channels'])}"
                                  + (f"; kept here (local only): "
                                     f"{', '.join(result['local_channels'])}"
                                     if result["local_channels"] else ""))
            if op["op"] == "reject":
                counts = ", ".join(f"{n} {t}" for t, n in sorted(result["rejected"].items()))
                transcript.append(f"rejected: {counts}")
            if op["op"] in ("refresh_record", "support_record", "revert", "decide",
                            "usage_add"):
                transcript.append(result["text"])
            if op["op"] == "query_save":
                transcript.append(f"saved query {result['name']}"
                                  + (" (hides the pack's query of that name)"
                                     if result.get("shadows_pack") else ""))

    def run_reads(reads, on):
        # Open the read connection AFTER the writes: a connection opened earlier
        # can serve a stale snapshot, which made this test flaky.
        store = open_store(db_path)
        schema = load_schema(cfg.packs_dir())
        for read in reads:
            transcript.append("")
            if read["op"] == "set_brief":
                ids, props = watch_members(store, schema, read["set"], on=on)
                sb = build_set_brief(store, schema, read["set"], ids,
                                     read.get("props") or props, on=on)
                transcript.append(f"brief --set {read['set']}:")
                transcript.append(render_set_brief(sb))
                continue
            if read["op"] == "find":
                transcript.append(render_find(find(
                    store, schema, read["text"], read["type"],
                    fields={k: deref(v) for k, v in (read.get("fields") or {}).items()})))
                continue
            if read["op"] == "dupes":
                transcript.append(f"dupes{' --type ' + read['type'] if read.get('type') else ''}:")
                transcript.append(render_dupes(dupes(store, schema, read.get("type"))))
                continue
            if read["op"] == "check":
                doc = (GOLDEN_DIR / read["file"]).read_text() if read.get("file") \
                    else docs[read["document"]]
                result = mcp.handle_check(
                    "check", db=str(db_path), source=read["source"],
                    type=read["type"], text=doc, mentions=read["mentions"],
                    published_at=read.get("published_at"))
                assert result.get("ok"), result
                transcript.append("check:")
                transcript.append("  " + "  ".join(
                    f"{v} {n}" for v, n in result["counts"].items()))
                for item in result["items"]:
                    m = item["mention"]
                    what = f"{m.get('entity_text')} " \
                           f"{m.get('property') or m.get('edge')}={m.get('value')}"
                    transcript.append(f"  {item['verdict']:<12} {what}")
                    transcript.append(f"               {item['detail']}")
                transcript.append(f"  -> {len(result['ops'])} op(s)")
                refs[read.get("as", "_check")] = result["ops"]
                continue
            if read["op"] == "review":
                from analects.core.review import build_review, flag_duplicates, render_review
                reviews = build_review(store, schema, read.get("changeset"),
                                       merged=read.get("diff", False))
                if not read.get("diff"):
                    for r in reviews:
                        flag_duplicates(store, schema, r)
                transcript.append("review"
                                  + (" --diff" if read.get("diff") else "") + ":")
                transcript.append(render_review(store, reviews,
                                                merged=read.get("diff", False)))
                continue
            if read["op"] == "query":
                from analects.core.brief import query as run_query
                views = run_query(store, schema, read["type"], read.get("where") or [],
                                  on=on, as_of=read.get("as_of"))
                where = "".join(f' --where "{w}"' for w in read.get("where") or [])
                if read.get("columns"):
                    from analects.core.brief import query_rows
                    from analects.core.views import render_rows
                    cols = list(read["columns"])
                    rows = query_rows(views, cols, sort=read.get("sort"),
                                      desc=read.get("desc", False), limit=read.get("limit"))
                    head = ["name", *cols, "claims"]
                    transcript.append(f"query --type {read['type']}{where} --columns "
                                      f"{','.join(cols)}"
                                      + (f" --sort {read['sort']}" if read.get("sort") else "")
                                      + (" --desc" if read.get("desc") else "") + ":")
                    transcript.append(render_rows({
                        "columns": head, "truncated": False, "limit": None,
                        "rows": [[r.get(c) if c != "claims" else len(r["claim_ids"])
                                  for c in head] for r in rows]}, width=64))
                    continue
                transcript.append(f"query --type {read['type']}{where}:")
                transcript.extend(f"  {as_label(v.name())}" for v in views)
                transcript.append(f"  ({len(views)} matches)")
                continue
            if read["op"] in ("sql", "sql_schema", "query_run", "queries"):
                from analects.core import views as kv
                if read["op"] == "sql_schema":
                    rows = [r for r in kv.sql_schema(store, schema, on=on)
                            if r["name"] in (read.get("only") or [r["name"]])]
                    transcript.append("sql --schema:")
                    transcript.append(kv.render_schema(rows))
                    continue
                if read["op"] == "queries":
                    transcript.append("query list:")
                    transcript.append(kv.render_queries(kv.queries(store, schema)))
                    continue
                try:
                    if read["op"] == "sql":
                        transcript.append(f"sql: {read['text']}")
                        r = kv.run_sql(store, schema, read["text"], params=read.get("params"),
                                       limit=read.get("limit", kv.ROW_LIMIT), on=on)
                    else:
                        transcript.append(f"query run {read['name']}"
                                          + "".join(f" --param {k}={v}" for k, v in
                                                    (read.get("params") or {}).items()) + ":")
                        r = kv.query_run(store, schema, read["name"], params=read.get("params"),
                                         on=on)
                except kv.SqlError as exc:
                    assert read.get("expect_error"), exc
                    assert read["expect_error"] in str(exc), exc
                    transcript.append(f"refused: {exc}")
                    continue
                transcript.append(kv.render_rows(r, width=read.get("width", 48)))
                continue
            if read["op"] == "related":
                from analects.core.related import related, render_related
                target = deref(read["entity"])
                if store.get("entities", target) is None:
                    target = resolve_ref(store, schema, target)
                transcript.append(render_related(related(
                    store, schema, target, limit=read.get("limit", 10),
                    edges=read.get("edges"), type_name=read.get("type"), on=on)))
                continue
            if read["op"] == "path":
                from analects.core.paths import find_paths, render_paths
                a = resolve_ref(store, schema, deref(read["entity"]))
                b = resolve_ref(store, schema, deref(read["to"]))
                transcript.append(render_paths(find_paths(
                    store, schema, a, b, cfg=load_config(), on=on,
                    max_hops=read.get("max_hops", 4),
                    as_of=read.get("as_of"),
                    max_degree=read.get("max_degree"),
                    include_rumoured=read.get("include_rumoured", False)), schema))
                continue
            if read["op"] == "audit":
                from analects.core.sources import audit_sources, render_audit
                transcript.append("audit:")
                transcript.append(render_audit(audit_sources(store)))
                continue
            if read["op"] == "check_report":
                # a research run's report, before it is recorded (D56)
                from analects.core.report import prepare_report, render_prepared
                transcript.append(f"check --report ({read['set']}):")
                transcript.append(render_prepared(prepare_report(
                    store, schema, read["set"], docs[read["report"]])))
                continue
            if read["op"] == "sweep_brief" and not read.get("channel"):
                # the prompt for a research run over the scope (D55)
                from analects.core.research import render_research_prompt, research_prompt
                transcript.append(f"sweep brief {read['set']} (the research prompt):")
                transcript.append(render_research_prompt(
                    research_prompt(store, schema, read["set"], on=on,
                                    limit=read.get("limit"))))
                continue
            if read["op"] == "sweep_brief":
                from analects.core.scopes import render_sweep_brief, sweep_brief
                transcript.append(f"sweep brief {read['set']} / {read['channel']}:")
                transcript.append(render_sweep_brief(
                    sweep_brief(store, schema, read["set"], read["channel"], on=on)))
                continue
            if read["op"] == "footprint":
                # what making it cost, as the runs disclosed it (D60)
                from analects.core.footprint import footprint, render_footprint
                transcript.append(f"footprint {read['set']}"
                                  + (f" --zone {read['zone']}" if read.get("zone") else "")
                                  + ":")
                transcript.append(render_footprint(footprint(store, read["set"],
                                                             zone=read.get("zone"))))
                continue
            if read["op"] == "sweep_plan":
                from analects.core.scopes import render_sweep_plan, sweep_plan
                transcript.append(f"sweep plan {read['set']}:")
                transcript.append(render_sweep_plan(sweep_plan(store, schema, read["set"],
                                                               on=on)))
                continue
            if read["op"] in ("gaps", "coverage", "gap_rules"):
                from analects.core import gaps
                if read["op"] == "gap_rules":
                    transcript.append("gaps rules:")
                    transcript.append(gaps.render_rules(gaps.rules_of(schema, read.get("type"))))
                    continue
                label, members = gaps.members_of(store, schema, scope=read.get("set"),
                                                 type_name=read.get("type"), on=on)
                if read["op"] == "coverage":
                    transcript.append(f"gaps coverage --by {read['by']}:")
                    transcript.append(gaps.render_coverage(gaps.coverage(
                        store, schema, members, read["by"], props=read.get("props"),
                        label=label, on=on)))
                    continue
                r = gaps.gap_report(store, schema, members, label=label,
                                    rules=read.get("rules"), props=read.get("props"),
                                    include_dismissed=read.get("include_dismissed", False),
                                    on=on)
                transcript.append("gaps" + "".join(f" --rule {x}" for x in read.get("rules") or [])
                                  + (" --detail" if read.get("detail") else "")
                                  + (" --include-dismissed" if read.get("include_dismissed")
                                     else "") + ":")
                transcript.append(gaps.render_report(r, detail=read.get("detail", False)))
                if read.get("save"):
                    from analects.core.brief import watch_add
                    watch_add(store, read["save"], ids=gaps.report_ids(r))
                    transcript.append(f"saved {len(gaps.report_ids(r))} as watchlist {read['save']}")
                continue
            if read["op"] == "refresh_brief":
                from analects.core.refresh import refresh_brief, render_refresh, render_refresh_brief
                r = refresh_brief(store, schema, scope=read.get("set"), type_name=read.get("type"),
                                  ids=deref(read.get("ids")), props=read.get("props"),
                                  rules=read.get("rules"), split=read.get("split", 1),
                                  retry=read.get("retry", False),
                                  researcher=read.get("researcher"), on=on)
                transcript.append("refresh brief:")
                transcript.append(render_refresh(r))
                for b in r["briefs"]:
                    transcript.append("")
                    transcript.append(render_refresh_brief(b))
                continue
            if read["op"] == "support_brief":
                from analects.core.refresh import render_support_brief, support_brief
                transcript.append("refresh support-brief:")
                transcript.append(render_support_brief(support_brief(
                    store, schema, changeset=deref(read.get("changeset")),
                    include_not_supported=read.get("include_not_supported", False))))
                continue
            if read["op"] == "queue":
                from analects.core.queue import build_queue, render_item, render_queue
                members = None
                if read.get("set") or read.get("type"):
                    from analects.core.gaps import members_of
                    _, members = members_of(store, schema, scope=read.get("set"),
                                            type_name=read.get("type"), on=on)
                q = build_queue(store, schema, changeset=deref(read.get("changeset")),
                                members=members, props=read.get("props"),
                                support=read.get("support"), source=read.get("source"),
                                change=read.get("change"), group_by=read.get("group", "source"),
                                on=on)
                flags = "".join(f" --{k} {','.join(v) if isinstance(v, list) else v}"
                                for k, v in read.items()
                                if k in ("support", "props", "source", "change", "group"))
                transcript.append(f"review --queue{flags}:")
                transcript.append(render_queue(q))
                if read.get("items"):
                    for n, item in enumerate(q["items"], 1):
                        transcript.append("")
                        transcript.append(render_item(item, n, len(q["items"])))
                continue
            if read["op"] == "log":
                from analects.core.contributors import Registry
                from analects.core.log import build_log, render_log
                transcript.append(render_log(build_log(
                    store, scope=read.get("set"),
                    registry=Registry.load(cfg.dataset_dir()))))
                continue
            if read["op"] == "changesets":
                from analects.core.who import render_changesets
                transcript.append("changeset list:")
                transcript.append(render_changesets(store.changeset_list()))
                continue
            if read["op"] == "deferred":
                transcript.append("brief --deferred:")
                transcript.extend(f"{r.id}  ({r.reason})  {r.text}"
                                  for r in open_deferred(store, unattached=True))
                continue
            # `$ref` for something the session staged; a plain name for anything
            # an importer created, which the session never saw an id for
            entity_id = deref(read["entity"])
            if store.get("entities", entity_id) is None:
                entity_id = resolve_ref(store, schema, entity_id)
            if read["op"] == "brief":
                b = build_brief(store, schema, entity_id, on=on,
                                props=set(read["props"]) if read.get("props") else None)
                transcript.append(f"brief{' --full' if read.get('full') else ''}:")
                transcript.append(render_brief(b, schema, full=read.get("full", False)))
                continue
            if read["op"] == "trace":
                transcript.append(f"trace{' --property ' + read['property'] if read.get('property') else ''}:")
                transcript.append(render_trace(trace(store, schema, entity_id,
                                                     read.get("property"))))
                continue
            if read["op"] == "history":
                rows = history(store, entity_id, read["property"], load_config(),
                               on=on, schema=schema)
                transcript.append(f"history {read['property']}:")
                transcript.append(render_history(rows))
            else:
                view = get_entity(store, schema, entity_id, on=on,
                                  include_staged=read.get("include_staged", False),
                                  as_of=read.get("as_of"),
                                  known_at=read.get("known_at"))
                transcript.append(render_entity(view, schema))
        store.close()

    # Scores fade with age, so a session pins the date it is read on; otherwise
    # snapshots would drift with the calendar.
    on = date.fromisoformat(session.get("today", "2026-03-20"))

    # pages a recorder fetches, replayed from captures: a golden never touches the
    # network (D26), and `fetch: record` still has something to read (D55)
    from analects.core import fetch as fetching
    pages = {url: (GOLDEN_DIR / f).read_bytes() if f.endswith(".pdf")
             else (GOLDEN_DIR / f).read_text() for url, f in session.get("pages", {}).items()}

    def replay(url, timeout, max_bytes):
        if url not in pages:
            raise fetching.FetchError(f"{url} returned 403. Many sources refuse automated "
                                      "requests; open it yourself and pass the text with "
                                      "--text-file.")
        return pages[url]

    fetching.READER = replay
    try:
        run_ops(session["ops"])
        run_reads(session.get("read", []), on)
        if session.get("then"):
            transcript.append("")
            transcript.append("--- later that week ---")
            run_ops(session["then"])
            run_reads(session.get("read_after", []), on)
    finally:
        mcp.HOSTED = None            # a peer set up by one session ends with it
        fetching.READER = None
    return scrub_ids("\n".join(transcript)) + "\n"


@pytest.mark.parametrize("path", SESSIONS, ids=lambda p: p.stem)
def test_golden_session(path, tmp_path, monkeypatch, packs_dir):
    session = json.loads(path.read_text())
    # A session script says what it is testing. Unless it is testing the write
    # policy itself, it runs under `auto`: these goldens are about the engine,
    # and being asked to confirm every entity would only add noise to the diff.
    config = tmp_path / "analects.yaml"
    config.write_text("write_policy: " + session.get("write_policy", "auto") + "\n"
                      + (f"fetch: {session['fetch']}\n" if session.get("fetch") else ""))
    monkeypatch.setenv("ANALECTS_CONFIG", str(config))
    # pin the wall clock too, not just the read date: merge times show up in
    # output (a compiled truth's date), and would otherwise change every day
    monkeypatch.setenv("ANALECTS_NOW", session.get("today", "2026-03-20") + "T12:00:00+00:00")
    # and who is writing, so a snapshot does not carry the machine's $USER; a
    # session's ops may still act as someone else with "who" (D47b)
    monkeypatch.setenv("ANALECTS_AS", session.get("as", "analyst"))
    monkeypatch.delenv("ANALECTS_MODE", raising=False)
    actual = run_session(session, tmp_path / "graph.db")
    snapshot = path.with_suffix(".txt")

    if os.environ.get("UPDATE_GOLDEN") or not snapshot.exists():
        snapshot.write_text(actual)
        pytest.skip(f"golden snapshot written: {snapshot.name}")

    assert actual == snapshot.read_text(), (
        f"{path.stem} output changed. If the change is intended, re-approve it with "
        f"UPDATE_GOLDEN=1 uv run pytest tests/golden")
