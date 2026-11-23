"""Every pack fixture, executed (D12, D12d).

Slices 0-3 only checked that fixtures were well-formed. Now each one is built:
side `a` (and any `also`) is created in an empty graph, then `analects find` is run with
side `b`, and the verdict — match / propose / no_match, and the layer when the
fixture names one — must be what the pack says.
"""

from __future__ import annotations

import pytest

from analects.core.relations import add_relation
from analects.core.resolve import find, fixture_verdict
from analects.core.sources import add_event
from analects.core.writes import add_claim, add_entity, merge
from analects.packs.loader import _fixture_entity, load_pack_file

from ..conftest import REPO

CASES = []
for path in sorted((REPO / "src" / "analects" / "packs" / "builtin").glob("*/pack.yaml")):
    pack = load_pack_file(path)
    for i, fx in enumerate(pack.fixtures):
        CASES.append(pytest.param(pack.ref, i, id=f"{pack.ref}#{i}:{fx.a.get('name')}~{fx.b.get('name')}"))


def build(store, schema, spec, fields: dict) -> str:
    """Create an entity from a fixture record; edges become organisations by name."""
    ev, _, _ = add_event(store, schema.source_types, url=f"https://fixture.test/{id(fields)}",
                         source_type="official_record", locator="fixture",
                         quote="fixture", text="fixture")
    props = {k: str(v) for k, v in fields.items() if k in spec.properties}
    edges = {k: v for k, v in fields.items() if k in spec.edges}
    entity = add_entity(store, schema, type_name=spec.name, fields=props,
                        from_event=ev.id, rejected_candidates="none").id
    for edge, label in edges.items():
        target_type = schema.edge(spec.name, edge).object_type
        target = add_entity(store, schema, type_name=target_type,
                            fields={"name": str(label), "type": "company"},
                            from_event=ev.id, rejected_candidates="none").id
        add_relation(store, schema, subject=entity, edge=edge, object_=target,
                     from_event=ev.id)
    merge(store, all_=True)
    return entity


@pytest.mark.parametrize("pack_ref,index", CASES)
def test_pack_fixture(pack_ref, index, store, schema):
    pack = schema.packs[pack_ref]
    fx = pack.fixtures[index]
    spec = _fixture_entity(schema, pack, fx)
    a = build(store, schema, spec, fx.a)
    for extra in fx.also:
        build(store, schema, spec, extra)

    query = {k: str(v) for k, v in fx.b.items() if k != "name"}
    result = find(store, schema, fx.b.get("name", ""), spec.name, fields=query)
    verdict, layer = fixture_verdict(result, a)

    assert verdict == fx.expect, (
        f"{pack_ref} fixture {index} ({fx.why}): expected {fx.expect}, got {verdict}\n"
        + "\n".join(f"  {c.status} {c.layer} {c.score:.2f} {c.name} {c.reasons}"
                    for c in result.candidates)
        + "".join(f"\n  vetoed {n}: {w}" for _, n, w in result.vetoed))
    if fx.layer:
        assert layer == fx.layer, f"expected layer {fx.layer}, got {layer}"
