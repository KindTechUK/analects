"""`analects schema new`: a starting pack for a domain analects does not ship (D68b).

The pack is a working one: it loads, its fixtures hold, and every block says
what to change. The person, or an agent interviewing them, fills it in from what
they track, and `analects schema test` says when it is well formed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

NAME = re.compile(r"^[a-z][a-z0-9_-]*$")
TYPE = re.compile(r"^[a-z][a-z0-9_]*$")

TEMPLATE = """\
# A starting pack for {pack}: everything below works as written, and every
# block says what to change. The guide is docs/guides/write-a-pack.md; check
# your changes with `analects schema test` and `analects schema show {type}`.
pack: {pack_q}
version: 0.1
license: CC-BY-4.0
# _shared brings `organisation` and `person_base`, and the source types
imports: [_shared@0.1]
description: >
  {about}

entities:
  {type_q}:
    # one sentence: what one {label} is, and what counts as the same one
    description: One {label}.
    identity:
      # an id that settles identity outright, when a register gives one
      external_ids: [registry_id]
      name_fields: [name, aliases]
      # only compare candidates that share a country
      blocking: {{any_of: [[country]]}}
      # differ on any of these, and two records are never the same {label}
      discriminators: [country, registry_id]
      # what a new {label} must have before it is created
      create_requires:
        any_of:
          - [external_id]
          - [prop: name, prop: country]
    normalisation:
      # words that never tell two {label} names apart
      filler: [the]
    properties:
      name:        {{type: string, value_shape: point, temporal: static, required: true}}
      aliases:     {{type: string, value_shape: point, temporal: static, multi: true}}
      country:     {{type: string, value_shape: point, temporal: static}}
      registry_id: {{type: string, value_shape: point, temporal: static}}
      # the stages a {label} goes through: rename them, and say which follow which
      status:      {{type: enum, values: [proposed, active, closed], value_shape: point, temporal: valid_range, max_age: 365}}
    status_machine:
      property: status
      transitions:
        proposed: [active, closed]
        active:   [closed]
        closed:   []
    edges:
      # who runs it: an organisation, from the _shared pack
      operator:    {{to: organisation, evidence_policy: required, temporal: valid_range}}
    # where new {label} records show up. {{anchor}} is the scope's organisation,
    # or its name when it has none; add `needs_anchor: true` to a channel that
    # only makes sense for an organisation (its own newsroom)
    discovery:
      - name: register
        kind: list
        how: "the official register of {label} records, for {{anchor}}"
        cadence_days: 30

# pairs that must, or must never, resolve to one {label}: replace them with real
# cases from your sources, the near misses especially
fixtures:
  - a: {{name: "Example {Label}", country: GB}}
    b: {{name: "The Example {Label}", country: GB}}
    expect: match
    why: the same name once filler is set aside, in the same country
  - a: {{name: "Example {Label}", country: GB}}
    b: {{name: "Example {Label}", country: IE}}
    expect: no_match
    why: a different country is a discriminator
"""


class ScaffoldError(Exception):
    pass


#: The pack every new pack imports (TEMPLATE's `imports:`).
SHARED = "_shared@0.1"


def _shared_types(root: Path) -> set[str]:
    """The types the shared pack declares: the project's copy, else the one analects ships."""
    from ..core.config import builtin_packs
    from .loader import load_pack_file
    for folder in (Path(root), builtin_packs()):
        path = folder / SHARED / "pack.yaml"
        if path.is_file():
            return set(load_pack_file(path).entities)
    return set()


def new_pack(root: Path, pack: str, type_name: str, about: str | None = None) -> Path:
    """Write `<root>/<pack>@0.1/pack.yaml`; refuse a name in use or ill-formed."""
    if not NAME.match(pack):
        raise ScaffoldError(f"{pack!r}: a pack name is lower case letters, digits, - and _")
    if not TYPE.match(type_name):
        raise ScaffoldError(f"{type_name!r}: a type name is lower case letters, digits and _")
    shared = _shared_types(root)
    if type_name in shared:
        raise ScaffoldError(f"{type_name!r} is already a type in {SHARED}, which every new "
                            f"pack imports: name yours something else, or use {SHARED}'s")
    folder = Path(root) / f"{pack}@0.1"
    taken = sorted(p.name for p in Path(root).glob(f"{pack}@*")) if Path(root).is_dir() else []
    if taken:
        raise ScaffoldError(f"{', '.join(taken)} is already in {root}")
    label = type_name.replace("_", " ")
    folder.mkdir(parents=True)
    path = folder / "pack.yaml"
    # quoted, since YAML reads a bare `no` or `on` as false or true
    path.write_text(TEMPLATE.format(
        pack=pack, pack_q=json.dumps(pack), type=type_name, type_q=json.dumps(type_name),
        label=label, Label=label.title(),
        about=" ".join((about or f"What {pack} tracks: say it in one sentence.").split())))
    return path
