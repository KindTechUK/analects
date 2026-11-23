"""An outside list is imported from a file, matched, and compared (D67c).

On 12 Nov 2026 a tracker's 141 sites were typed into a file, matched by a
one-off script, and a status it disagreed with ("Refused" against our
"announced") was noticed by eye. Invented names throughout (D29b).
"""

from __future__ import annotations

from typer.testing import CliRunner

from analects.cli.main import app
from analects.core.notes import open_deferred
from analects.core.scopes import candidate_list, render_sweep_plan, sweep_plan
from analects.core.writes import merge

from .test_scopes import kilbrae, world  # noqa: F401  (the fixture and its scope)

LIST = """Site,Status,Country
Alder Campus,Announced,US
Birch Campus,Cancelled,US
Hazel Point,Proposed,US
"""


def import_list(tmp_path, *extra):
    path = tmp_path / "gazette.csv"
    path.write_text(LIST)
    return CliRunner().invoke(app, ["sweep", "import-list", "kilbrae-sites",
                                    "--channel", "gazette-list", "--file", str(path),
                                    "--name", "Site", "--field", "Country=country",
                                    "--how", "the Gazette's list of sites (invented)",
                                    *extra])


def test_a_list_file_becomes_candidates_matched_where_held(store, schema, world,
                                                          tmp_path):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    out = import_list(tmp_path)
    assert out.exit_code == 0, out.output
    got = {c["name"]: (c["disposition"], c["entity_id"])
           for c in candidate_list(store, "kilbrae-sites")}
    assert got["Alder Campus"] == ("matched", sites["Alder"])
    assert got["Birch Campus"] == ("matched", sites["Birch"])
    assert got["Hazel Point"][0] == "open"
    plan = render_sweep_plan(sweep_plan(store, schema, "kilbrae-sites"))
    assert "gazette-list: 3 name(s) — 2 matched, 1 open" in plan


def test_a_listed_value_that_differs_is_kept_as_a_lead(store, schema, world,
                                                       tmp_path):  # noqa: F811
    org, sites, _ = world
    kilbrae(store, schema, org)
    out = import_list(tmp_path, "--compare", "Status=status")
    assert out.exit_code == 0, out.output
    merge(store, all_=True, schema=schema, policy="auto")   # leads wait for review
    birch = [d.text for d in open_deferred(store, sites["Birch"])]
    assert birch == ["gazette-list says status is 'Cancelled'; we hold announced"]
    assert open_deferred(store, sites["Alder"]) == []     # "Announced" agrees


# ------------------------------------------------------------ review fixes


def rows(*status):
    return [{"Site": n, "Status": s} for n, s in
            zip(("Alder Campus", "Birch Campus", "Hazel Point"), status)]


def test_a_negated_status_is_not_read_as_agreement(store, schema, world):  # noqa: F811
    from analects.core.scopes import import_list as run
    org, sites, _ = world
    kilbrae(store, schema, org)
    out = run(store, schema, "kilbrae-sites", "gazette-list",
              rows("Not announced", "Announced"), name_col="Site",
              compare={"Status": "status"}, how="invented")
    assert [d["name"] for d in out["differs"]] == ["Alder Campus"]


def test_a_site_first_added_from_the_list_is_compared_later(store, schema,
                                                          world):  # noqa: F811
    from analects.core.scopes import candidate_resolve, import_list as run
    org, sites, _ = world
    kilbrae(store, schema, org)
    run(store, schema, "kilbrae-sites", "gazette-list", rows("", "", ""),
        name_col="Site", how="invented")
    hazel = next(c for c in candidate_list(store, "kilbrae-sites")
                 if c["name"] == "Hazel Point")
    candidate_resolve(store, schema, hazel["id"], "added", entity=sites["Dunmore"])
    out = run(store, schema, "kilbrae-sites", "gazette-list", rows("", "", "Cancelled"),
              name_col="Site", compare={"Status": "status"})
    assert [(d["name"], d["entity"]) for d in out["differs"]] == [
        ("Hazel Point", sites["Dunmore"])]


def test_the_leads_travel_with_the_import(store, schema, world):  # noqa: F811
    from analects.core.scopes import import_list as run
    org, sites, _ = world
    kilbrae(store, schema, org)
    out = run(store, schema, "kilbrae-sites", "gazette-list",
              rows("Announced", "Cancelled"), name_col="Site",
              compare={"Status": "status"}, how="invented")
    (lead,) = out["differs"]
    (row,) = store.query("SELECT changeset_id FROM deferred WHERE id=?", (lead["lead"],))
    assert row.changeset_id == out["changeset"]


def test_a_local_lists_leads_stay_local(store, schema, world):  # noqa: F811
    from analects.core.privacy import withheld
    from analects.core.scopes import channel_add, import_list as run
    org, sites, _ = world
    kilbrae(store, schema, org)
    channel_add(store, "kilbrae-sites", "private-list", kind="list", local_only=True)
    out = run(store, schema, "kilbrae-sites", "private-list",
              rows("Announced", "Cancelled"), name_col="Site",
              compare={"Status": "status"})
    (lead,) = out["differs"]
    assert lead["lead"] in withheld(store)


def test_a_column_the_file_lacks_is_refused(store, schema, world,
                                            tmp_path):  # noqa: F811
    org, _, _ = world
    kilbrae(store, schema, org)
    out = import_list(tmp_path, "--compare", "Stage=status")
    assert out.exit_code != 0 and "no column 'Stage'" in out.output
    assert candidate_list(store, "kilbrae-sites") == []


def test_the_import_is_an_mcp_op(store, schema, world):  # noqa: F811
    from analects.mcp.server import handle_write
    org, sites, _ = world
    kilbrae(store, schema, org)
    out = handle_write("sweep_import_list", scope="kilbrae-sites", channel="gazette-list",
                       rows=rows("Announced", "Cancelled", "Proposed"), name_col="Site",
                       compare={"Status": "status"}, how="invented")
    assert out["ok"], out
    assert [d["name"] for d in out["differs"]] == ["Birch Campus"]
