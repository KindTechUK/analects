"""Pack loading, validation and resolution.

A pack is YAML describing entity types. The engine is domain-agnostic: it enforces
six hard rules (docs/decisions, D13b) and treats everything a pack declares
as an optional HINT. A pack may therefore be as small as entity names, property
types and external ids and still work.

This module is strict about *shape* (unknown keys, dangling references) and silent
about *absence* (a missing hint is always fine).
"""

from __future__ import annotations

from pathlib import Path
from dataclasses import dataclass
from typing import Any, Iterable, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

PROP_TYPES = {"string", "number", "integer", "date", "enum", "money", "entity_ref"}
VALUE_SHAPES = {"point", "range", "point_with_range"}
# static      timeless: a name, a member id
# valid_range state that holds over an interval: a party, an operator
# period      a value about one period: a majority at one election
# event       something that HAPPENED on a date: a vote cast, a statement made.
#             Never current, never expired; in a timeline, and in an as-of view
#             only on or after its date (D18e).
TEMPORALS = {"static", "valid_range", "period", "event"}
BUILTIN_STALE_RULES = {"max_age", "projection_passed", "status_dwell"}
#: What a pack may expect of every entity of a type (D48). Like the stale rules,
#: a pack selects and configures these; it does not write expressions (D13).
BUILTIN_EXPECTATIONS = {"required_when", "requires_edge", "range", "status_freshness",
                        "status_dated"}
CLAIM_KINDS = {"stated", "projection", "derived", "rumoured"}


class PackError(Exception):
    """A pack is malformed. Always raised with the file and the offending path."""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PropertySpec(Strict):
    type: str
    value_shape: str = "point"
    temporal: str = "static"
    max_age: int | None = None
    unit: str | None = None
    multi: bool = False
    required: bool = False
    values: list[str] | None = None          # enum only
    #: How sources say each enum value, for checking a quote supports it (D49b):
    #: `{construction: ["under construction", "broke ground"]}`. The value itself
    #: always counts.
    value_phrases: dict[str, list[str]] | None = None
    description: str | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.type not in PROP_TYPES:
            raise ValueError(f"unknown property type {self.type!r}")
        if self.value_shape not in VALUE_SHAPES:
            raise ValueError(f"unknown value_shape {self.value_shape!r}")
        if self.temporal not in TEMPORALS:
            raise ValueError(f"unknown temporal {self.temporal!r}")
        if self.type == "enum" and not self.values:
            raise ValueError("enum property needs values")
        if self.values and self.type != "enum":
            raise ValueError("values only apply to enum properties")
        for v in self.value_phrases or {}:
            if v not in (self.values or []):
                raise ValueError(f"value_phrases names {v!r}, which is not one of its values")
        return self


class EdgeSpec(Strict):
    to: str | None = None
    evidence_policy: str = "required"
    temporal: str = "static"
    inverse_of: str | None = None            # "<type>.<edge>" — this name is an alias
    attributes: dict[str, list[str]] | None = None
    multi: bool = False
    description: str | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.inverse_of:
            if self.to:
                raise ValueError("an inverse_of alias must not declare `to`")
            if "." not in self.inverse_of:
                raise ValueError("inverse_of must be '<type>.<edge>'")
        elif not self.to:
            raise ValueError("edge needs `to` (or `inverse_of`)")
        if self.evidence_policy not in {"required", "inferable"}:
            raise ValueError(f"unknown evidence_policy {self.evidence_policy!r}")
        if self.temporal not in {"static", "valid_range", "event"}:
            raise ValueError(f"unknown edge temporal {self.temporal!r}")
        return self

    @property
    def is_alias(self) -> bool:
        return self.inverse_of is not None


class Identity(Strict):
    external_ids: list[str] = Field(default_factory=list)
    name_fields: list[str] = Field(default_factory=list)
    blocking: dict[str, list[list[str]]] | None = None      # {any_of|all_of: [[field,...]]}
    discriminators: list[str] = Field(default_factory=list)
    # Fields that count AGAINST a match when both sides hold them and they differ,
    # without ruling it out: two towns is strong evidence of two sites, but one
    # source's suburb and another's city can name the same place (D53).
    separators: list[str] = Field(default_factory=list)
    create_requires: dict[str, list[Any]] | None = None     # {any_of: [[...], ...]}


class Normalisation(Strict):
    filler: list[str] = Field(default_factory=list)
    # Fields whose values are removed from a name before comparing it: "Serverfarm
    # CTX2" and "CTX2 Houston" name the same site once the operator and the place
    # are taken out (D11b). Their agreement also counts as context in fuzzy matching.
    strip_fields: list[str] = Field(default_factory=list)
    # Words that tell one part of a thing from the whole without naming another
    # thing ("North", "Phase", "II"). When one name's words all sit inside the
    # other's, words left over that are only these, or the place, still allow a
    # proposal; any other word makes it a near miss (D67e). A type that names
    # none keeps the plain score.
    qualifiers: list[str] = Field(default_factory=list)
    # How a name of this type is ordered, when the pack can say. `given_first`
    # means "Karl Turner" is a given name then a surname, so the resolver may
    # split it to compare — never to store (D35). Absent means we do not know,
    # and nothing is split.
    name_order: Literal["given_first"] | None = None


class StatusMachine(Strict):
    property: str
    transitions: dict[str, list[str]]

    @property
    def terminal(self) -> set[str]:
        return {s for s, nxt in self.transitions.items() if not nxt}

    def order(self, values: list[str]) -> dict[str, int]:
        """Stage order comes from the order of the enum's `values:` list (D13)."""
        return {v: i for i, v in enumerate(values)}


class StaleRule(Strict):
    rule: str
    property: str | None = None
    status: str | None = None
    days: int | None = None
    while_status: list[str] | None = None


class Expectation(Strict):
    """Something every entity of a type should satisfy, checked over a whole set
    by `analects gaps` (D48). `where` narrows it (`country=US`); `status` names the
    statuses it applies in."""
    rule: str
    property: str | None = None
    status: list[str] | None = None
    any_of: list[str] | None = None
    min: float | None = None
    max: float | None = None
    days: dict[str, int] | None = None
    where: str | None = None
    severity: int = 2
    note: str | None = None


class ChannelTemplate(Strict):
    """Where members of this type show up, for a scope to instantiate (D45c).

    `how` may name `{anchor}` (the scope's anchor), `{counties}` and `{regions}`
    (the distinct values its members hold): a pack knows that early Texas sites
    surface in county tax-break votes; the scope knows which counties.
    """
    name: str
    kind: str
    how: str
    role: str = "discovery"
    cadence_days: int | None = None
    note: str | None = None
    needs_anchor: bool = False
    #: A `parse_where` clause: instantiate this channel only while some member or
    #: open candidate matches it. A Texas register is not a channel for a scope
    #: whose members are in Alberta (D46).
    applies_when: str | None = None
    #: How to actually work this channel, for the researcher's brief (D46b).
    playbook: str | None = None
    #: What goes wrong here, learned the hard way rather than guessed.
    traps: list[str] = Field(default_factory=list)
    #: What counts as evidence from this channel, as opposed to a pointer.
    evidence: str | None = None


class EntitySpec(Strict):
    description: str | None = None
    abstract: bool = False
    extends: str | None = None
    identity: Identity = Field(default_factory=Identity)
    normalisation: Normalisation = Field(default_factory=Normalisation)
    status_machine: StatusMachine | None = None
    stale_rules: list[StaleRule] = Field(default_factory=list)
    expectations: list[Expectation] = Field(default_factory=list)
    properties: dict[str, PropertySpec] = Field(default_factory=dict)
    edges: dict[str, EdgeSpec] = Field(default_factory=dict)
    discovery: list[ChannelTemplate] = Field(default_factory=list)

    # filled in by the registry
    pack: str = ""
    pack_version: str = ""
    name: str = ""

    def prop(self, name: str) -> PropertySpec | None:
        return self.properties.get(name)

    def stored_edge(self, name: str) -> tuple[str, str] | None:
        """Resolve an edge name to the (type, edge) it is STORED as.

        An alias resolves to its canonical target; a canonical edge to itself.
        """
        e = self.edges.get(name)
        if e is None:
            return None
        if e.is_alias:
            t, edge = e.inverse_of.split(".", 1)
            return (t, edge)
        return (self.name, name)


@dataclass
class EdgeRef:
    """An edge resolved to the direction it is STORED in (D9).

    `display` is the name the user typed (either the canonical edge or an
    `inverse_of` alias); `subject_type`/`edge` name the canonical side, and
    `flipped` says whether writing this name swaps subject and object.
    """

    display: str
    subject_type: str
    edge: str
    spec: "EdgeSpec"
    flipped: bool

    @property
    def object_type(self) -> str:
        return self.spec.to


class Fixture(Strict):
    a: dict[str, Any]
    b: dict[str, Any]
    expect: Literal["match", "propose", "no_match"]
    layer: str | None = None
    why: str | None = None
    also: list[dict[str, Any]] = Field(default_factory=list)


class Query(Strict):
    """A named diagnostic a pack ships: read-only SQL over the current-values
    table and its per-type views (D50b). `params` are defaults for `:name`
    placeholders."""
    name: str
    description: str
    sql: str
    params: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self):
        head = self.sql.lstrip().split(None, 1)[0].lower() if self.sql.strip() else ""
        if head not in ("select", "with"):
            raise ValueError(f"query {self.name!r} is not a SELECT: packs ship questions, "
                             f"never writes")
        return self


class PlaceWords(Strict):
    """How a published site speaks of one place's government (D64, D66f): who
    hears appeals, and what a direction, an appeal, a recovered appeal, a call-in
    and a recall are called there. `records` replaces the line naming where the
    values come from, for a place no planning record follows."""
    appeals: str
    direction: str
    appeal: str | None = None
    recovered_appeal: str | None = None
    call_in: str | None = None
    recalled: str | None = None
    records: str | None = None


class SiteSpec(Strict):
    """What a pack tells a published site (D66f). A scope over more than one of
    `places` is one site in sections, in this order, by the members' `section_by`
    value; `section_label` names that value to a reader."""
    section_by: str | None = None
    section_label: str | None = None
    places: dict[str, PlaceWords] = Field(default_factory=dict)


class Pack(Strict):
    pack: str
    version: float | str
    license: str | None = None
    imports: list[str] = Field(default_factory=list)
    description: str | None = None
    source_types: list[str] = Field(default_factory=list)
    entities: dict[str, EntitySpec] = Field(default_factory=dict)
    resolution_notes: str | None = None
    fixtures: list[Fixture] = Field(default_factory=list)
    migrations: dict[str, Any] | None = None
    queries: list[Query] = Field(default_factory=list)
    #: A place list: which larger place each named authority lies in, so a
    #: region can be derived from a quoted council rather than typed in (D59).
    #: `{Scotland: ["Falkirk Council", ...]}`.
    places: dict[str, list[str]] = Field(default_factory=dict)
    #: Postcode areas and districts by the place they lie in (D59): an
    #: operator's page gives an address, not a nation.
    postcodes: dict[str, list[str]] = Field(default_factory=dict)
    #: How a published site is sectioned, and how it speaks of each place (D66f).
    site: SiteSpec | None = None

    @property
    def ref(self) -> str:
        return f"{self.pack}@{self.version}"


class Schema:
    """All loaded packs, resolved: entity type -> EntitySpec, plus source types."""

    def __init__(self, packs: dict[str, Pack], entities: dict[str, EntitySpec],
                 source_types: list[str]):
        self.packs = packs
        self.entities = entities
        self.source_types = source_types

    def entity(self, type_name: str) -> EntitySpec:
        spec = self.entities.get(type_name)
        if spec is None:
            known = ", ".join(sorted(t for t, s in self.entities.items() if not s.abstract))
            raise PackError(f"unknown entity type {type_name!r}. Known types: {known}")
        if spec.abstract:
            raise PackError(f"{type_name!r} is abstract and cannot be used directly")
        return spec

    def concrete_types(self) -> list[str]:
        return sorted(t for t, s in self.entities.items() if not s.abstract)

    def place_of(self, authority: str) -> str | None:
        """The larger place a named authority lies in, from the packs' place
        lists: "The City of Edinburgh Council" -> "Scotland"."""
        def norm(t: str) -> str:
            # portals write "Redcar & Cleveland" and "Neath & Port Talbot" (D64)
            t = " ".join(t.casefold().replace("&", " and ").split())
            return t[4:] if t.startswith("the ") else t
        key = norm(authority or "")
        for pack in self.packs.values():
            for place, names in pack.places.items():
                if key and any(norm(n) == key for n in names):
                    return place
        return None

    def site(self) -> SiteSpec:
        """The packs' site settings, merged in load order: the first pack to name a
        `section_by` sets it, and every pack's places are kept (D66f)."""
        out = SiteSpec()
        for pack in self.packs.values():
            if pack.site is None:
                continue
            out.section_by = out.section_by or pack.site.section_by
            out.section_label = out.section_label or pack.site.section_label
            out.places = {**out.places, **{k: v for k, v in pack.site.places.items()
                                           if k not in out.places}}
        return out

    def place_of_postcode(self, text: str) -> str | None:
        """The place a UK postcode in `text` lies in, by its district ("TD15")
        before its area ("TD"): "Chapelhall, ML6 8HW" -> "Scotland"."""
        import re
        m = re.search(r"\b([A-Z]{1,2})(\d{1,2})[A-Z]?\s*\d[A-Z]{2}\b", (text or "").upper())
        if not m:
            return None
        area, district = m.group(1), m.group(1) + m.group(2)
        for pack in self.packs.values():
            for place, codes in pack.postcodes.items():
                if district in codes:
                    return place
        for pack in self.packs.values():
            for place, codes in pack.postcodes.items():
                if area in codes:
                    return place
        return None

    def queries(self) -> dict[str, "Query"]:
        """Every pack's named diagnostics, by name (D50b)."""
        return {q.name: q for pack in self.packs.values() for q in pack.queries}

    def edge(self, type_name: str, name: str) -> EdgeRef:
        """Resolve `<type>.<edge-or-alias>` to the canonical stored direction."""
        spec = self.entity(type_name)
        declared = spec.edges.get(name)
        if declared is None:
            known = ", ".join(sorted(spec.edges)) or "none"
            raise PackError(f"{type_name} has no edge {name!r}. Known edges: {known}")
        if declared.is_alias:
            owner, edge_name = declared.inverse_of.split(".", 1)
            canonical = self.entity(owner).edges[edge_name]
            return EdgeRef(name, owner, edge_name, canonical, flipped=True)
        return EdgeRef(name, type_name, name, declared, flipped=False)

    def incoming_edges(self, type_name: str) -> list[EdgeRef]:
        """Every canonical edge pointing AT this type, from any type."""
        out = []
        for other in self.entities.values():
            if other.abstract:
                continue
            for name, edge in other.edges.items():
                if not edge.is_alias and edge.to == type_name:
                    out.append(EdgeRef(name, other.name, name, edge, flipped=False))
        return out

    def name_fields(self, type_name: str | None = None) -> list[str]:
        """Properties that NAME an entity — `name` for a site, `title` for a permit.

        With no type, the union across every concrete type, for a global lookup.
        """
        if type_name:
            spec = self.entities.get(type_name)
            return list(spec.identity.name_fields) if spec else ["name"]
        fields: list[str] = []
        for spec in self.entities.values():
            for field in spec.identity.name_fields:
                if field not in fields:
                    fields.append(field)
        return fields or ["name"]

    def alias_for(self, type_name: str, subject_type: str, edge: str) -> str | None:
        """The name this type calls an incoming edge, if it declares one."""
        spec = self.entities.get(type_name)
        if spec is None:
            return None
        for name, declared in spec.edges.items():
            if declared.is_alias and declared.inverse_of == f"{subject_type}.{edge}":
                return name
        return None


# --------------------------------------------------------------------------- load


def load_pack_file(path: Path) -> Pack:
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, dict):
        raise PackError(f"{path}: not a YAML mapping")
    try:
        pack = Pack.model_validate(raw)
    except Exception as exc:                                  # pydantic error
        raise PackError(f"{path}: {exc}") from exc
    for name, spec in pack.entities.items():
        spec.name = name
        spec.pack = pack.pack
        spec.pack_version = str(pack.version)
    return pack


def pack_files(packs_dir: Path | Iterable[Path]) -> list[Path]:
    """Every pack.yaml under one folder, or several. A pack named in an earlier
    folder hides the same pack in a later one: a project's own `datacenter@0.2`
    stands in for the shipped `datacenter@0.1` (D68b)."""
    roots = [packs_dir] if isinstance(packs_dir, (str, Path)) else list(packs_dir)
    out: list[Path] = []
    taken: set[str] = set()
    for root in roots:
        here = sorted(Path(root).glob("*/pack.yaml"))
        out += [p for p in here if p.parent.name.split("@")[0] not in taken]
        taken |= {p.parent.name.split("@")[0] for p in here}
    return out


def load_schema(packs_dir: Path | Iterable[Path], only: Iterable[str] | None = None
                ) -> Schema:
    """Load the packs under packs_dir (one folder, or several: `pack_files`),
    resolve `extends`, then validate.

    `only` names the packs a graph records (D68): those, and every pack they
    import, load; nothing else does. None loads every pack, as a graph that has
    recorded nothing always has."""
    packs: dict[str, Pack] = {}
    found = pack_files(packs_dir)
    if not found:
        raise PackError(f"no pack found in {packs_dir}: each pack is a folder with a "
                        "pack.yaml. Set ANALECTS_PACKS, or leave it unset to use the packs analects "
                        "ships with")
    files = {path.parent.name: path for path in found}
    # only the packs asked for, and what they import, are read: a pack half
    # written elsewhere stops only the graphs that use it
    todo = sorted(files) if only is None else list(only)
    unknown = sorted(set(todo) - set(files))
    if unknown:
        raise PackError(f"no pack {', '.join(unknown)} here; there are "
                        f"{', '.join(sorted(files))}")
    while todo:
        ref = todo.pop()
        if ref in packs:
            continue
        path = files[ref]
        pack = load_pack_file(path)
        if pack.ref != path.parent.name:
            raise PackError(
                f"{path}: declares {pack.ref} but lives in {path.parent.name}/")
        packs[pack.ref] = pack
        todo += [r for r in pack.imports if r in files]   # a missing import is reported below
    packs = dict(sorted(packs.items()))

    entities: dict[str, EntitySpec] = {}
    source_types: list[str] = []
    for pack in packs.values():
        source_types.extend(pack.source_types)
        for ref in pack.imports:
            if ref not in packs:
                raise PackError(f"{pack.ref}: imports {ref}, which is not loaded")
        for name, spec in pack.entities.items():
            if name in entities and entities[name].pack != pack.pack:
                raise PackError(
                    f"entity type {name!r} declared by both "
                    f"{entities[name].pack} and {pack.pack}")
            entities[name] = spec

    for spec in entities.values():
        _apply_extends(spec, entities)
    for spec in entities.values():
        _inject_external_ids(spec)
    _validate(entities, sorted(set(source_types)))
    seen: dict[str, str] = {}
    for pack in packs.values():
        for q in pack.queries:
            if q.name in seen:
                raise PackError(f"query {q.name!r} is declared by both {seen[q.name]} "
                                f"and {pack.ref}")
            seen[q.name] = pack.ref
    return Schema(packs, entities, sorted(set(source_types)))


def _apply_extends(spec: EntitySpec, entities: dict[str, EntitySpec]) -> None:
    if not spec.extends:
        return
    base = entities.get(spec.extends)
    if base is None:
        raise PackError(f"{spec.name}: extends unknown type {spec.extends!r}")
    _apply_extends(base, entities)
    spec.properties = {**base.properties, **spec.properties}
    spec.edges = {**base.edges, **spec.edges}
    if not spec.expectations:
        spec.expectations = list(base.expectations)
    if not spec.identity.external_ids:
        spec.identity.external_ids = list(base.identity.external_ids)
    if not spec.identity.name_fields:
        spec.identity.name_fields = list(base.identity.name_fields)



def _inject_external_ids(spec: EntitySpec) -> None:
    """An external id is stored like any other value: as an evidenced claim.

    Packs declare ids under `identity.external_ids`; the loader gives each one an
    implicit string property so the resolver's layer 1 reads claims like every
    other layer. A pack may still declare the property itself (to add a
    description or mark it required) and that declaration wins.
    """
    for id_name in spec.identity.external_ids:
        spec.properties.setdefault(id_name, PropertySpec(
            type="string", value_shape="point", temporal="static",
            description=f"External id ({id_name})."))

# ----------------------------------------------------------------------- validate


def _validate(entities: dict[str, EntitySpec], source_types: list[str]) -> None:
    for name, spec in entities.items():
        where = f"{spec.pack}@{spec.pack_version}:{name}"
        _validate_edges(where, spec, entities)
        _validate_identity(where, spec)
        _validate_status_machine(where, spec)
        _validate_stale_rules(where, spec)
        _validate_expectations(where, spec)
    _validate_inverses(entities)


def _validate_edges(where: str, spec: EntitySpec, entities: dict[str, EntitySpec]) -> None:
    for ename, edge in spec.edges.items():
        if edge.is_alias:
            t, target_edge = edge.inverse_of.split(".", 1)
            other = entities.get(t)
            if other is None:
                raise PackError(f"{where}.{ename}: inverse_of unknown type {t!r}")
            canonical = other.edges.get(target_edge)
            if canonical is None:
                raise PackError(
                    f"{where}.{ename}: inverse_of {edge.inverse_of!r}, which does not exist")
            if canonical.is_alias:
                raise PackError(
                    f"{where}.{ename}: inverse_of {edge.inverse_of!r}, which is itself an alias")
            if canonical.to != spec.name:
                raise PackError(
                    f"{where}.{ename}: inverse_of {edge.inverse_of!r} points at "
                    f"{canonical.to!r}, not {spec.name!r}")
        elif edge.to not in entities:
            raise PackError(f"{where}.{ename}: unknown target type {edge.to!r}")


def _validate_inverses(entities: dict[str, EntitySpec]) -> None:
    """Hard rule: a relationship is stored once. A mirrored pair must declare it."""
    canonical: dict[tuple[str, str], list[str]] = {}
    for spec in entities.values():
        for ename, edge in spec.edges.items():
            if not edge.is_alias:
                canonical.setdefault((spec.name, edge.to), []).append(ename)

    for (src, dst), names in sorted(canonical.items()):
        if src == dst:
            if len(names) > 1:
                raise PackError(
                    f"{src}: edges {names} all point at {dst} and none is declared "
                    f"`inverse_of` the other \u2014 declare one canonical direction")
            continue
        if (dst, src) in canonical and src < dst:
            raise PackError(
                f"mirrored edges {src}.{names} and {dst}.{canonical[(dst, src)]} both "
                f"store the same relationship \u2014 declare one side as `inverse_of` "
                f"the other")


def _validate_identity(where: str, spec: EntitySpec) -> None:
    known = set(spec.properties) | set(spec.edges) | set(spec.identity.external_ids)

    for field in spec.identity.name_fields:
        if field not in spec.properties:
            raise PackError(f"{where}: name_field {field!r} is not a property")

    for field in spec.normalisation.strip_fields:
        if field not in known:
            raise PackError(f"{where}: strip_field {field!r} is not a property or edge")

    for disc in spec.identity.discriminators:
        base = disc[: -len("_at_date")] if disc.endswith("_at_date") else disc
        if base not in known:
            raise PackError(f"{where}: discriminator {disc!r} is not a property, "
                            f"edge or external id")

    for sep in spec.identity.separators:
        if sep not in spec.properties:
            raise PackError(f"{where}: separator {sep!r} is not a property")
        if sep in spec.identity.discriminators:
            raise PackError(f"{where}: {sep!r} is a discriminator already; a field "
                            f"either rules a match out or counts against it, not both")

    if spec.identity.blocking:
        for mode, groups in spec.identity.blocking.items():
            if mode not in {"any_of", "all_of"}:
                raise PackError(f"{where}: blocking mode {mode!r} must be any_of/all_of")
            for group in groups:
                for field in group:
                    if field not in known:
                        raise PackError(f"{where}: blocking field {field!r} is unknown")

    if spec.identity.create_requires:
        for mode, groups in spec.identity.create_requires.items():
            if mode != "any_of":
                raise PackError(f"{where}: create_requires only supports any_of")
            for group in groups:
                for term in group:
                    _validate_create_term(where, spec, term)


def _validate_create_term(where: str, spec: EntitySpec, term: Any) -> None:
    if term == "external_id":
        if not spec.identity.external_ids:
            raise PackError(f"{where}: create_requires external_id, but none declared")
        return
    if isinstance(term, dict) and len(term) == 1:
        kind, value = next(iter(term.items()))
        if kind == "prop" and value in spec.properties:
            return
        if kind == "edge" and value in spec.edges:
            return
        if kind == "name_fields" and spec.identity.name_fields:
            return
        raise PackError(f"{where}: create_requires {kind}:{value!r} is unknown")
    if term == "name_fields" and spec.identity.name_fields:
        return
    raise PackError(f"{where}: create_requires term {term!r} is not understood")


def _validate_status_machine(where: str, spec: EntitySpec) -> None:
    sm = spec.status_machine
    if sm is None:
        return
    prop = spec.properties.get(sm.property)
    if prop is None or prop.type != "enum":
        raise PackError(f"{where}: status_machine property {sm.property!r} "
                        f"must be an enum property")
    values = set(prop.values or [])
    for state, nxt in sm.transitions.items():
        if state not in values:
            raise PackError(f"{where}: status_machine state {state!r} not in enum values")
        for target in nxt:
            if target not in values:
                raise PackError(f"{where}: transition {state}->{target} not in enum values")


def _validate_stale_rules(where: str, spec: EntitySpec) -> None:
    for rule in spec.stale_rules:
        if rule.rule not in BUILTIN_STALE_RULES:
            raise PackError(
                f"{where}: stale rule {rule.rule!r} is not built in "
                f"({', '.join(sorted(BUILTIN_STALE_RULES))}). Packs select built-in "
                f"rules; they do not define expressions (D13).")
        if rule.property and rule.property not in spec.properties:
            raise PackError(f"{where}: stale rule references unknown property "
                            f"{rule.property!r}")
        if rule.rule == "status_dwell":
            # The status property comes from the rule, else from the status_machine.
            # A pack may track dwell time without declaring a full machine.
            prop_name = rule.property or (
                spec.status_machine.property if spec.status_machine else None)
            if prop_name is None:
                raise PackError(
                    f"{where}: status_dwell needs `property:` (or a status_machine)")
            prop = spec.properties.get(prop_name)
            if prop is None or prop.type != "enum":
                raise PackError(f"{where}: status_dwell property {prop_name!r} "
                                f"must be an enum property")
            if rule.status not in (prop.values or []):
                raise PackError(f"{where}: status_dwell status {rule.status!r} "
                                f"is not a value of {prop_name}")


def _validate_expectations(where: str, spec: EntitySpec) -> None:
    status_prop = spec.status_machine.property if spec.status_machine else (
        "status" if "status" in spec.properties else None)
    statuses = set((spec.properties[status_prop].values or [])
                   if status_prop in spec.properties else [])
    fields = set(spec.properties) | set(spec.edges)
    for x in spec.expectations:
        at = f"{where}: expectation {x.rule!r}"
        if x.rule not in BUILTIN_EXPECTATIONS:
            raise PackError(
                f"{where}: expectation {x.rule!r} is not built in "
                f"({', '.join(sorted(BUILTIN_EXPECTATIONS))}). Packs select built-in "
                f"rules; they do not define expressions (D13).")
        if not 1 <= x.severity <= 3:
            raise PackError(f"{at}: severity is 1 (minor) to 3 (serious)")
        if x.property and x.property not in fields:
            raise PackError(f"{at}: unknown property or edge {x.property!r}")
        for st in list(x.status or []) + list((x.days or {}).keys()):
            if st not in statuses:
                raise PackError(f"{at}: {st!r} is not a status of {spec.name}")
        if x.where:
            from ..core.brief import parse_where
            try:
                field = parse_where(x.where)[0]
            except ValueError as exc:
                raise PackError(f"{at}: {exc}") from exc
            if field not in fields:
                raise PackError(f"{at}: where names unknown field {field!r}")
        if x.rule == "required_when" and not x.property:
            raise PackError(f"{at}: needs `property:`")
        if x.rule == "requires_edge":
            if not x.any_of:
                raise PackError(f"{at}: needs `any_of:` edges")
            for e in x.any_of:
                if e not in spec.edges:
                    raise PackError(f"{at}: unknown edge {e!r}")
        if x.rule == "range":
            prop = spec.properties.get(x.property or "")
            if prop is None or prop.type not in ("number", "integer"):
                raise PackError(f"{at}: needs a number `property:`")
            if x.min is None and x.max is None:
                raise PackError(f"{at}: needs `min:` or `max:`")
        if x.rule == "status_freshness":
            if not status_prop:
                raise PackError(f"{at}: the type has no status property")
            if not x.days:
                raise PackError(f"{at}: needs `days:` per status")
        if x.rule == "status_dated" and not status_prop:
            raise PackError(f"{at}: the type has no status property")


def _validate_fixture(where: str, spec: EntitySpec, fx: Fixture) -> None:
    known = set(spec.properties) | set(spec.edges) | set(spec.identity.external_ids)
    for side in ("a", "b"):
        for field in getattr(fx, side):
            if field not in known:
                raise PackError(f"{where}: side {side} has unknown field {field!r}")


def validate_fixtures(schema: Schema, packs_dir: Path | Iterable[Path],
                      only: set[str] | None = None) -> list[str]:
    """Check fixture FIELDS against their pack; `only` limits it to those packs.

    Resolution assertions (match / propose / no_match) are executed from slice 4,
    when `analects find` exists. Until then this checks that every fixture names real
    fields, which is what keeps fixtures from silently rotting.
    """
    problems: list[str] = []
    for path in pack_files(packs_dir):
        if only is not None and path.parent.name not in only:
            continue
        pack = load_pack_file(path)
        for i, fx in enumerate(pack.fixtures):
            spec = _fixture_entity(schema, pack, fx)
            if spec is None:
                problems.append(f"{pack.ref} fixture {i}: cannot tell which entity "
                                f"type it is about")
                continue
            try:
                _validate_fixture(f"{pack.ref} fixture {i}", spec, fx)
            except PackError as exc:
                problems.append(str(exc))
    return problems


def _fixture_entity(schema: Schema, pack: Pack, fx: Fixture) -> EntitySpec | None:
    """Infer a fixture's entity type: the pack's type whose fields cover it best.

    Uses the RESOLVED specs from the schema, so inherited properties (`extends`)
    count — otherwise a person fixture naming `name` looks unknown.
    """
    fields = set(fx.a) | set(fx.b)
    best: EntitySpec | None = None
    best_score = float("-inf")
    for name in pack.entities:
        spec = schema.entities.get(name)
        if spec is None or spec.abstract:
            continue
        known = set(spec.properties) | set(spec.edges) | set(spec.identity.external_ids)
        score = len(fields & known) - len(fields - known) * 10
        if score > best_score:
            best, best_score = spec, score
    return best
