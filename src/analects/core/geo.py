"""Where a site is: a point a map can draw, and how we know it (D58).

A planning application is the most exact public record of where a proposal
is. A council's portal draws it on a map it will not hand over; PlanIt, which
reads every council's portal, publishes the point it geocoded, and so do the
documents themselves, as an Ordnance Survey grid reference ("GRID REFERENCE:
X 285000, Y 683700" on a planning statement's cover).

Two derivations, each a `derived` claim that names its method and its input:

- **`osgb36_to_wgs84`**: a grid reference (easting, northing on the OSGB36
  datum, Airy 1830 ellipsoid) to latitude and longitude on WGS84, by the
  Ordnance Survey's published inverse Transverse Mercator and seven-parameter
  Helmert transformation. Good to about 5 m, which is far finer than a pin.
- **`from_application`**: a site is where its first application with a
  location says it is. The earliest by filing date wins, so re-reading the
  applications in another order gives the same answer, and a site that holds a
  location keeps it: a later application does not quietly move the pin.

A site with no location is left without one and listed as such. It is never
geocoded from its address: "Land to the north east of Glenbervie Nursery" is not
a place a geocoder knows, and a confident wrong pin is worse than none.
"""

from __future__ import annotations

import json
import re
from math import atan2, cos, degrees, radians, sin, sqrt, tan

# Airy 1830 and the National Grid's projection (OS, "A guide to coordinate
# systems in Great Britain", annex C)
_A, _B = 6377563.396, 6356256.909
_F0 = 0.9996012717
_LAT0, _LON0 = radians(49.0), radians(-2.0)
_N0, _E0 = -100000.0, 400000.0
# WGS84
_A2, _B2 = 6378137.0, 6356752.3142
# OSGB36 -> WGS84: the OS's published ETRS89 -> OSGB36 parameters, reversed
_TX, _TY, _TZ = 446.448, -125.157, 542.060
_S = -20.4894e-6
_RX, _RY, _RZ = (radians(v / 3600) for v in (0.1502, 0.2470, 0.8421))


class GeoError(ValueError):
    pass


def _osgb36_latlon(e: float, n: float) -> tuple[float, float]:
    a, b = _A, _B
    e2 = 1 - (b * b) / (a * a)
    nn = (a - b) / (a + b)
    lat, m = _LAT0, 0.0
    while True:
        lat = (n - _N0 - m) / (a * _F0) + lat
        m = b * _F0 * (
            (1 + nn + 5 / 4 * nn ** 2 + 5 / 4 * nn ** 3) * (lat - _LAT0)
            - (3 * nn + 3 * nn ** 2 + 21 / 8 * nn ** 3) * sin(lat - _LAT0) * cos(lat + _LAT0)
            + (15 / 8 * nn ** 2 + 15 / 8 * nn ** 3) * sin(2 * (lat - _LAT0)) * cos(2 * (lat + _LAT0))
            - 35 / 24 * nn ** 3 * sin(3 * (lat - _LAT0)) * cos(3 * (lat + _LAT0)))
        if abs(n - _N0 - m) < 0.00001:
            break
    s = sin(lat)
    nu = a * _F0 / sqrt(1 - e2 * s * s)
    rho = a * _F0 * (1 - e2) / (1 - e2 * s * s) ** 1.5
    eta2 = nu / rho - 1
    t = tan(lat)
    sec = 1 / cos(lat)
    vii = t / (2 * rho * nu)
    viii = t / (24 * rho * nu ** 3) * (5 + 3 * t ** 2 + eta2 - 9 * t ** 2 * eta2)
    ix = t / (720 * rho * nu ** 5) * (61 + 90 * t ** 2 + 45 * t ** 4)
    x = sec / nu
    xi = sec / (6 * nu ** 3) * (nu / rho + 2 * t ** 2)
    xii = sec / (120 * nu ** 5) * (5 + 28 * t ** 2 + 24 * t ** 4)
    xiia = sec / (5040 * nu ** 7) * (61 + 662 * t ** 2 + 1320 * t ** 4 + 720 * t ** 6)
    de = e - _E0
    lat = lat - vii * de ** 2 + viii * de ** 4 - ix * de ** 6
    lon = _LON0 + x * de - xi * de ** 3 + xii * de ** 5 - xiia * de ** 7
    return lat, lon


def _helmert(lat: float, lon: float) -> tuple[float, float]:
    # to cartesian on Airy 1830
    a, b = _A, _B
    e2 = 1 - (b * b) / (a * a)
    nu = a / sqrt(1 - e2 * sin(lat) ** 2)
    x = nu * cos(lat) * cos(lon)
    y = nu * cos(lat) * sin(lon)
    z = (1 - e2) * nu * sin(lat)
    # seven-parameter shift
    s1 = 1 + _S
    x2 = _TX + s1 * x - _RZ * y + _RY * z
    y2 = _TY + _RZ * x + s1 * y - _RX * z
    z2 = _TZ - _RY * x + _RX * y + s1 * z
    # back to geodetic on WGS84
    a, b = _A2, _B2
    e2 = 1 - (b * b) / (a * a)
    p = sqrt(x2 * x2 + y2 * y2)
    phi = atan2(z2, p * (1 - e2))
    for _ in range(10):
        nu = a / sqrt(1 - e2 * sin(phi) ** 2)
        phi = atan2(z2 + e2 * nu * sin(phi), p)
    return phi, atan2(y2, x2)


def osgb36_to_wgs84(easting: float, northing: float) -> tuple[float, float]:
    """(lat, lon) in decimal degrees on WGS84, for an OS National Grid point."""
    if not (0 <= easting <= 700000 and 0 <= northing <= 1300000):
        raise GeoError(f"E {easting} N {northing} is not on the National Grid")
    lat, lon = _helmert(*_osgb36_latlon(easting, northing))
    return round(degrees(lat), 5), round(degrees(lon), 5)


def _lettered(text: str) -> tuple[float, float] | None:
    """"NS 23213 74321": two letters for the 100 km square, then the easting
    and northing within it, to the same number of digits."""
    up = text.upper()
    # "TQ (51) 04273 83251": the square's number beside its letters says nothing more
    m = re.search(r"\b([HJNOST][A-HJ-Z])\s?(?:\(\d{2}\)\s?)?(\d{1,5})\s?(\d{1,5})\b", up)
    if not m or len(m.group(2)) != len(m.group(3)):
        # "SP492115": the digits run together, easting then northing, half each
        run = re.search(r"\b([HJNOST][A-HJ-Z])(\d{4}|\d{6}|\d{8}|\d{10})\b", up)
        if not run:
            return None
        half = len(run.group(2)) // 2
        m = re.match(r"(..)(\d{%d})(\d{%d})" % (half, half), run.group(1) + run.group(2))
    l1, l2 = (ord(c) - ord("A") for c in m.group(1))
    l1, l2 = l1 - (l1 > 7), l2 - (l2 > 7)              # the grid has no I
    e100 = ((l1 - 2) % 5) * 5 + (l2 % 5)
    n100 = (19 - (l1 // 5) * 5) - (l2 // 5)
    scale = 10 ** (5 - len(m.group(2)))
    return (e100 * 100000 + int(m.group(2)) * scale,
            n100 * 100000 + int(m.group(3)) * scale)


def grid_reference(text: str) -> tuple[float, float]:
    """An easting and northing as documents write them: "X 285000, Y 683700",
    "E 285201 N 683661", "Easting (x) 285201 Northing (y) 683661",
    "NGR: 285201, 683661", "285201, 683661", or lettered, "NS 23213 74321" or
    "NS2321374321"."""
    lettered = _lettered(text)
    if lettered:
        return float(lettered[0]), float(lettered[1])
    m = (re.search(r"\b[XE]:?\s*(\d{5,6}(?:\.\d+)?)\D{0,6}?[YN]:?\s*(\d{5,7}(?:\.\d+)?)", text, re.I)
         # the Planning Portal's form: "Easting (x) 510283 Northing (y) 179469"
         or re.search(r"\bEasting\s*(?:\(x\))?:?\s*(\d{5,6}(?:\.\d+)?)\D{0,12}?"
                      r"Northing\s*(?:\(y\))?:?\s*(\d{5,7}(?:\.\d+)?)", text, re.I)
         # "National Grid Reference (NGR): 503477, 180470"
         or re.search(r"\b(?:NGR|grid ref(?:erence)?)\b[^\d]{0,30}?(\d{6}(?:\.\d+)?)\s*[, ]\s*"
                      r"(\d{6,7}(?:\.\d+)?)\b", text, re.I)
         or re.fullmatch(r"\s*(\d{5,6}(?:\.\d+)?)\s*[, ]\s*(\d{5,7}(?:\.\d+)?)\s*", text))
    if not m:
        raise GeoError(f"{text!r} is not a grid reference: write it as "
                       "'X 285000, Y 683700' or 'E 285201 N 683661'")
    return float(m.group(1)), float(m.group(2))


def latlon(text: str) -> tuple[float, float] | None:
    """A stored `coordinates` value, "lat,lon", as numbers."""
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*", text or "")
    return (float(m.group(1)), float(m.group(2))) if m else None


# ------------------------------------------------------------ deriving a site's place


def _claims(store, entity_id: str, prop: str) -> list:
    return store.query(
        "SELECT * FROM claims WHERE entity_id=? AND property=? AND status IN "
        "('staged','merged') AND retracted=0 ORDER BY created_at", (entity_id, prop))


def _value(row) -> str:
    return str(json.loads(row.value).get("value", ""))


def locate(store, schema, site_ids: list[str], *, changeset_id: str | None = None
           ) -> list[dict]:
    """Give each site that has no location one, derived from what we hold: its
    own grid reference, else its earliest application's point. Returns what
    was derived."""
    from .writes import add_claim
    out = []
    for site in site_ids:
        held = _claims(store, site, "coordinates")
        if held and any(c.method != "from_application" for c in held):
            continue          # a point a source states, or the site's own grid reference
        made = None
        for ref in _claims(store, site, "grid_reference"):
            try:
                lat, lon = osgb36_to_wgs84(*grid_reference(_value(ref)))
            except GeoError:
                continue
            made = add_claim(store, schema, entity_id=site, prop="coordinates",
                             raw=f"{lat},{lon}", from_event=ref.event_id, kind="derived",
                             method="osgb36_to_wgs84", inputs=[ref.id],
                             changeset_id=changeset_id)
            out.append({"entity": site, "coordinates": f"{lat},{lon}",
                        "method": "osgb36_to_wgs84", "input": ref.id})
            break
        if made:
            continue
        # an application places this site only while the engine holds its `for`
        # here: one moved to another site places nothing here, whatever order the
        # rows were read in (D58, D66g)
        from .read import held_values
        permits = [p for p in store.query(
            "SELECT DISTINCT c.entity_id AS id FROM claims c WHERE c.property='for' "
            "AND c.status IN ('staged','merged') AND c.retracted=0 AND "
            "json_extract(c.value,'$.value')=?", (site,))
            if site in {v for v, _ in held_values(store, schema, p.id, "for")}]
        placed = []
        for p in permits:
            at = _claims(store, p.id, "coordinates")
            if not at:
                # a portal that publishes the application's easting and northing
                # places it through them, derived like a site's own (D64)
                at = _from_grid(store, schema, p.id, changeset_id)
            if not at:
                continue
            filed = _claims(store, p.id, "filed_at")
            number = _claims(store, p.id, "permit_number")
            placed.append((_value(filed[0]) if filed else "9999",
                           _value(number[0]) if number else p.id, at[0]))
        if not placed:
            continue
        _, _, first = min(placed, key=lambda t: (t[0], t[1]))
        if held:
            current = held[-1]
            if first.id in json.loads(current.inputs or "[]"):
                continue      # already placed at its earliest application's point
            # an earlier application arrived since: the old point is withdrawn,
            # citing the earlier application's point that replaces it, and the
            # site placed again — so the order they were read in does not
            # decide where it is (D58)
            add_claim(store, schema, entity_id=site, prop="coordinates",
                      raw=_value(current), from_event=first.event_id, retract=True,
                      changeset_id=changeset_id)
        add_claim(store, schema, entity_id=site, prop="coordinates", raw=_value(first),
                  from_event=first.event_id, kind="derived", method="from_application",
                  inputs=[first.id], changeset_id=changeset_id)
        out.append({"entity": site, "coordinates": _value(first),
                    "method": "from_application", "input": first.id})
    return out


def _from_grid(store, schema, permit: str, changeset_id: str | None) -> list:
    """An application's point, derived from the grid reference it publishes."""
    from .writes import add_claim
    for ref in _claims(store, permit, "grid_reference"):
        try:
            lat, lon = osgb36_to_wgs84(*grid_reference(_value(ref)))
        except GeoError:
            continue
        add_claim(store, schema, entity_id=permit, prop="coordinates",
                  raw=f"{lat},{lon}", from_event=ref.event_id, kind="derived",
                  method="osgb36_to_wgs84", inputs=[ref.id], changeset_id=changeset_id)
        return _claims(store, permit, "coordinates")
    return []


# ------------------------------------------------------------ which nation it is in

#: The country each place in a pack's place list lies in.
COUNTRY_OF = {"Scotland": "GB", "England": "GB", "Wales": "GB", "Northern Ireland": "GB"}


def place(store, schema, site_ids: list[str], *, changeset_id: str | None = None
          ) -> list[dict]:
    """Give each site with a quoted council (or, failing that, a quoted address
    with a postcode), and no region, the region it lies in, from the packs'
    place lists (D59). A derived claim, its input the council or address
    claim: no page says "Scotland", and none is cited for it. The country
    follows, where the site has none."""
    from .writes import add_claim
    out = []
    for site in site_ids:
        if _claims(store, site, "region"):
            continue
        councils = _claims(store, site, "planning_authority")
        found = next(((c, schema.place_of(_value(c)), "council") for c in councils
                      if schema.place_of(_value(c))), None)
        if not found:
            # an operator's page gives an address, not a nation: its postcode
            found = next(((c, schema.place_of_postcode(_value(c)), "postcode")
                          for c in _claims(store, site, "address")
                          if schema.place_of_postcode(_value(c))), None)
        if not found:
            continue
        council, region, by = found
        method = f"{by}_in_{region.casefold().replace(' ', '_')}"
        wanted = [("region", region)]
        if not _claims(store, site, "country") and region in COUNTRY_OF:
            wanted.append(("country", COUNTRY_OF[region]))
        for prop, value in wanted:
            add_claim(store, schema, entity_id=site, prop=prop, raw=value,
                      from_event=council.event_id, kind="derived", method=method,
                      inputs=[council.id], changeset_id=changeset_id)
            out.append({"entity": site, "property": prop, "value": value,
                        "method": method, "input": council.id})
    return out
