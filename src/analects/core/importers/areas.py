"""Which ward, constituency and region each site lies in — so who represents
it — from MapIt (D62).

    https://mapit.mysociety.org/point/4326/{lon},{lat}

A site's point is already held, worked out from its first application's
(D58). MapIt, mySociety's boundary service, says which areas contain a point:
its council ward, and its Scottish Parliament constituency and region on the
2026 boundaries. Each is kept as "Name (GSS code)": names differ between
sources ("Central Scot and Lothians West" at the Parliament, "Central Scotland
and Lothians West" here) and the code does not, so the code is what joins a
site to the councillors and MSPs who represent it.

Each area is a `derived` claim: the point is the site's, the boundary MapIt's,
and the claim names the point it was worked out from. MapIt is an aggregator of
Ordnance Survey and ONS boundaries, and says so.

    scope: scotland-data-centres
"""

from __future__ import annotations

import json
from typing import Iterator

from ..polite import rows_text
from . import Dataset, ImportFailed, Record
from .web import WebImporter

MAPIT = "https://mapit.mysociety.org"
PUBLISHER = "mySociety MapIt"
#: MapIt's area types, the words for each, and the property each becomes.
AREAS = {"UTW": ("Ward", "council_ward"),
         # England's wards and councils come in more kinds than Scotland's
         # unitary ones: district, London borough and metropolitan (D66b)
         "DIW": ("District ward", "council_ward"),
         "LBW": ("London borough ward", "council_ward"),
         "MTW": ("Metropolitan ward", "council_ward"),
         "UTE": ("Electoral division", "council_ward"),     # Northumberland's
         "UTA": ("Council", "planning_authority"),
         "DIS": ("District council", "planning_authority"),
         "LBO": ("London borough", "planning_authority"),
         "MTD": ("Metropolitan district", "planning_authority"),
         "SPC": ("Scottish Parliament constituency", "holyrood_constituency"),
         "SPE": ("Scottish Parliament region", "holyrood_region"),
         "WMC": ("UK Parliament constituency", "westminster_constituency")}
#: The seats a point lies in, in the order a page names them.
SEATS = ("council_ward", "holyrood_constituency", "holyrood_region",
         "westminster_constituency")
METHOD = "area_containing_point"


def area_rows(body: dict) -> list[tuple[str, str]]:
    """The areas that say who represents a point, as `(kind, "Name, GSS")`."""
    rows = []
    for area in (body or {}).values():
        if not isinstance(area, dict) or area.get("type") not in AREAS:
            continue
        gss = (area.get("codes") or {}).get("gss")
        if area.get("name") and gss:
            rows.append((f"{AREAS[area['type']][0]} ({area['type']})",
                         f"{area['name']}, {gss}"))
    order = list(AREAS)
    return sorted(rows, key=lambda r: order.index(r[0].rsplit("(", 1)[1].rstrip(")")))


class Areas(WebImporter):
    name = "areas"
    description = ("MapIt: the council ward, Scottish Parliament constituency and region "
                   "each site of a scope lies in, from its point (D62)")
    reading = "MapIt"

    def load(self, path: str | None, *, store=None, refresh: bool = False
             ) -> list[Dataset]:
        from ..config import graph_schema
        from ..scopes import scope_sites
        spec = self.begin(path, store, refresh, what="a YAML file with `scope:`")
        if not spec.get("scope"):
            raise ImportFailed(f"{path}: a mapping with `scope:`")
        if store is None:
            raise ImportFailed("areas are found for the sites a graph holds")
        datasets: list[Dataset] = []
        unplaced: list[str] = []
        from ..read import value_of
        schema = graph_schema(store.path)
        for site in scope_sites(store, schema, spec["scope"]):
            site["authority"] = value_of(store, schema, site["id"], "planning_authority")
            if not site["point"]:
                unplaced.append(site["name"])
                continue
            lat, lon = (p.strip() for p in site["point"].split(",", 1))
            url = f"{MAPIT}/point/4326/{lon},{lat}"
            got = self.visit.read(url, area_rows, parse="json")
            if got is None:
                continue
            rows, when = got
            if not rows:
                self.report.setdefault("unread", []).append(
                    f"{site['name']}: MapIt knows no area at {site['point']}")
                continue
            datasets.append(Dataset(text=rows_text(rows), url=url, source_type="aggregator",
                                    publisher=PUBLISHER, published_at=when, rows=rows,
                                    meta={"site": site}))
        self.end()
        self.report["unplaced"] = unplaced
        self.report["sites"] = [d.meta["site"]["id"] for d in datasets]
        if not datasets:
            raise ImportFailed("no site of this scope has a point to look up"
                               + (f" ({', '.join(unplaced[:3])} have none)" if unplaced
                                  else ""))
        return datasets

    def records(self, data: Dataset, limit: int | None = None) -> Iterator[Record]:
        site = data.meta["site"]
        ops: list[dict] = []
        for kind, value in data.rows:
            prop = AREAS[kind.rsplit("(", 1)[1].rstrip(")")][1]
            name, gss = value.rsplit(", ", 1)
            if prop == "planning_authority":
                # the council a point lies in decides its applications, unless a
                # national park does; claimed only where no source names one (D66)
                if site.get("authority"):
                    continue
                ops.append({"op": "claim", "entity": site["id"], "property": prop,
                            "value": name, "from": "$event", "kind": "derived",
                            "method": METHOD, "inputs": [site["point_claim"]]})
                continue
            ops.append({"op": "claim", "entity": site["id"], "property": prop,
                        "value": f"{name} ({gss})", "from": "$event", "kind": "derived",
                        "method": METHOD, "inputs": [site["point_claim"]]})
        if not ops:
            yield Record(subject=site["name"], locator="areas", quote="", ops=[],
                         skip="MapIt names no ward, constituency or region here")
            return
        yield Record(subject=site["name"], locator=f"point {site['point']}",
                     quote=data.text, ops=ops)

    def finish(self, store, schema, changeset_id: str) -> list[dict]:
        """Each site's areas, and each constituency or region no sitting member
        is held for yet (so `analects import holyrood` has not read it)."""
        from ..polite import today
        from ..read import value_of
        report, out = self.report, []
        held = {json.loads(r.value).get("value") for r in store.query(
            "SELECT value FROM claims WHERE property='seat_code' AND status!='rejected' "
            "AND retracted=0 AND (valid_to IS NULL OR valid_to > ?)", (today(),))}
        for site in report.get("sites", []):
            got = {p: value_of(store, schema, site, p) for p in SEATS}
            name = value_of(store, schema, site, "name") or site
            missing = [v for p, v in got.items() if v and _code(v) not in held]
            out.append({"site": name, **{k: v for k, v in got.items() if v},
                        **({"no member held for": ", ".join(missing)} if missing else {})})
        for name in report.get("unplaced", []):
            out.append({"unplaced": name, "why": "no point held: place it first (D58)"})
        return out + self.unread_report()


IMPORTER = Areas()


def _code(value: str) -> str:
    return value.rsplit("(", 1)[-1].rstrip(")") if "(" in value else value
