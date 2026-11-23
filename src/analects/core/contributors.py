"""Who may contribute to a dataset, how their bundles are signed, and how much
of their work a maintainer must look at (D47g, D47k).

A dataset's `contributors.yaml` names each contributor: a role (`maintainer` or
`researcher`), the ssh public keys they sign with, and the agents that act for
them with the scopes each may work in. It lives in the dataset repository and is
changed like anything else there, by pull request.

With no `contributors.yaml` a dataset is one person's: everyone is a
maintainer, nothing need be signed, and slice 22 behaves exactly as before.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import yaml

from ..env import home
from .who import NAME, WhoError, parse

NAMESPACE = "kg-bundle"
ROLES = ("maintainer", "researcher")
DEFAULT_PROBATION = 25


class ContributorError(ValueError):
    pass


@dataclass
class Registry:
    doc: dict
    path: Path | None = None

    @classmethod
    def load(cls, dataset: Path | str | None) -> "Registry | None":
        if not dataset:
            return None
        f = Path(dataset) / "contributors.yaml"
        if not f.exists():
            return None
        return cls(yaml.safe_load(f.read_text()) or {}, f)

    @property
    def people(self) -> dict:
        return self.doc.get("contributors") or {}

    @property
    def probation_rows(self) -> int:
        return int(self.doc.get("probation_rows", DEFAULT_PROBATION))

    def role(self, handle: str | None) -> str | None:
        person = self.people.get(handle or "")
        return person.get("role") if person else None

    def is_maintainer(self, handle: str | None) -> bool:
        return self.role(handle) == "maintainer"

    def maintainers(self) -> list[str]:
        return sorted(h for h, p in self.people.items() if p.get("role") == "maintainer")

    def agent(self, handle: str, agent: str) -> dict | None:
        person = self.people.get(handle) or {}
        return (person.get("agents") or {}).get(agent)

    def agent_problem(self, handle: str, agent: str | None, scope: str | None) -> str | None:
        """Why this agent may not contribute here, or None."""
        if not agent:
            return None
        spec = self.agent(handle, agent)
        if spec is None:
            return f"{handle}/{agent} is not an agent listed under {handle}"
        if spec.get("paused"):
            return f"{handle}/{agent} is paused"
        scopes = spec.get("scopes") or []
        if "*" in scopes or (scope and scope in scopes):
            return None
        where = f"scope {scope!r}" if scope else "no scope"
        return (f"{handle}/{agent} may work in {', '.join(scopes) or 'no scope'}, "
                f"not in {where}")

    def by_github(self, login: str) -> str | None:
        """The handle whose `github:` is this login (D51b). GitHub says who signed
        in to a hosted peer; the handle is what the dataset knows them by."""
        login = (login or "").strip().lower()
        for handle, person in self.people.items():
            if str(person.get("github") or "").strip().lower() == login and login:
                return handle
        return None

    @property
    def peers(self) -> dict:
        """Hosted servers that may sign bundles for people they authenticated
        (D51d): `{name: {key, url}}`. A peer is not a contributor and holds no role."""
        return self.doc.get("peers") or {}

    def allowed_signers(self) -> str:
        """The `allowed_signers` file ssh-keygen verifies against."""
        lines = []
        for handle, person in sorted(self.people.items()):
            for key in person.get("keys") or []:
                lines.append(f'{handle} namespaces="{NAMESPACE}" {key.strip()}')
        for name, peer in sorted(self.peers.items()):
            if peer.get("key"):
                lines.append(f'{peer_principal(name)} namespaces="{NAMESPACE}" '
                             f'{str(peer["key"]).strip()}')
        return "\n".join(lines) + "\n"

    def save(self) -> None:
        assert self.path is not None
        self.path.write_text(yaml.safe_dump(self.doc, sort_keys=False))


# --------------------------------------------------------------------- keys


def _run(args: list[str], stdin: bytes | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(args, input=stdin, capture_output=True, check=False)
    except FileNotFoundError as exc:              # pragma: no cover - no ssh-keygen
        raise ContributorError("ssh-keygen is not installed; it signs and verifies "
                               "bundles") from exc


def keys_init(path: Path | None = None, comment: str = "analects") -> dict:
    """A dedicated ed25519 signing key, kept apart from anything used for git."""
    path = Path(path or home() / "signing_key")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        r = _run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", comment,
                  "-f", str(path)])
        if r.returncode:
            raise ContributorError(r.stderr.decode().strip() or "ssh-keygen failed")
        created = True
    else:
        created = False
    return {"private": str(path), "public": Path(str(path) + ".pub").read_text().strip(),
            "created": created}


def sign(key: Path | str, file: Path) -> Path:
    """Sign a file; writes `<file>.sig` beside it."""
    key = Path(os.path.expanduser(str(key)))
    if not key.exists():
        raise ContributorError(f"no signing key at {key}: `analects keys init` makes one")
    sig = Path(str(file) + ".sig")
    sig.unlink(missing_ok=True)
    r = _run(["ssh-keygen", "-Y", "sign", "-q", "-f", str(key), "-n", NAMESPACE, str(file)])
    if r.returncode or not sig.exists():
        raise ContributorError(r.stderr.decode().strip() or "signing failed")
    return sig


def peer_principal(name: str) -> str:
    return f"peer:{name}"


def verify_signature(registry: Registry, handle: str, file: Path) -> str | None:
    """None when `file.sig` is a good signature by `handle`; otherwise why not.
    `handle` may be `peer:<name>`, a hosted peer listed under `peers:`."""
    sig = Path(str(file) + ".sig")
    if not sig.exists():
        return "unsigned"
    if handle.startswith("peer:"):
        name = handle.split(":", 1)[1]
        if name not in registry.peers:
            return f"{name!r} is not a listed peer"
        if not registry.peers[name].get("key"):
            return f"peer {name!r} has no key listed"
    elif handle not in registry.people:
        return f"{handle!r} is not a listed contributor"
    elif not registry.people[handle].get("keys"):
        return f"{handle!r} has no key listed"
    with tempfile.NamedTemporaryFile("w", suffix=".allowed", delete=False) as f:
        f.write(registry.allowed_signers())
        allowed = f.name
    try:
        r = _run(["ssh-keygen", "-Y", "verify", "-f", allowed, "-I", handle,
                  "-n", NAMESPACE, "-s", str(sig)], stdin=file.read_bytes())
    finally:
        os.unlink(allowed)
    if r.returncode:
        return f"the signature is not {handle}'s"
    return None


# --------------------------------------------------------- editing the list


def _registry_for_edit(dataset: Path) -> Registry:
    f = Path(dataset) / "contributors.yaml"
    doc = yaml.safe_load(f.read_text()) if f.exists() else None
    return Registry(doc or {"probation_rows": DEFAULT_PROBATION, "contributors": {}}, f)


def _key_text(key: str) -> str:
    candidate = Path(os.path.expanduser(key))
    text = candidate.read_text().strip() if candidate.exists() else key.strip()
    if not text.startswith(("ssh-ed25519 ", "ssh-rsa ", "ecdsa-sha2-")):
        raise ContributorError("a key is an ssh public key line, or a .pub file")
    return text


def contributor_add(dataset: Path, handle: str, role: str, key: str) -> dict:
    try:
        who, agent = parse(handle)
    except WhoError as exc:
        raise ContributorError(str(exc)) from exc
    if agent or not who:
        raise ContributorError("add a person by handle; agents are added with "
                               "`analects contributor agent handle/agent`")
    if role not in ROLES:
        raise ContributorError(f"role must be one of {', '.join(ROLES)}")
    reg = _registry_for_edit(dataset)
    people = reg.doc.setdefault("contributors", {})
    person = people.setdefault(who, {"role": role, "keys": [], "agents": {}})
    person["role"] = role
    text = _key_text(key)
    if text not in person.setdefault("keys", []):
        person["keys"].append(text)
    reg.save()
    return {"handle": who, **person}


def agent_set(dataset: Path, spec: str, *, scopes: list[str] | None = None,
              paused: bool | None = None) -> dict:
    try:
        handle, agent = parse(spec)
    except WhoError as exc:
        raise ContributorError(str(exc)) from exc
    if not handle or not agent:
        raise ContributorError("name the agent as handle/agent")
    reg = _registry_for_edit(dataset)
    person = (reg.doc.get("contributors") or {}).get(handle)
    if person is None:
        raise ContributorError(f"{handle} is not a contributor: add them first")
    entry = person.setdefault("agents", {}).setdefault(agent, {"scopes": []})
    if scopes:
        for s in scopes:
            if s != "*" and not NAME.match(s):
                raise ContributorError(f"{s!r} is not a scope name")
            if s not in entry["scopes"]:
                entry["scopes"].append(s)
    if paused is not None:
        entry["paused"] = paused
    reg.save()
    return {"agent": f"{handle}/{agent}", **entry}


# ---------------------------------------------------------------- probation


def accepted(store, registry: Registry, handle: str, agent: str, scope: str | None) -> int:
    """Rows of this agent's, in this scope, that a maintainer has merged."""
    maintainers = registry.maintainers()
    if not maintainers:
        return 0
    marks = ",".join("?" for _ in maintainers)
    row = store.db.execute(
        "SELECT COUNT(DISTINCT r.target_id) FROM reviews r "
        "JOIN changesets c ON c.id = r.changeset_id "
        "WHERE r.action='merged' AND c.contributor=? AND c.agent=? AND c.scope IS ? "
        f"AND r.contributor IN ({marks})",
        (handle, agent, scope, *maintainers)).fetchone()
    return int(row[0] or 0)
