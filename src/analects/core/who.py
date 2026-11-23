"""Who is writing: a contributor's handle, the agent acting for them, and how (D47b).

Every changeset has an owner. One person running several agents — a researcher
per sweep channel — gets one changeset per agent, so each agent's work can be
reviewed, merged or rejected as a unit.

`handle` or `handle/agent`, resolved from, in order: `--as` (or an explicit
value), `$ANALECTS_AS`, `me:` in analects.yaml, `$USER`. A value that starts with `/` names
only the agent (`ANALECTS_AS=/tdlr`), and the handle comes from the rest of the chain.

Declared, not verified: a signature arrives with contributions (slice 23). Until
then this says who a row claims to come from, the way D44's actor does.
"""

from __future__ import annotations

import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from ..env import env

MODES = ("human", "assisted", "autonomous")

#: `analects --as … --mode …`, set by the CLI's root callback on every invocation (so
#: nothing carries over from one command to the next in the same process).
_flag: tuple[str | None, str | None] = (None, None)


def set_flag(as_: str | None, mode: str | None) -> None:
    global _flag
    _flag = (as_, mode)


NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*$")

#: Who a hosted server authenticated for this request, and the client they came
#: through (D51b). Set per call by `analects serve`; never set by the CLI or stdio MCP.
#: When set, it IS the handle: nothing a caller declares can change it.
_signed_in: ContextVar[tuple[str, str | None] | None] = ContextVar("analects_signed_in", default=None)

#: The agent a signed-in person's MCP client writes as when it names none.
HOSTED_AGENT = "claude"


@contextmanager
def signed_in(handle: str, client: str | None = None):
    token = _signed_in.set((handle, client))
    try:
        yield
    finally:
        _signed_in.reset(token)


def signed_in_as() -> tuple[str, str | None] | None:
    """(handle, client) when a hosted server authenticated this call."""
    return _signed_in.get()


class WhoError(ValueError):
    pass


@dataclass(frozen=True)
class Who:
    handle: str
    agent: str | None
    mode: str
    source: str = "default"          # flag | env | config | user | default

    def __str__(self) -> str:
        return f"{self.handle}/{self.agent}" if self.agent else self.handle

    def label(self) -> str:
        """`ada/tdlr (assisted)`: what a review header or a trace line shows."""
        return f"{self} ({self.mode})"

    def json(self) -> dict:
        return {"handle": self.handle, "agent": self.agent, "mode": self.mode,
                "as": str(self), "source": self.source}


def _name(value: str, what: str) -> str:
    value = value.strip().lower()
    if not NAME.match(value):
        raise WhoError(f"{what} {value!r} is not a name: use lowercase letters, digits, "
                       f"'.', '_' or '-'")
    return value


def parse(spec: str) -> tuple[str | None, str | None]:
    """`ada` → (ada, None); `ada/tdlr` → (ada, tdlr); `/tdlr` → (None, tdlr)."""
    spec = spec.strip()
    if spec.count("/") > 1:
        raise WhoError(f"{spec!r}: write `handle` or `handle/agent`")
    handle, _, agent = spec.partition("/")
    return (_name(handle, "handle") if handle else None,
            _name(agent, "agent") if agent else None)


def _handle() -> tuple[str, str]:
    """The handle when none was given: analects.yaml `me:`, else the OS user."""
    from .config import load_config
    me = load_config().get("me")
    if me:
        return _name(str(me), "handle"), "config"
    user = os.environ.get("USER") or os.environ.get("USERNAME")
    if user:
        try:
            return _name(user, "handle"), "user"
        except WhoError:
            pass
    return "unknown", "default"


def whoami(explicit: str | None = None, *, mode: str | None = None,
           surface: str = "cli") -> Who:
    """Resolve who is writing. Over MCP an unnamed agent is called `mcp`.

    On a hosted server the handle is the one the person signed in as (D51b):
    `explicit` may name an agent under it (`/scout`, or `ada/scout` when ada
    is who signed in), never another person."""
    authenticated = _signed_in.get()
    if authenticated:
        handle, _client = authenticated
        agent = None
        if explicit:
            claimed, agent = parse(explicit)
            if claimed and claimed != handle:
                raise WhoError(f"you are signed in as {handle}: you cannot act as "
                               f"{claimed}. Name an agent with `/<agent>`.")
        mode = (mode or "assisted").strip().lower()
        if mode not in MODES:
            raise WhoError(f"mode must be one of {', '.join(MODES)}, not {mode!r}")
        return Who(handle, agent or HOSTED_AGENT, mode, "token")
    spec, source = explicit or _flag[0], "flag"
    mode = mode or _flag[1]
    if not spec:
        spec, source = env("AS"), "env"
    handle = agent = None
    if spec:
        handle, agent = parse(spec)
    if handle is None:
        handle, source = _handle()
    if agent is None and surface == "mcp":
        agent = "mcp"
    mode = (mode or env("MODE") or ("assisted" if agent else "human"))
    mode = mode.strip().lower()
    if mode not in MODES:
        raise WhoError(f"mode must be one of {', '.join(MODES)}, not {mode!r}")
    return Who(handle, agent, mode, source)


def acting_as(who: Who, agent: str | None, mode: str | None = None) -> Who:
    """The same person, through a named agent: a sweep's researcher, say."""
    if not agent:
        return who
    return Who(who.handle, _name(agent, "agent"), mode or "assisted", who.source)


def matches(spec: str, contributor: str | None, agent: str | None) -> bool:
    """Does a row owned by (contributor, agent) fall under `spec`?

    `ada` is everything ada staged, through any agent; `ada/tdlr` is that
    agent only; `/tdlr` is that agent under anyone.
    """
    want_handle, want_agent = parse(spec)
    if want_handle and want_handle != (contributor or "unknown"):
        return False
    if want_agent and want_agent != agent:
        return False
    return True


def report(store) -> dict:
    """`analects whoami`: who you are writing as, and what you have open."""
    who = store.current_who()
    open_cs = store.open_for(who)
    from .config import load_config
    cfg = load_config()
    from .config import recorded_packs
    return {**who.json(), "instance_id": store.instance_id(),
            "packs": recorded_packs(store.path),
            "open_changeset": open_cs,
            "dataset": str(cfg.dataset) if cfg.dataset else None,
            "ignored_personal_keys": list(cfg.ignored)}


def render_report(r: dict) -> str:
    source = {"flag": "--as", "env": "$ANALECTS_AS", "config": "analects.yaml me:",
              "user": "$USER", "default": "nothing set"}.get(r["source"], r["source"])
    lines = [f"you:       {r['as']} ({r['mode']})   — handle from {source}",
             f"instance:  {r['instance_id']}",
             "packs:     " + (", ".join(r["packs"]) if r.get("packs")
                              else "every pack there (none recorded: analects init --pack)")]
    cs = r["open_changeset"]
    if cs:
        intent = f" “{cs['intent']}”" if cs.get("intent") else ""
        scope = f" [scope {cs['scope']}]" if cs.get("scope") else ""
        lines.append(f"open:      {cs['id']}{intent}{scope}  ({cs['staged']} staged)")
    else:
        lines.append("open:      nothing — your next write opens a changeset")
    if r.get("dataset"):
        lines.append(f"dataset:   {r['dataset']}")
    if r.get("ignored_personal_keys"):
        lines.append("ignored:   your analects.yaml sets " + ", ".join(r["ignored_personal_keys"])
                     + "; the dataset decides these (D47e)")
    lines.append("Declared, not verified: signing arrives with contributions (D47).")
    return "\n".join(lines)


def render_changesets(rows: list[dict]) -> str:
    """`analects changeset list`: one line per changeset, oldest first."""
    if not rows:
        return "no changesets."
    lines = []
    for c in rows:
        who = f"{c['by']} ({c['mode']})" if c["by"] else "before slice 21"
        intent = f"  “{c['intent']}”" if c.get("intent") else ""
        scope = f"  [scope {c['scope']}]" if c.get("scope") else ""
        lines.append(f"{c['id']}  {c['status']:<6}  {who}{intent}{scope}  "
                     f"staged {c['staged']}, merged {c['merged']}, rejected {c['rejected']}")
    return "\n".join(lines)
