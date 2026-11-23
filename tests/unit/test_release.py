"""Confirming an entity brings its own claims, and nobody else's (slice 34).

`analects merge <entity id>` releases the claims that waited only on that entity
(D33d). Until slice 34 it released every waiting claim the policy would pass,
in every changeset: confirming one new site merged the name of an organisation
in another person's changeset, whose entity was itself still staged. Invented
names (D29b).
"""

from __future__ import annotations

from analects.core.sources import add_event
from analects.core.writes import add_claim, add_entity, merge

TEXT = ("The invented Alder Hall data centre is operated by Birch Ltd. "
        "Cedar Group plans a campus of its own.")


def staged_entity(store, schema, name, type_, fields, intent):
    store.start_changeset(intent)
    ev, _, _ = add_event(store, schema.source_types, url=f"https://example.org/{intent}",
                         source_type="reporting", locator="p1", quote=TEXT[:60], text=TEXT)
    e = add_entity(store, schema, type_name=type_, fields={"name": name, **fields},
                   from_event=ev.id, rejected_candidates="none")
    return e.id, ev.id


def test_confirming_one_entity_releases_only_its_own_claims(store, schema):
    alder, ev = staged_entity(store, schema, "Alder Hall data centre", "data_center",
                              {"country": "GB"}, "mine")
    add_claim(store, schema, entity_id=alder, prop="locality", raw="Alder", from_event=ev)
    cedar, _ = staged_entity(store, schema, "Cedar Group", "organisation",
                             {"type": "company"}, "someone-elses")
    merge(store, [alder], schema=schema, why="confirmed")
    rows = {r.entity_id: r.status for r in store.query(
        "SELECT entity_id, status FROM claims WHERE property IN ('locality', 'name')")}
    status = {r.entity_id: {s.status for s in store.query(
        "SELECT status FROM claims WHERE entity_id=?", (r.entity_id,))}
        for r in store.query("SELECT DISTINCT entity_id FROM claims")}
    assert status[alder] == {"merged"}                     # its claims came with it
    assert status[cedar] == {"staged"}, rows               # nobody else's did
    assert store.get("entities", cedar).status == "staged"
