"""`analects bundle verify`: check a contribution before a person looks at it (D47i).

Run in CI on every pull request to a dataset, over the bundles the request adds.
A bundle passes when four things hold:

1. **It is what it says.** Its rows match their hash, its id matches its content,
   and every shared capture's text matches the sha it is filed under.
2. **It is whose it says.** It is signed by a listed contributor. For a
   changeset bundle, the changeset belongs to the signer, and any agent named on
   it is listed, not paused, and allowed in the changeset's scope. A decisions
   bundle is signed by a maintainer: only maintainers decide (D47h).
3. **Its rows keep the rules.** Every event has a locator and a quote, and
   every claim cites an event.
4. **The dataset still holds together with it.** Everything rebuilds into a
   scratch graph with no dangling reference, and no quote the bundle cites is
   missing from a capture the dataset shares.

A bundle's sweep log — where someone looked, what they found — must be about a
scope the dataset shares, and an agent's only about scopes it may work in. Every
scope file must parse and name only what the packs define (D47l, D47m).

A bundle built against an older state of the dataset is not a failure. It gets a
warning naming what has landed since on the same entities.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from ..packs.loader import Schema
from .bundles import (BundleError, _dataset, _doc, _manifests, _read_rows, check_packs,
                      rebuild)
from .contributors import Registry, verify_signature


def _since(path: Path, ref: str) -> set[str]:
    """Bundle folders a git ref does not have: what a pull request adds."""
    def git(*args):
        return subprocess.run(["git", "-C", str(path), *args], capture_output=True,
                              text=True, check=False)
    changed = git("diff", "--name-only", f"{ref}...HEAD", "--", "bundles")
    if changed.returncode:
        raise BundleError(f"cannot compare with {ref}: {changed.stderr.strip()}")
    names = set(changed.stdout.split())
    names |= set(git("ls-files", "--others", "--exclude-standard", "bundles").stdout.split())
    names |= {line[3:] for line in git("status", "--porcelain", "bundles").stdout.splitlines()}
    return {str(Path(n).parent) for n in names if n.endswith("manifest.json")}


def verify(dataset: Path | str, schema: Schema, *, since: str | None = None,
           ids: list[str] | None = None) -> dict:
    path = _dataset(dataset)
    check_packs(path, schema)
    registry = Registry.load(path)
    everything = _manifests(path)
    if ids:
        targets = [(d, m) for d, m in everything if any(m["id"].startswith(i) for i in ids)]
        missing = [i for i in ids if not any(m["id"].startswith(i) for _, m in targets)]
        if missing:
            raise BundleError(f"no bundle {', '.join(missing)} in {path}")
    elif since:
        wanted = _since(path, since)
        targets = [(d, m) for d, m in everything if str(d.relative_to(path)) in wanted]
    else:
        targets = everything

    reports = {m["id"]: {"id": m["id"], "kind": m["kind"], "by": m.get("exported_by"),
                         "path": str(d.relative_to(path)), "errors": [], "warnings": []}
               for d, m in targets}
    rows_of: dict[str, list[dict]] = {}
    for d, m in targets:
        rep = reports[m["id"]]
        try:
            rows_of[m["id"]] = _read_rows(d, m)
        except BundleError as exc:
            rep["errors"].append(str(exc))
            continue
        _integrity(path, d, m, rows_of[m["id"]], rep)
        _identity(registry, d, m, rep)
        _rules(rows_of[m["id"]], rep)
        _sweep_log(path, registry, m, rows_of[m["id"]], rep)
        _disclosure(path, rows_of[m["id"]], rep)
        _staleness(everything, m, rows_of[m["id"]], rep)

    scopes = _scope_files(path, schema)
    _whole(path, schema, targets, rows_of, reports, scopes)
    out = list(reports.values())
    return {"dataset": str(path), "bundles": out, "scopes": scopes,
            "ok": all(not r["errors"] for r in out) and all(not s["errors"] for s in scopes),
            "signed": registry is not None}


def check_bundle(path: Path, registry: Registry | None, d: Path, m: dict) -> dict:
    """The checks one bundle can pass or fail on its own: what `analects pull` runs on
    each bundle it has not seen (D47j)."""
    rep = {"id": m["id"], "kind": m["kind"], "by": m.get("exported_by"),
           "path": str(d.relative_to(path)), "errors": [], "warnings": []}
    try:
        rows = _read_rows(d, m)
    except BundleError as exc:
        rep["errors"].append(str(exc))
        return rep
    _integrity(path, d, m, rows, rep)
    _identity(registry, d, m, rep)
    _rules(rows, rep)
    _sweep_log(path, registry, m, rows, rep)
    _disclosure(path, rows, rep)
    return rep


def _integrity(path: Path, d: Path, m: dict, rows: list[dict], rep: dict) -> None:
    raw = (d / "rows.jsonl").read_bytes()
    digest = hashlib.sha256(raw + json.dumps(m.get("captures") or [],
                                              sort_keys=True).encode()).hexdigest()
    if "bd_" + digest[:24] != m["id"]:
        rep["errors"].append("its id does not match its content")
    for c in m.get("captures") or []:
        if not c["shared"]:
            continue
        f = path / "captures" / f"{c['sha']}.txt.gz"
        if not f.exists():
            rep["errors"].append(f"shared capture {c['sha'][:10]} is missing")
        elif hashlib.sha256(gzip.decompress(f.read_bytes())).hexdigest() != c["sha"]:
            rep["errors"].append(f"capture {c['sha'][:10]} does not match its sha")


def _identity(registry: Registry | None, d: Path, m: dict, rep: dict) -> None:
    if registry is None:
        rep["warnings"].append("the dataset lists no contributors, so nothing is "
                               "checked for who wrote it")
        return
    signer = (m.get("exported_by") or "").split("/", 1)[0]
    peer = m.get("peer")
    if peer:
        # A hosted peer signs for the person it authenticated (D51d). It vouches
        # for who they are, never for what they may do: the role, the agent and
        # its scope are that person's, checked below as for anyone.
        problem = verify_signature(registry, f"peer:{peer}", d / "manifest.json")
        if problem:
            rep["errors"].append(f"signature: {problem}")
            return
        if signer not in registry.people:
            rep["errors"].append(f"peer {peer} signed for {signer!r}, who is not a listed "
                                 "contributor")
            return
    else:
        problem = verify_signature(registry, signer, d / "manifest.json")
        if problem:
            rep["errors"].append(f"signature: {problem}")
            return
    if m["kind"] == "decisions":
        if not registry.is_maintainer(signer):
            rep["errors"].append(f"{signer} is not a maintainer: only maintainers decide")
        return
    cs = m.get("changeset") or {}
    owner = cs.get("contributor")
    if owner and owner != signer:
        rep["errors"].append(f"the changeset is {owner}'s but {signer} signed it")
    problem = registry.agent_problem(owner or signer, cs.get("agent"), cs.get("scope"))
    if problem:
        rep["errors"].append(problem)


def _rules(rows: list[dict], rep: dict) -> None:
    for item in rows:
        t, r = item["table"], item["row"]
        if t == "events" and (not (r.get("quote") or "").strip()
                              or not (r.get("locator") or "").strip()):
            rep["errors"].append(f"event {r['id']} has no quote or no locator (hard rule 1)")
        if t == "claims" and not r.get("event_id"):
            rep["errors"].append(f"claim {r['id']} cites no event (hard rule 1)")


def _sweep_log(path: Path, registry: Registry | None, m: dict, rows: list[dict],
               rep: dict) -> None:
    """Where someone looked must be a scope the dataset shares; an agent may only
    have looked in scopes it is listed for (D47m)."""
    scopes = sorted({item["row"]["scope"] for item in rows
                     if item["table"] in ("sweeps", "candidates", "usage")})
    for scope in scopes:
        if not (path / "scopes" / f"{scope}.yaml").exists():
            rep["errors"].append(f"it records a sweep of {scope!r}, a scope the dataset "
                                 f"does not share (no scopes/{scope}.yaml)")
    cs = m.get("changeset") or {}
    if registry is None or not cs.get("agent"):
        return
    owner = cs.get("contributor") or (m.get("exported_by") or "").split("/", 1)[0]
    for scope in scopes:
        if scope == cs.get("scope"):
            continue                        # checked with the changeset itself
        problem = registry.agent_problem(owner, cs["agent"], scope)
        if problem:
            rep["errors"].append(problem)


def _disclosure(path: Path, rows: list[dict], rep: dict) -> None:
    """A dataset may ask every research run to say what it used (D60). "Not
    known" is an answer; silence is what this catches."""
    rule = _doc(path).get("disclose_usage") or "off"
    if rule == "off":
        return
    # a sweep disclosed afterwards (`analects usage add --sweep`) is disclosed in a
    # bundle of its own: every bundle in the dataset counts
    told = {item["row"].get("sweep_id") for item in rows if item["table"] == "usage"}
    told |= _disclosed(path)
    for item in rows:
        if item["table"] == "sweeps" and item["row"]["id"] not in told:
            msg = (f"sweep {item['row']['id']} of {item['row']['scope']} does not say what "
                   "the run used (`run.usage` in its results, or `analects usage add --sweep`; "
                   "`known: unknown` is an answer)")
            rep["errors" if rule == "required" else "warnings"].append(msg)


def _disclosed(path: Path) -> set[str]:
    """Every sweep the dataset's bundles say what it used."""
    out: set[str] = set()
    for d, m in _manifests(path):
        if not (m.get("counts") or {}).get("usage"):
            continue
        try:
            out |= {item["row"].get("sweep_id") for item in _read_rows(d, m)
                    if item["table"] == "usage"}
        except BundleError:
            continue
    return out


def _scope_files(path: Path, schema: Schema) -> list[dict]:
    import yaml
    from .scopes import scope_problems
    out = []
    folder = path / "scopes"
    for f in sorted(folder.glob("*.yaml")) if folder.exists() else []:
        try:
            doc = yaml.safe_load(f.read_text())
            errors = scope_problems(doc, schema, f.name)
        except yaml.YAMLError as exc:
            errors = [f"does not parse: {exc}"]
        out.append({"file": str(f.relative_to(path)), "errors": errors})
    return out


def _entities(rows: list[dict]) -> set[str]:
    out = set()
    for item in rows:
        r = item["row"]
        if item["table"] == "entities":
            out.add(r["id"])
        elif r.get("entity_id"):
            out.add(r["entity_id"])
    return out


def _staleness(everything: list[tuple[Path, dict]], m: dict, rows: list[dict],
               rep: dict) -> None:
    base = m.get("base")
    if not base:
        return
    ids = [mm["id"] for _, mm in everything]
    if base not in ids:
        rep["warnings"].append(f"built against {base}, which this dataset does not hold")
        return
    mine = _entities(rows)
    since = []
    for d, other in everything[ids.index(base) + 1:]:
        if other["id"] == m["id"]:
            continue
        if other.get("exported_at", "") >= m.get("exported_at", ""):
            continue
        if other.get("instance_id") == m.get("instance_id"):
            continue                        # your own earlier work is not news to you
        if mine & _entities(_read_rows(d, other)):
            since.append(other["id"])
    if since:
        rep["warnings"].append(f"built against {base}; {len(since)} bundle(s) since touch "
                               f"the same entities: {', '.join(since)}")


def _whole(path: Path, schema: Schema, targets, rows_of, reports, scopes) -> None:
    """Rebuild everything into a scratch graph, and audit what the targets cite."""
    from .sources import audit_sources
    from .store import open_store
    with tempfile.TemporaryDirectory() as tmp:
        into = Path(tmp) / "verify.db"
        try:
            built = rebuild(path, into, schema, strict=False)
        except BundleError as exc:
            for rep in reports.values():
                rep["errors"].append(f"the dataset does not rebuild with it: {exc}")
            return
        for problem in built["scope_problems"]:
            name = problem.split()[1]
            for sc in scopes:
                if sc["file"] == f"scopes/{name}.yaml":
                    sc["errors"].append(problem.split(" → ", 1)[1].replace(
                        "(missing)", "is in no bundle"))
        store = open_store(into)
        bad = {e.id for a in audit_sources(store) for e in a.unsupported}
        store.close()
    for _, m in targets:
        cited = {item["row"]["id"] for item in rows_of.get(m["id"], [])
                 if item["table"] == "events"}
        for ev in sorted(cited & bad):
            reports[m["id"]]["errors"].append(
                f"event {ev}: its quote is in no capture the dataset shares (hard rule 6)")


def render_verify(result: dict) -> str:
    lines = []
    for r in result["bundles"]:
        mark = "ok  " if not r["errors"] else "FAIL"
        lines.append(f"{mark}  {r['id']}  {r['kind']}  by {r['by']}")
        lines += [f"        ✗ {e}" for e in r["errors"]]
        lines += [f"        ! {w}" for w in r["warnings"]]
    for sc in result.get("scopes") or []:
        if sc["errors"]:
            lines.append(f"FAIL  {sc['file']}")
            lines += [f"        ✗ {e}" for e in sc["errors"]]
    if not result["bundles"]:
        lines.append("no bundles to verify.")
    lines.append("verified." if result["ok"] else "verification failed.")
    return "\n".join(lines)
