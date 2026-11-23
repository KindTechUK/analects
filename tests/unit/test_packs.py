"""The pack loader: strict about shape, silent about absent hints (D13b)."""

from __future__ import annotations

import textwrap

import pytest
import yaml

from analects.packs.loader import PackError, load_pack_file, load_schema, validate_fixtures


def write_pack(tmp_path, name: str, body: str):
    d = tmp_path / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "pack.yaml").write_text(textwrap.dedent(body))
    return d


MINIMAL = """
    pack: tiny
    version: 0.1
    entities:
      widget:
        properties:
          name: {type: string, required: true}
    """


def test_real_packs_load(schema):
    assert {"data_center", "person", "organisation"} <= set(schema.entities)
    assert "person_base" in schema.entities
    assert schema.entities["person_base"].abstract
    assert "aggregator" in schema.source_types


def test_extends_inherits_properties(schema):
    person = schema.entity("person")
    assert "name" in person.properties          # from person_base
    assert "surname" in person.properties       # its own
    assert "wikidata_qid" in person.identity.external_ids


def test_abstract_type_cannot_be_used(schema):
    with pytest.raises(PackError, match="abstract"):
        schema.entity("person_base")


def test_unknown_type_lists_known_ones(schema):
    with pytest.raises(PackError, match="Known types"):
        schema.entity("nope")


def test_a_pack_needs_no_hints_at_all(tmp_path):
    """The minimum viable pack: names and types. Every hint is optional."""
    write_pack(tmp_path, "tiny@0.1", MINIMAL)
    schema = load_schema(tmp_path)
    spec = schema.entity("widget")
    assert spec.identity.create_requires is None
    assert spec.status_machine is None
    assert spec.stale_rules == []


def test_a_pack_says_how_its_sites_are_sectioned_and_spoken_of(schema, tmp_path):
    """Place names and their governments' words live in the pack, not in analects (D66f)."""
    site = schema.site()
    assert site.section_by == "region" and site.section_label == "Nation"
    assert list(site.places)[:3] == ["England", "Scotland", "Wales"]
    assert site.places["England"].appeals == "the Planning Inspectorate"
    write_pack(tmp_path, "tiny@0.1", MINIMAL)
    bare = load_schema(tmp_path).site()
    assert bare.section_by is None and bare.places == {}


def test_a_place_without_its_appeals_body_is_refused(tmp_path):
    write_pack(tmp_path, "tiny@0.1", MINIMAL + """
    site:
      section_by: region
      places:
        Elsewhere: {direction: A direction}
    """)
    with pytest.raises(PackError, match="appeals"):
        load_schema(tmp_path)


def test_unknown_key_is_rejected(tmp_path):
    write_pack(tmp_path, "tiny@0.1", """
        pack: tiny
        version: 0.1
        entities:
          widget:
            properties:
              name: {type: string, colour: blue}
        """)
    with pytest.raises(PackError, match="colour"):
        load_schema(tmp_path)


def test_enum_without_values_is_rejected(tmp_path):
    write_pack(tmp_path, "tiny@0.1", """
        pack: tiny
        version: 0.1
        entities:
          widget:
            properties:
              status: {type: enum}
        """)
    with pytest.raises(PackError, match="enum property needs values"):
        load_schema(tmp_path)


def test_undeclared_mirrored_edges_are_rejected(tmp_path):
    """D9: a relationship is stored once; a mirror must declare inverse_of."""
    write_pack(tmp_path, "tiny@0.1", """
        pack: tiny
        version: 0.1
        entities:
          site:
            properties: {name: {type: string}}
            edges:
              has_permit: {to: permit}
          permit:
            properties: {title: {type: string}}
            edges:
              for: {to: site}
        """)
    with pytest.raises(PackError, match="inverse_of"):
        load_schema(tmp_path)


def test_declared_inverse_is_accepted(tmp_path):
    write_pack(tmp_path, "tiny@0.1", """
        pack: tiny
        version: 0.1
        entities:
          site:
            properties: {name: {type: string}}
            edges:
              has_permit: {inverse_of: permit.for}
          permit:
            properties: {title: {type: string}}
            edges:
              for: {to: site}
        """)
    schema = load_schema(tmp_path)
    assert schema.entity("site").stored_edge("has_permit") == ("permit", "for")
    assert schema.entity("permit").stored_edge("for") == ("permit", "for")


def test_inverse_pointing_at_the_wrong_type_is_rejected(tmp_path):
    write_pack(tmp_path, "tiny@0.1", """
        pack: tiny
        version: 0.1
        entities:
          site:
            properties: {name: {type: string}}
            edges:
              has_permit: {inverse_of: permit.applicant}
          permit:
            properties: {title: {type: string}}
            edges:
              applicant: {to: permit}
        """)
    with pytest.raises(PackError, match="points at"):
        load_schema(tmp_path)


def test_pack_defined_stale_rule_is_rejected(tmp_path):
    """Packs SELECT built-in rules; they do not define expressions (D13)."""
    write_pack(tmp_path, "tiny@0.1", """
        pack: tiny
        version: 0.1
        entities:
          widget:
            properties: {name: {type: string}}
            stale_rules:
              - {rule: "name == null and age > 3"}
        """)
    with pytest.raises(PackError, match="not built in"):
        load_schema(tmp_path)


def test_status_machine_must_match_the_enum(tmp_path):
    write_pack(tmp_path, "tiny@0.1", """
        pack: tiny
        version: 0.1
        entities:
          widget:
            properties:
              status: {type: enum, values: [new, done]}
            status_machine:
              property: status
              transitions:
                new: [gone]
        """)
    with pytest.raises(PackError, match="not in enum values"):
        load_schema(tmp_path)


def test_unknown_discriminator_is_rejected(tmp_path):
    write_pack(tmp_path, "tiny@0.1", """
        pack: tiny
        version: 0.1
        entities:
          widget:
            identity:
              discriminators: [colour]
            properties: {name: {type: string}}
        """)
    with pytest.raises(PackError, match="discriminator"):
        load_schema(tmp_path)


def test_fixture_with_unknown_field_is_rejected(tmp_path, packs_dir):
    schema = load_schema(packs_dir)
    write_pack(tmp_path, "tiny@0.1", """
        pack: tiny
        version: 0.1
        entities:
          data_center:
            properties: {name: {type: string}}
        fixtures:
          - a: {name: "A", colour: red}
            b: {name: "B"}
            expect: match
        """)
    problems = validate_fixtures(schema, tmp_path)
    assert problems and "colour" in problems[0]


def test_shipped_fixtures_are_well_formed(schema, packs_dir):
    assert validate_fixtures(schema, packs_dir) == []


def test_every_shipped_fixture_states_an_expectation(packs_dir):
    total = 0
    for path in sorted(packs_dir.glob("*/pack.yaml")):
        pack = load_pack_file(path)
        for fx in pack.fixtures:
            assert fx.expect in {"match", "propose", "no_match"}
            total += 1
    assert total == 20          # three added with D67e


def test_pack_directory_name_must_match(tmp_path):
    write_pack(tmp_path, "wrong@0.9", MINIMAL)
    with pytest.raises(PackError, match="lives in"):
        load_schema(tmp_path)


def test_yaml_no_is_not_a_boolean(packs_dir):
    """The `no` vote decision must stay a string — a YAML trap we hit for real."""
    raw = yaml.safe_load((packs_dir / "politician-uk@0.1" / "pack.yaml").read_text())
    decisions = raw["entities"]["person"]["edges"]["cast"]["attributes"]["decision"]
    assert "no" in decisions and False not in decisions
