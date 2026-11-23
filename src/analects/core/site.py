"""A public, read-only site for one scope: plain HTML, no server, no sign-in (D57).

    analects views export <dir> --site --scope <scope>

Datasette at /data sits behind a sign-in for the people who contribute (D51e).
The people a scope like `scotland-data-centres` is for — residents with a
deadline to meet, a community council, a journalist — should not need an account
to read what the councils' own records say. So this writes a folder of pages
that any static host can serve:

- `index.html`: what this is, how it is sourced, the licence, what is open for
  comment now, what awaits a decision, and every site;
- `site/<id>.html`: one site — every value we hold, each with its standing, the
  exact words and a link to the source — and its applications;
- `application/<id>.html`: one application or appeal, with every dated reading of
  its deadlines, so a deadline that moved shows as moved;
- `sources.html`: every source the pages cite;
- `map.html`: every site placed on a map (D58), for a reader who thinks in
  places. The map is extra: every page reads fully without it, and a site with
  no published location is listed, never guessed;
- `sites.geojson` and `applications.csv`: the same rows as data, under the
  licence, for anyone who wants to map or count them their own way.

A site's page leads with what the developer says it will build — megawatts,
floorspace, height, backup generators and fuel, water, heat, jobs, cost — each
in the words of its own documents, and says plainly where a figure was not
stated, rather than leaving a blank that reads as "none" (D58).

It is built only from what a dataset may carry (D47d, D47f): nothing kept local,
press quoted but never copied, and each page refused if it mentions one of the
person's private terms. No member of the public is ever named: the importer never
stores who wrote in (D57), and this publishes counts only.
"""

from __future__ import annotations

import html
import json
import re
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..packs.loader import Schema
from .config import Config, load_config
from .store import Store, clock_date
from .views import current, name_of, topic
from .values import render_value, start_bound

LICENCE_URLS = {"CC-BY-4.0": "https://creativecommons.org/licenses/by/4.0/",
                "CC0-1.0": "https://creativecommons.org/publicdomain/zero/1.0/",
                "ODbL-1.0": "https://opendatacommons.org/licenses/odbl/1-0/"}
STANDING = {"current": "", "unverified_update": "newer, one source so far",
            "contested": "disputed", "projection": "forecast", "rumour": "rumour"}


class SiteError(ValueError):
    pass


def e(text: Any) -> str:
    return html.escape("" if text is None else str(text))


CSS = """
:root{--bg:#fbfaf7;--fg:#1d1d1b;--muted:#5d5b55;--line:#e3e0d8;--accent:#1f5f4a;--warn:#9a3b12;--chip:#efece4}
@media (prefers-color-scheme:dark){:root{--bg:#141412;--fg:#ecebe6;--muted:#a3a19a;--line:#2e2d29;--accent:#7cc4a6;--warn:#f0a070;--chip:#23221f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:980px;margin:0 auto;padding:24px 16px 64px}a{color:var(--accent)}
h1{font-size:1.7rem;line-height:1.25;margin:.2em 0 .3em}h2{font-size:1.2rem;margin:2em 0 .5em;border-bottom:1px solid var(--line);padding-bottom:.25em}
.lede{color:var(--muted);max-width:70ch}.muted{color:var(--muted)}.warn{color:var(--warn);font-weight:600}
table{width:100%;border-collapse:collapse;font-size:.93rem}th,td{text-align:left;vertical-align:top;padding:.45em .5em;border-bottom:1px solid var(--line)}
th{font-weight:600;color:var(--muted)}.wrap{overflow-x:auto}.chip{display:inline-block;background:var(--chip);border-radius:4px;padding:0 .4em;font-size:.82rem}
blockquote{margin:.2em 0;padding-left:.7em;border-left:3px solid var(--line);color:var(--muted)}
footer{margin-top:3em;font-size:.85rem;color:var(--muted)}nav{font-size:.9rem;margin-bottom:1em}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:1em 0}
.fact{border:1px solid var(--line);border-radius:6px;padding:.6em .8em}.fact b{display:block;font-size:1.35rem}
.fact span{color:var(--muted);font-size:.85rem}.step{font-size:1.05rem;margin:.4em 0}
.map{height:420px;border:1px solid var(--line);border-radius:6px;margin:1em 0}.map.small{height:260px}
.legend span{display:inline-block;margin-right:1em;font-size:.85rem}.dot{display:inline-block;width:.8em;height:.8em;border-radius:50%;margin-right:.3em;vertical-align:-.05em}
.unstated{color:var(--muted);font-style:italic}ol.timeline{padding-left:1.2em}ol.timeline li{margin:.25em 0}
"""

#: Leaflet from a CDN, pinned by hash: the map is the only script, and optional.
LEAFLET = ("<link rel='stylesheet' href='https://unpkg.com/leaflet@1.9.4/dist/leaflet.css' "
           "integrity='sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=' crossorigin=''>"
           "<script src='https://unpkg.com/leaflet@1.9.4/dist/leaflet.js' "
           "integrity='sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=' "
           "crossorigin=''></script>")
#: Each site's pin says where it has got to.
STAGES = {"open": ("Open for representations", "#c2410c"),
          "pending": ("Awaiting a decision", "#b7791f"),
          "refused": ("Refused", "#4b5563"),
          "granted": ("Granted", "#15803d"),
          "early": ("Notice or screening only", "#2563eb"),
          # a site no planning record follows is coloured by its own status (D66)
          "operating": ("Operating", "#0f766e"),
          "building": ("Permitted or under construction", "#7c3aed"),
          "planned": ("Announced", "#0ea5e9"),
          "stopped": ("Paused, cancelled or closed", "#1f2937"),
          "other": ("Other", "#6b7280")}
STATUS_STAGE = {"operational": "operating", "energised": "operating", "expanding": "operating",
                "permitted": "building", "construction": "building",
                "announced": "planned", "rumoured": "planned",
                "paused": "stopped", "cancelled": "stopped", "decommissioned": "stopped"}
#: Who is behind a site, in the order a page names them.
ROLES = [("developer", "Developer"), ("operator", "Operator"), ("owner", "Owner"),
         ("tenant", "Tenant"), ("served_by", "Power from")]
#: A site's readings over time, where no planning record holds them: every
#: reading, each with its source, so a change is seen as one (D66).
SERIES = [("status", "Status"), ("it_power_mw", "IT power (MW)"),
          ("grid_capacity_mw", "Power drawn from the grid (MW)"),
          ("compute_h100e", "Compute (H100 equivalents)"), ("capex", "Investment"),
          ("buildings", "Buildings")]

#: What a developer says, in the order a reader compares sites (D58).
CLAIMS = [("grid_capacity_mw", "Power drawn from the grid"),
          ("it_power_mw", "IT power"),
          ("floorspace_m2", "Floorspace"),
          ("height_m", "Height"),
          ("buildings", "Buildings"),
          ("acreage", "Site area"),
          ("backup_generators", "Backup generators"),
          ("backup_fuel", "Backup fuel"),
          ("water_use", "Water"),
          ("cooling_type", "Cooling"),
          ("heat_reuse", "Waste heat"),
          ("grid_connection", "Grid connection"),
          ("jobs_operational", "Permanent jobs"),
          ("construction_job_years", "Construction (job-years)"),
          ("workforce_construction", "Construction workforce"),
          ("capex", "Investment")]
#: What each kind of application is called, to a reader.
KIND = {"pan": "Proposal of application notice", "ppp": "Planning permission in principle",
        "planning_permission": "Planning application", "eia_screening": "EIA screening",
        "eia_scoping": "EIA scoping", "appeal": "Appeal to Scottish Ministers",
        "ministerial_recall": "Recalled by Scottish Ministers",
        "eia_direction": "EIA direction by Scottish Ministers",
        "local_review": "Local review", "section_36": "Electricity Act consent",
        "outline": "Outline application", "reserved_matters": "Reserved matters",
        "hybrid": "Hybrid application", "dco": "Development consent order",
        "s35_direction": "Section 35 direction", "dns": "Development of National Significance"}
STATUS_SAID = {"notified": "notified", "filed": "received", "validated": "validated",
               "under_review": "under consideration", "granted": "granted",
               "denied": "refused", "withdrawn": "withdrawn", "appealed": "appealed",
               "recalled": "recalled by Ministers", "determined": "decided"}
#: What a site says of a place no pack describes (D64, D66f). A pack says how its
#: own places' governments are spoken of, under `site: places:`.
GENERIC_WORDS = {"appeals": "the national appeals bodies", "direction": "A Ministers' direction",
                 "appeal": "Appeal", "recovered_appeal": "Recovered appeal",
                 "call_in": "Called in"}


def place_words(places: dict) -> dict[str, dict]:
    """The packs' words for each place, as plain dicts, in the packs' order."""
    return {name: {k: v for k, v in w.model_dump().items() if v} for name, w in places.items()}


def anchor(name: str) -> str:
    """A section's id in the page: "Northern Ireland" -> "northern-ireland"."""
    # any letter or digit, in any script: "東京都" keeps its own id
    return re.sub(r"[\W_]+", "-", name.casefold()).strip("-")


def nation_of(where: list[str], places: dict[str, dict]) -> str | None:
    """The one place a scope is about: its `region=` clause, or, with none, its
    `country=`, when a pack describes that place."""
    from .brief import parse_where
    found = {parse_where(w)[2] for w in where or [] if parse_where(w)[:2] == ("region", "=")}
    if len(found) == 1 and next(iter(found)) in places:
        return next(iter(found))
    countries = {parse_where(w)[2] for w in where or []
                 if parse_where(w)[:2] == ("country", "=")}
    if not found and len(countries) == 1 and next(iter(countries)) in places:
        return next(iter(countries))
    return None


def said_for(nation: str | None, places: dict[str, dict]) -> tuple[dict, dict, dict]:
    """The words a place's pages use: kinds, statuses, and who decides."""
    words = places.get(nation) or GENERIC_WORDS
    kinds = {**KIND, **{k: v for k, v in words.items() if k in (
        "appeal", "recovered_appeal", "call_in")}}
    kinds.setdefault("recovered_appeal", GENERIC_WORDS["recovered_appeal"])
    kinds.setdefault("call_in", GENERIC_WORDS["call_in"])
    statuses = {**STATUS_SAID, **({"recalled": words["recalled"]} if "recalled" in words else {})}
    return kinds, statuses, words


#: "Dr" as a street, before a compass point: "Prosperity Dr NW".
STREET = re.compile(r"\b(?:Dr|Drive)\.?\s+(?:N|S|E|W|NE|NW|SE|SW)\b")
#: Every page's links, in order; a site links only the pages its scope holds.
NAV = [("index.html", "Home"), ("map.html", "Map"), ("sources.html", "Sources"),
       ("companies.html", "Who is behind them"), ("representatives.html", "How they voted"),
       ("methods.html", "How it was made"), ("sites.geojson", "GeoJSON"),
       ("sites.csv", "Sites CSV"), ("applications.csv", "Applications CSV")]


def page(title: str, body: str, *, depth: int, licence: str, built: str,
         head: str = "", nav: list[tuple[str, str]] | None = None,
         planning: bool = True, contact: str | None = None) -> str:
    up = "../" * depth
    lic = LICENCE_URLS.get(licence)
    lic_html = f'<a href="{lic}">{e(licence)}</a>' if lic else e(licence)
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{e(title)}</title><style>{CSS}</style>{head}</head><body><main>"
            "<nav>" + " · ".join(f"<a href='{up}{href}'>{e(label)}</a>"
                                 for href, label in (NAV if nav is None else nav)) + "</nav>"
            f"{body}<footer>Every value on this site is quoted from a public source, linked "
            f"beside it; a location worked out from one says how, and so does the estimate "
            f"of what making it cost. "
            + ("Counts of representations are the authorities' own; no one who wrote in "
               "is named. " if planning else "")
            + (f"Found something wrong? {write_to(contact)}. " if contact else "")
            + f"Built {e(built)} with "
            f"analects. Our rows: {lic_html}; quoted text remains its publisher's. Map tiles © "
            f"<a href='https://www.openstreetmap.org/copyright'>OpenStreetMap</a> "
            f"contributors.</footer></main></body></html>\n")


def write_to(contact: str) -> str:
    """Where a reader sends a correction: a mail address or a page, linked (D66g)."""
    c = contact.strip()
    if re.match(r"https?://", c):
        return f"Tell us at <a href='{e(c)}'>{e(c)}</a>"
    if re.fullmatch(r"[^@\s/:?]+@[^@\s/:?]+\.[^@\s/:?]+", c):
        return f"Write to <a href='mailto:{e(c)}'>{e(c)}</a>"
    return f"Tell us: {e(c)}"


def _forms(value: Any) -> list[str]:
    """How a stored value may be written in its source: a date as the portals
    write it, a count without a decimal point."""
    text = str(value)
    out = [text, text.replace(",", "")]
    try:
        d = date.fromisoformat(text)
        out += [d.strftime("%d %b %Y"), d.strftime("%d %B %Y"), d.strftime("%d/%m/%Y")]
    except ValueError:
        pass
    if isinstance(value, float) and value.is_integer():
        out.append(str(int(value)))
    return out


#: Values stored in our words, and the words a record uses for them.
SAID_AS = {("eia_required", "yes"): ["eia required", "eia is required"],
           ("eia_required", "no"): ["not required"]}


def the_line(quote: str, value: Any, prop: str = "") -> str:
    """The line of a long quote that says this value — or, for a value stored in
    our own words ("under_review"), the line its label names ("Status: …"). The
    whole record stays one click away, at the source."""
    lines = [l.strip() for l in (quote or "").splitlines() if l.strip()]
    if len(lines) <= 2:
        return quote
    for form in SAID_AS.get((prop, str(value)), []) + _forms(value):
        # whole words only: "0" is not in "Objections: 50"
        pattern = re.compile(r"(?<![\w.,])" + re.escape(form.casefold()) + r"(?![\w])")
        hit = next((l for l in lines if pattern.search(l.casefold())), None)
        if hit:
            return hit
    label = prop.replace("_", " ").casefold()
    hit = next((l for l in lines if label and l.casefold().startswith(label)), None)
    return hit or lines[0] + " …"


def trimmed(line: str, value: Any, limit: int = 320) -> str:
    """A long line (an aggregator's whole row) cut to the part around its value,
    marked as cut: the whole row is one click away, at the source."""
    if len(line) <= limit:
        return line
    at = min((i for i in (line.casefold().find(f.casefold()) for f in _forms(value))
              if i >= 0), default=0)
    start = max(0, min(at - limit // 3, len(line) - limit))
    cut = line[start:start + limit].rsplit(" ", 1)[0] if start + limit < len(line) \
        else line[start:]
    return ("… " if start else "") + cut.strip() + (" …" if start + limit < len(line) else "")


def num(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, float) and value.is_integer():
        return f"{int(value):,}"
    return f"{value:,}" if isinstance(value, int) else str(value)


def _rows(conn, sql: str, params: dict | tuple = ()) -> list[dict]:
    cur = conn.execute(sql, params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _script_json(data: Any) -> str:
    """JSON that is safe inside a <script>: no `</` can close it."""
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


MAP_JS = """<script>(function(){if(!window.L)return;var pts=%s;
function esc(t){return String(t).replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
var map=L.map('%s',{scrollWheelZoom:false});
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:18,
attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'}).addTo(map);
var b=[];pts.forEach(function(p){L.circleMarker([p.lat,p.lon],{radius:8,color:p.colour,fillColor:p.colour,
fillOpacity:.85,weight:1}).addTo(map).bindPopup('<a href="'+p.url+'">'+esc(p.name)+'</a><br>'+esc(p.stage));
b.push([p.lat,p.lon]);});
if(b.length>1){map.fitBounds(b,{padding:[30,30]});}else if(b.length){map.setView(b[0],13);}})();</script>"""


def build_site(store: Store, schema: Schema, dest: Path, *, scope: str,
               cfg: Config | None = None, on: date | None = None,
               force: bool = False, contact: str | None = None) -> dict[str, Any]:
    import csv
    import io

    from .geo import latlon
    from .importers.planning.common import PERSON
    from .notes import open_deferred
    from .privacy import private_terms, scan, withheld
    from .brief import watch_list
    from .scopes import scope_get, scope_members
    from .views import _connect, ensure
    cfg = cfg or load_config()
    on = on or clock_date()
    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()) and not force:
        raise SiteError(f"{dest} is not empty: choose a new folder, or --force")
    sc = scope_get(store, schema, scope)
    from .scopes import channels as _channels
    held = _channels(store, scope)
    if held and all(c.get("local_only") for c in held):
        # a scope worked only through sources the person may not share is
        # theirs alone: its membership would say what those sources hold (D66)
        raise SiteError(f"{scope} is worked only through local-only channels: a site "
                        "would publish what they hold. Add a public channel, or keep it here")
    sited = schema.site()
    places = place_words(sited.places)
    nation = nation_of(sc.get("where") or [], places)
    kinds, statuses, words = said_for(nation, places)
    # a scope outside the UK has no councillors, MSPs or company register here
    uk = nation != "US"
    hidden = withheld(store)
    members = [m for m in scope_members(store, schema, scope, cfg=cfg, on=on)[0]
               if m not in hidden]
    if not members:
        raise SiteError(f"{scope} has no members to publish")
    ensure(store, schema, cfg=cfg, on=on)
    conn = _connect(store, schema)
    licence = str(cfg.get("licence") or "CC-BY-4.0")
    # where a reader sends a correction: the export's own, else the dataset's (D66g)
    contact = (contact or str(cfg.get("contact") or "")).strip() or None
    built = on.isoformat()
    terms = private_terms(cfg)
    written: dict[str, str] = {}
    from .representatives import (ATTRIBUTION, LEVEL, claims_of, committee_vote,
                                  office_holders, office_names, representatives_page,
                                  seats_of, sources_for, statements, votes, who_represents)
    holders = office_holders(conn, hidden)
    stepped = office_names(holders)

    def check(rel: str, text: str) -> None:
        hits = scan(text, terms)
        if hits:
            raise SiteError(f"{rel} not written: it mentions terms your analects.yaml marks "
                            f"private: {', '.join(hits)}")
        # the last check before a page is public: a titled person ("Mr A Name")
        # is refused, so a name that slipped into a record is caught here, and
        # the row behind it can be kept local or rejected (D57). An elected
        # representative is named for what they did in office: their own held
        # name, and an office that reads like a title, are stepped over (D62)
        plain = html.unescape(re.sub(r"<[^>]+>", " ", text))
        for name in stepped:
            plain = plain.replace(name, "·")
        # a US street ("5400 Prosperity Dr NW") is no doctor
        plain = STREET.sub("·", plain)
        named = PERSON.search(plain)
        if named:
            raise SiteError(f"{rel} not written: it names a person "
                            f"({named.group(0).strip()!r}…). Keep the row behind it local "
                            "(`analects keep-local <id> --why`) or reject it")

    nav: list[tuple[str, str]] = list(NAV)
    planning = True

    def put(rel: str, title: str, body: str, depth: int, head: str = "") -> None:
        text = page(title, body, depth=depth, licence=licence, built=built, head=head,
                    nav=nav, planning=planning, contact=contact)
        check(rel, text)
        written[rel] = text

    def put_data(rel: str, text: str) -> None:
        check(rel, text)
        written[rel] = text

    try:
        # the members' applications: permits whose `for` edge is a member
        marks = ",".join("?" for _ in members)
        permits = [r for r in _rows(conn, (
            f"SELECT DISTINCT entity_id, object_id FROM current_values WHERE kind='relation' "
            f"AND property='for' AND object_id IN ({marks}) AND standing='current'"),
            tuple(members)) if r["entity_id"] not in hidden]
        permit_ids = [r["entity_id"] for r in permits]
        # each application's site, by id: a name can be shared, a page links by id
        site_of = {r["entity_id"]: r["object_id"] for r in permits}
        # a value kept local never reaches a page, a download or the map (D66)
        from .views import visible
        views = {v: visible(conn, _rows(conn, f"SELECT * FROM v_{v}"), v, hidden)
                 for v in ("data_center", "permit")}
        sites = [s for s in views["data_center"] if s["id"] in set(members)]
        apps = [p for p in views["permit"] if p["id"] in set(permit_ids)]
        paged = {s_["id"] for s_ in sites}           # the sites that get a page
        # a scope over several nations is one site in sections, each section and
        # each page speaking of its own government (D64, D66f)
        by = sited.section_by
        region_of = {s_["id"]: s_.get(by) for s_ in sites} if by else {}
        sections = ([n for n in places if n in set(region_of.values())]
                    if by and nation is None and sites
                    and all(v in places for v in region_of.values()) else [])

        def said_at(site_id: str | None) -> tuple[dict, dict, dict]:
            """The words for one site's pages: its own place's, in a sectioned site."""
            return (said_for(region_of.get(site_id), places) if sections
                    else (kinds, statuses, words))
        cited: dict[str, dict] = {}
        shown_claims: set[str] = set()       # every claim a page quotes (D66g)
        # a scope no planning record follows is told by its sites' own readings (D66)
        planning = bool(apps)

        # ------------------------------------------------ who is behind them (D61)
        from .scopes import linked_organisations
        # only what has been reviewed, and nothing kept local, at every step (D57)
        linked = [o for o in linked_organisations(store, schema, scope, include_staged=False)
                  if o["id"] not in hidden] if uk else []
        chains = {o["id"]: chain_of(conn, o["id"], hidden) for o in linked}
        behind = sites_behind(conn, [s_["id"] for s_ in sites], {o["id"] for o in linked},
                              hidden)
        # ------------------------------------------- how they voted (D62)
        held_votes = votes(conn, hidden, store, cfg) if uk else []
        asked = statements(conn, hidden) if uk else []
        # a page is linked only where the scope holds what it shows
        nav[:] = [(h, label) for h, label in NAV if not (
            (h in ("companies.html", "representatives.html") and not uk)
            or (h == "applications.csv" and not planning))]

        def evidence(entity_id: str) -> list[dict]:
            rows = _rows(conn, (
                "SELECT cv.property, cv.kind, cv.standing, cv.value, cv.object_id, cv.since, "
                "cv.claim_ids AS group_ids, c.value AS own, "
                "c.id AS claim, "
                "c.kind AS claim_kind, c.method, "
                "e.quote, e.locator, s.url, s.url_raw AS href, s.source_type, s.publisher, "
                "s.published_at, "
                "s.domain FROM current_values cv, json_each(cv.claim_ids) j "
                "JOIN claims c ON c.id = j.value JOIN events e ON e.id = c.event_id "
                "JOIN sources s ON s.id = e.source_id WHERE cv.entity_id = :id "
                "AND cv.kind != 'relation_in' "
                "ORDER BY cv.property, cv.standing != 'current', s.published_at DESC"),
                {"id": entity_id})
            out = [r for r in rows if r["claim"] not in hidden]
            for r in out:
                # a figure some of whose claims are kept local is shown as this claim
                # says it, never as the group's, which a kept-local claim may have
                # given (D66h); a relation keeps its target's name as it is now (D12c)
                if r["kind"] == "property" and r["own"] \
                        and set(json.loads(r["group_ids"] or "[]")) & set(hidden):
                    r["value"] = render_value(json.loads(r["own"]))
                cited[r["url"]] = r
            return out

        #: shown at the top of the page already, so not repeated in the table
        heading = {"title", "permit_number", "docket_url", "name"}

        def said(r: dict, limit: int | None = None) -> str:
            """The words and where, for one value."""
            shown_claims.add(r["claim"])          # counted as quoted (D66g)
            how = (f"<span class='chip'>worked out: {e(r['method'].replace('_', ' '))}"
                   f"</span> from " if r.get("claim_kind") == "derived" and r.get("method")
                   else "")
            line = the_line(r["quote"], r["value"], r["property"])
            if limit:
                line = trimmed(line, r["value"], limit)
            return (f"{how}<blockquote>“{e(line)}”"
                    f"</blockquote><a href='{e(r.get('href') or r['url'])}'>"
                    f"{e(r['domain'] or r['url'])}</a>"
                    + (f" <span class='muted'>{e(r['published_at'])}</span>"
                       if r.get("published_at") else ""))

        def shown_site(site_id: str | None, name: str | None, depth: int) -> str:
            """A site's name, linked to its page when this site has one."""
            if site_id in paged:
                return f"<a href='{'../' * depth}site/{e(site_id)}.html'>{e(name)}</a>"
            return e(name)

        def value_table(entity_id: str, skip: set[str] = frozenset()) -> str:
            rows, seen = [], set()
            for r in evidence(entity_id):
                if r["property"] in heading or r["property"] in skip:
                    continue
                key = (r["property"], r["value"], r["url"])
                if key in seen:
                    continue
                seen.add(key)
                standing = STANDING.get(r["standing"], r["standing"])
                value = (shown_site(r["object_id"], r["value"], 1) if r["property"] == "for"
                         else e(r["value"]))
                rows.append(
                    f"<tr><td>{e(r['property'].replace('_', ' '))}</td>"
                    f"<td>{value}" + (f" <span class='chip'>{e(standing)}</span>"
                                      if standing else "") + "</td>"
                    f"<td>{said(r)}</td></tr>")
            if not rows:
                return "<p class='muted'>Nothing else held.</p>"
            return ("<div class='wrap'><table><tr><th>What</th><th>Value</th>"
                    "<th>The words, and where</th></tr>" + "".join(rows) + "</table></div>")

        def told(entity_id: str, ev: list[dict]) -> str:
            """A site no planning record follows, as its sources tell it (D66): who is
            behind it, then every reading of its status, power and cost, dated, so
            a change shows as one and a figure one source gives stands beside
            another's."""
            out = []
            roles = [(label, r) for prop, label in ROLES for r in ev
                     if r["property"] == prop and r["standing"] == "current"]
            if roles:
                out.append("<h2>Who is behind it</h2><div class='wrap'><table><tr><th>Role"
                           "</th><th>Who</th><th>The words, and where</th></tr>" + "".join(
                               f"<tr><td>{e(label)}</td><td>{e(r['value'])}</td>"
                               f"<td>{said(r, 320)}</td></tr>" for label, r in roles)
                           + "</table></div>")
            readings = [r for r in _rows(conn, (
                "SELECT c.id AS claim, c.property, json_extract(c.value, '$.value') AS value, "
                "c.kind AS claim_kind, c.method, COALESCE(c.valid_from, s.published_at) AS day, "
                "e.quote, e.locator, s.url, s.url_raw AS href, s.source_type, s.publisher, "
                "s.published_at, "
                "s.domain FROM claims c JOIN events e ON e.id = c.event_id "
                "JOIN sources s ON s.id = e.source_id WHERE c.entity_id = :id "
                "AND c.status = 'merged' AND c.retracted = 0 AND c.property IN ("
                + ", ".join(f"'{p}'" for p, _ in SERIES) + ") "
                "ORDER BY c.property, day, s.url"), {"id": entity_id})
                if r["claim"] not in hidden]
            for r in readings:
                cited[r["url"]] = r
            current = {r["claim"] for r in ev if r["standing"] == "current"}
            rows = []
            for prop, label in SERIES:
                for r in [r for r in readings if r["property"] == prop]:
                    chips = ([r["claim_kind"]] if r["claim_kind"] in ("projection", "rumoured")
                             else []) + (["current"] if r["claim"] in current else [])
                    rows.append(f"<tr><td>{e(label)}</td><td>{e(_day(r['day']) or '—')}</td>"
                                f"<td>{e(shown_value(prop, r['value']))}"
                                + "".join(f" <span class='chip'>{e(c)}</span>" for c in chips)
                                + f"</td><td>{said(r, 320)}</td></tr>")
            out.append("<h2>Over time</h2><p class='muted'>Every reading held, each in its "
                       "source's words: an aggregator's figure is its own estimate, and a "
                       "forecast is marked as one.</p>"
                       + (("<div class='wrap'><table><tr><th>What</th><th>As of</th><th>"
                           "Value</th><th>The words, and where</th></tr>" + "".join(rows)
                           + "</table></div>") if rows else
                          "<p class='muted'>None held yet.</p>"))
            return "".join(out)

        def deadline(a: dict) -> str:
            return max(a.get("comments_until") or "", a.get("neighbour_consultation_expires")
                       or "", a.get("advert_expires") or "")

        live = sorted([a for a in apps if deadline(a) >= built and a.get("status") not in
                       ("granted", "denied", "withdrawn", "determined")], key=deadline)
        due = [a for a in apps if a.get("status") in
               ("filed", "validated", "under_review", "appealed", "recalled")]
        live_ids, due_ids = {a["id"] for a in live}, {a["id"] for a in due}

        def app_row(a: dict, depth: int) -> str:
            up = "../" * depth
            until = deadline(a)
            days = (date.fromisoformat(until) - on).days if until >= built else None
            return (f"<tr><td><a href='{up}application/{e(a['id'])}.html'>"
                    f"{e(a.get('permit_number') or a['name'])}</a></td>"
                    f"<td>{shown_site(site_of.get(a['id']), a.get('for'), depth)}</td>"
                    f"<td>{e(a.get('authority'))}</td>"
                    f"<td>{e((a.get('status') or '').replace('_', ' '))}"
                    + (f" <span class='muted'>· {e(LEVEL[a['decision_level']][0])}"
                       + (f", {e(_day(a['committee_at']))}" if a.get("committee_at")
                          and a["id"] in due_ids else "") + "</span>"
                       if a.get("decision_level") in LEVEL else "") + "</td>"
                    f"<td>{e(until or '—')}"
                    + (f" <span class='warn'>{days} days left</span>" if days is not None
                       and days <= 14 else "")
                    + (" <span class='muted'>(closed)</span>" if until and days is None
                       else "") + "</td>"
                    f"<td>{e(num(a.get('objections')))}</td></tr>")

        head = ("<tr><th>Reference</th><th>Site</th><th>Authority</th><th>Stage</th>"
                "<th>Comments until</th><th>Objections</th></tr>")

        # ---------------------------------------------------- each site's story
        def when(a: dict) -> str:
            return max(a.get("decided_at") or "", a.get("validated_at") or "",
                       a.get("filed_at") or "")

        def step(a: dict, dated: bool = True) -> str:
            """"Appeal to Scottish Ministers PPA-230-2794: recalled by Ministers
            (received 31 Mar 2026)" — the date named for what it is."""
            status = a.get("status") or ""
            if status in ("granted", "denied", "determined") and a.get("decided_at"):
                day = ("decided", a["decided_at"])
            elif a.get("validated_at"):
                day = ("validated", a["validated_at"])
            elif a.get("filed_at"):
                day = ("received", a["filed_at"])
            else:
                day = None
            kinds_, statuses_, _ = said_at(site_of.get(a["id"]))
            kind = kinds_.get(a.get("permit_type") or "", "Application")
            eia = ({"yes": ", EIA required", "no": ", EIA not required"}
                   .get(a.get("eia_required") or "", ""))
            return (f"{kind} {a.get('permit_number') or ''}: "
                    f"{statuses_.get(status, status.replace('_', ' '))}{eia}"
                    + (f" ({day[0]} {_day(day[1])})" if day and dated else "")
                    ).replace("  ", " ")

        mine = {s["id"]: sorted([a for a in apps if site_of.get(a["id"]) == s["id"]],
                                key=lambda a: (when(a), a.get("permit_number") or ""))
                for s in sites}

        def stage(site: dict) -> str:
            if not planning:
                return STATUS_STAGE.get(site.get("status") or "", "other")
            held = mine[site["id"]]
            if any(a["id"] in live_ids for a in held):
                return "open"
            if any(a["id"] in due_ids for a in held):
                return "pending"
            decided = [a for a in held if a.get("status") in ("granted", "denied")]
            if decided:
                return "refused" if decided[-1]["status"] == "denied" else "granted"
            if held and all(a.get("permit_type") in ("pan", "eia_screening", "eia_scoping",
                                                     "s35_direction")
                            or (a.get("permit_type") == "dco" and a.get("status") == "notified")
                            for a in held):
                return "early"
            # no application says where it has got to: its own status does (D66i)
            return STATUS_STAGE.get(site.get("status") or "", "other")

        def mw(site: dict) -> float | None:
            v = site.get("grid_capacity_mw") or site.get("it_power_mw")
            return float(v) if isinstance(v, (int, float)) else None

        # a figure only forecast is still the figure a reader compares sites by:
        # shown where nothing current is held, and marked as a forecast (D66g)
        ahead = forecasts(conn, [s_["id"] for s_ in sites], MW_PROPS, hidden)
        # a site whose size is held now, even as a range with no single number
        held_now = {r["entity_id"] for r in _rows(conn, (
            "SELECT entity_id, claim_ids FROM current_values WHERE standing='current' "
            "AND kind='property' AND property IN (" + ",".join("?" for _ in MW_PROPS) + ")"),
            MW_PROPS) if set(json.loads(r["claim_ids"] or "[]")) - set(hidden)}

        def mw_shown(site: dict) -> tuple[float | None, str]:
            now = mw(site)
            if now is not None:
                return now, ""
            if site["id"] in held_now:
                # a figure held now as a range has no single number, and no
                # older forecast stands in for it (D66g)
                return None, ""
            later = next((ahead[site["id"]][p] for p in MW_PROPS
                          if ahead.get(site["id"], {}).get(p) is not None), None)
            return (later, "forecast") if later is not None else (None, "")

        def mw_cell(site: dict) -> str:
            v, how = mw_shown(site)
            return e(num(v)) + (f" <span class='chip'>{how}</span>" if how else "")

        def where_is(site: dict) -> str:
            """The authority that decides it, or, where none is followed, its place."""
            if planning or site.get("planning_authority"):
                return site.get("planning_authority") or ""
            county = site.get("county") or ""
            return ", ".join(x for x in (site.get("locality"), county, site.get("region"))
                             if x)

        def objections(site: dict) -> int:
            return sum(int(a.get("objections") or 0) for a in mine[site["id"]])

        points = []
        for s_ in sites:
            ll = latlon(s_.get("coordinates") or "")
            if ll:
                label, colour = STAGES[stage(s_)]
                points.append({"id": s_["id"], "name": s_["name"], "lat": ll[0], "lon": ll[1],
                               "stage": label, "colour": colour,
                               "url": f"site/{s_['id']}.html",
                               "authority": where_is(s_) or None})

        def legend() -> str:
            used = {stage(s_) for s_ in sites}
            return "<p class='legend'>" + "".join(
                f"<span><i class='dot' style='background:{c}'></i>{e(label)}</span>"
                for k, (label, c) in STAGES.items() if k in used) + "</p>"

        # ------------------------------------------------------------ front page
        # "us-data-centres" is "US data centres"
        named = scope.replace("-", " ")
        written_title, written_about = topic(store, cfg)
        title = written_title or (named[:2].upper() + named[2:]
                                  if re.match(r"\w{2}\b", named) else named.capitalize())
        about = written_about or sc.get("criteria") or ""
        claimed = [m for m in (mw(s_) for s_ in sites) if m]
        foreseen = [m for m, how in (mw_shown(s_) for s_ in sites) if m and how]
        bodies = [places[n]["appeals"] for n in sections]
        appeals = (", ".join(bodies[:-1]) + " and " + bodies[-1] if len(bodies) > 1
                   else bodies[0] if bodies else words["appeals"])
        records = words.get("records") or (f"the councils' planning portals, "
                                           f"{appeals}, the applicants' own documents")
        facts = [(len(sites), "sites"), (len(apps), "applications and appeals"),
                 (len(live), "open for representations now"),
                 (sum(int(a.get("objections") or 0) for a in apps),
                  "objections counted on the councils' pages")] if planning else [
            (len(sites), "sites")] + [
            (n, STAGES[k][0].lower()) for k in ("operating", "building", "planned", "stopped")
            if (n := sum(1 for s_ in sites if stage(s_) == k))]
        if claimed:
            facts.append((f"{num(round(sum(claimed)))} MW",
                          f"stated for {len(claimed)} of {len(sites)} sites"))
        if foreseen:
            facts.append((f"{num(round(sum(foreseen)))} MW",
                          f"forecast for {len(foreseen)} more"))
        index = [f"<h1>{e(title)}</h1><p class='lede'>{e(about.rstrip('.'))}. Every value is taken from "
                 f"a public record — {e(records)} — and quoted beside its link. "
                 + ("Deadlines move: check the authority's page before you act on one."
                    if planning else "A figure one source gives and no other confirms is "
                    "marked as such, and an aggregator's estimate is named as its own.")
                 + " AI research agents found and checked most of it: <a href='methods.html'>"
                 "how it was made</a> says who accepted what."
                 + (f" Found something wrong? {write_to(contact)}, naming the page, the "
                    "value and the source that shows it." if contact else "")
                 + "</p>",
                 "<div class='facts'>" + "".join(
                     f"<div class='fact'><b>{e(num(n) if isinstance(n, int) else n)}</b>"
                     f"<span>{e(what)}</span></div>" for n, what in facts) + "</div>",
                 (f"<p><a href='map.html'>See the {len(points)} sites with a published "
                  f"location on a map</a> · " if points else
                  "<p>No site here has a published location yet · ")
                 + "download <a href='sites.geojson'>sites.geojson</a>, "
                 "<a href='sites.csv'>sites.csv</a>"
                 + (" or <a href='applications.csv'>applications.csv</a>" if planning else "")
                 + f" ({e(licence)})</p>"]
        def listing(group: list[dict], h: str) -> list[str]:
            """What is open, what awaits a decision, and every site: for the whole
            scope, or for one nation's section of it."""
            ids = {s_["id"] for s_ in group}
            open_, waiting = ([a for a in live if site_of.get(a["id"]) in ids],
                              [a for a in due if site_of.get(a["id"]) in ids])
            out: list[str] = []
            if planning:
                out.append(f"<{h}>Open for representations now</{h}>")
                out.append(("<div class='wrap'><table>" + head
                            + "".join(app_row(a, 0) for a in open_) + "</table></div>")
                           if open_ else "<p class='muted'>No application for these sites is "
                           "open for representations on the authorities' pages we last "
                           "read.</p>")
                out.append(f"<{h}>Awaiting a decision</{h}>")
                out.append(("<div class='wrap'><table>" + head
                            + "".join(app_row(a, 0) for a in waiting) + "</table></div>")
                           if waiting else "<p class='muted'>None.</p>")
                out.append(f"<{h}>Sites ({len(group)})</{h}><div class='wrap'><table><tr><th>"
                           f"Site</th><th>Authority</th><th>Where it has got to</th><th>MW"
                           f"</th><th>Applications</th><th>Objections</th></tr>")
                for s_ in sorted(group, key=lambda x: x["name"] or ""):
                    latest = mine[s_["id"]][-1] if mine[s_["id"]] else None
                    out.append(
                        f"<tr><td><a href='site/{e(s_['id'])}.html'>{e(s_['name'])}</a></td>"
                        f"<td>{e(s_.get('planning_authority') or '—')}</td>"
                        f"<td>{e(step(latest) if latest else '—')}</td>"
                        f"<td>{mw_cell(s_)}</td><td>{len(mine[s_['id']])}</td>"
                        f"<td>{e(num(objections(s_)) if mine[s_['id']] else '—')}</td></tr>")
            else:
                out.append(f"<{h}>Sites ({len(group)})</{h}><div class='wrap'><table><tr><th>"
                           f"Site</th><th>Where</th><th>Status</th><th>MW</th>"
                           f"<th>Owner</th><th>Tenant</th></tr>")
                for s_ in sorted(group, key=lambda x: x["name"] or ""):
                    out.append(
                        f"<tr><td><a href='site/{e(s_['id'])}.html'>{e(s_['name'])}</a></td>"
                        f"<td>{e(where_is(s_) or '—')}</td>"
                        f"<td>{e(s_.get('status') or '—')}</td><td>{mw_cell(s_)}</td>"
                        f"<td>{e(s_.get('owner') or '—')}</td>"
                        f"<td>{e(s_.get('tenant') or '—')}</td></tr>")
            out.append("</table></div>")
            return out

        if sections:
            index.append("<p class='sections'>" + " · ".join(
                f"<a href='#{anchor(n)}'>{e(n)} "
                f"({sum(1 for s_ in sites if region_of[s_['id']] == n)})</a>"
                for n in sections) + "</p>")
            for n in sections:
                group = [s_ for s_ in sites if region_of[s_["id"]] == n]
                index.append(f"<h2 id='{anchor(n)}'>{e(n)}</h2><p class='muted'>"
                             f"{len(group)} sites. Appeals and call-ins go to "
                             f"{e(places[n]['appeals'])}.</p>")
                index.extend(listing(group, "h3"))
        else:
            index.extend(listing(sites, "h2"))
        put("index.html", str(title), "".join(index), 0)

        # ------------------------------------------------------------ the map
        unplaced = [s_ for s_ in sites if s_["id"] not in {p_["id"] for p_ in points}]
        whence = ("its earliest application's (PlanIt, from the council's record), its own "
                  "documents' grid reference, or, for a site already operating, its facility "
                  "record (PeeringDB)" if planning else "a permit's or a facility record's "
                  "own coordinates; an address is never turned into a point")
        body = (f"<h1>Where they are</h1><p class='lede'>Each pin is a site, at the point "
                f"a cited source publishes for it: {whence}. Each site's page says "
                f"which. The colour is where it has got to.</p>{legend()}"
                f"<div id='map' class='map'></div>"
                "<noscript><p class='muted'>The map needs JavaScript; every site is listed "
                "below and on the home page.</p></noscript>"
                "<div class='wrap'><table><tr><th>Site</th>"
                + (f"<th>{e(sited.section_label or by)}</th>" if sections else "")
                + "<th>Authority</th><th>Where it has got to</th><th>Latitude, longitude</th>"
                "</tr>"
                + "".join(f"<tr><td><a href='{e(p_['url'])}'>{e(p_['name'])}</a></td>"
                          + (f"<td>{e(region_of.get(p_['id']))}</td>" if sections else "")
                          + f"<td>{e(p_['authority'] or '—')}</td><td>{e(p_['stage'])}</td>"
                          f"<td>{p_['lat']:.5f}, {p_['lon']:.5f}</td></tr>"
                          for p_ in sorted(points, key=lambda x: (
                              sections.index(region_of[x["id"]]) if sections else 0,
                              x["name"])))
                + "</table></div>"
                + ((f"<h2>Location not published ({len(unplaced)})</h2><p class='muted'>"
                    + ("No application for these sites has" if planning else
                       "No source read for these sites has")
                    + " a published point, so none is guessed.</p><ul>" + "".join(
                        f"<li><a href='site/{e(x['id'])}.html'>{e(x['name'])}</a></li>"
                        for x in sorted(unplaced, key=lambda x: x["name"])) + "</ul>")
                   if unplaced else "")
                + MAP_JS % (_script_json(points), "map"))
        put("map.html", "Map", body, 0, head=LEAFLET)

        if uk:
            put("companies.html", "Who is behind them",
                companies_page(conn, linked, chains, hidden), 0)

        # the vote that decided each application, by its (canonical) id: a
        # view's edge column holds only the other end's name
        decided_by = {r["entity_id"]: r["object_id"] for r in _rows(conn, (
            "SELECT entity_id, object_id FROM current_values WHERE type='permit' "
            "AND kind='relation' AND property='decided_in' AND standing='current'"))}
        if uk:
            put("representatives.html", "How their representatives voted",
                representatives_page(holders, held_votes, asked,
                                     {decided_by[a["id"]]: a for a in apps
                                      if a["id"] in decided_by}, built,
                                     nation=nation, sections=sections), 0)
        # every value those pages quote cites its source: each vote, each
        # member's recorded decision, each question and answer, each person
        quoted = claims_of(*held_votes, *asked, *(s_.get("answer") for s_ in asked))
        quoted |= {c for v in held_votes for c in v["cast_claims"]}
        shown = {p for v in held_votes for p in v["casts"]} | {
            s_.get(k) for s_ in asked for k in ("made_by_id",)} | {
            (s_.get("answer") or {}).get("made_by_id") for s_ in asked}
        quoted |= claims_of(*(holders[p] for p in shown if p in holders))
        for row in sources_for(conn, quoted, hidden):
            cited[row["url"]] = row

        # ------------------------------------------------------------ site pages
        for s_ in sites:
            held = mine[s_["id"]]
            ev = evidence(s_["id"])
            read_theirs = any(r["source_type"] == "management_statement" for r in ev)
            core = {"grid_capacity_mw", "floorspace_m2", "height_m", "backup_generators",
                    "backup_fuel", "water_use", "heat_reuse", "jobs_operational", "capex"}
            claim_rows = []
            # the developer's-figures table is a planning page's: built only where
            # it is shown, so nothing unshown is counted as quoted (D66g)
            for prop, label in (CLAIMS if planning else []):
                rs = [r for r in ev if r["property"] == prop]
                if not rs and prop not in core:
                    continue
                if not rs:
                    claim_rows.append(
                        f"<tr><td>{e(label)}</td><td class='unstated'>"
                        + ("not stated in the documents read" if read_theirs
                           else "not yet read") + "</td><td></td></tr>")
                    continue
                # the latest said first, however precisely each source is dated, so
                # the figure the front page shows is quoted here (D66g)
                rs.sort(key=lambda r: start_bound(r.get("published_at")) or "", reverse=True)
                rs.sort(key=lambda r: r["standing"] != "current")
                for r in rs[:2]:
                    standing = STANDING.get(r["standing"], r["standing"])
                    # the view's value is already written with its unit ("24 m")
                    shown = shown_value(prop, r["value"])
                    claim_rows.append(
                        f"<tr><td>{e(label)}</td><td>{e(shown)}"
                        + (f" <span class='chip'>{e(standing)}</span>" if standing else "")
                        + f"</td><td>{said(r)}</td></tr>")
            leads = [d for d in open_deferred(store, s_["id"])
                     if d.reason == "unread_source" and d.id not in hidden]
            eia = [a for a in held if a.get("eia_required")]
            here = latlon(s_.get("coordinates") or "")
            label, colour = STAGES[stage(s_)]
            applicants = sorted({a["applicant"] for a in held if a.get("applicant")})
            parts = [f"<h1>{e(s_['name'])}</h1><p class='lede'>"
                     f"{e(where_is(s_))}"
                     + (f" · applicant: {e(', '.join(applicants))}" if applicants else "")
                     + "</p>"]
            for org in behind.get(s_["id"], []):
                ups = chains.get(org, [])
                if len(ups) > 1:
                    parts.append(f"<p>Behind {e(ups[0]['name'])}: "
                                 + " → ".join(e(c["name"]) for c in ups[1:])
                                 + " (<a href='../companies.html'>who is behind them</a>)</p>")
            if held:
                parts.append(f"<p class='step'><i class='dot' style='background:{colour}'>"
                             f"</i><b>{e(label)}.</b> Latest: {e(step(held[-1]))}.</p>")
            if not planning:
                parts.append(f"<p class='step'><i class='dot' style='background:{colour}'>"
                             f"</i><b>{e(label)}.</b></p>" + told(s_["id"], ev))
                parts.append(who_represents(s_, holders, held_votes) if uk and seats_of(s_)
                             else "")
            if planning:
                parts.append("<h2>What the developer says</h2><p class='muted'>In the words of the "
                             "application's own documents. A developer's figures are its own "
                             "claims, not findings; a forecast is marked as one.</p>"
                             "<div class='wrap'><table><tr><th>What</th><th>Stated</th><th>The "
                             "words, and where</th></tr>" + "".join(claim_rows) + "</table></div>")
            if leads:
                # a council hands a document only to the session that listed it,
                # so the link is the documents tab, where a reader can open it
                parts.append("<h2>Documents not yet read</h2><p class='muted'>Listed on the "
                             "council's portal, and still to be read for this page.</p><ul>"
                             + "".join(f"<li><a href='{e(_listing(d.text) or d.source_url)}'>"
                                       f"{e(d.text.split(', open it from')[0])}</a></li>"
                                       for d in leads[:12]) + "</ul>")
            if eia:
                parts.append("<h2>Environmental impact assessment</h2><ul>" + "".join(
                    f"<li>{e(said_at(s_['id'])[0].get(a.get('permit_type') or '', 'Application'))} "
                    f"<a href='../application/{e(a['id'])}.html'>{e(a.get('permit_number'))}"
                    f"</a> ({e(a.get('authority'))}): EIA "
                    f"{'required' if a['eia_required'] == 'yes' else 'not required'}"
                    + (f", {e(_day(a['decided_at']))}" if a.get("decided_at") else "")
                    + "</li>" for a in eia) + "</ul>"
                    + (f"<p class='muted'>{e(said_at(s_['id'])[2]['direction'])} overrides a "
                       "council's opinion.</p>" if len({a['eia_required'] for a in eia}) > 1
                       else ""))
            if planning:
                parts.append("<h2>Every step</h2>" + (("<ol class='timeline'>" + "".join(
                    f"<li>{e(_day(when(a)) or 'undated')}: <a href='../application/"
                    f"{e(a['id'])}.html'>{e(step(a, dated=False))}</a></li>" for a in held)
                    + "</ol><div class='wrap'><table>" + head
                    + "".join(app_row(a, 1) for a in held) + "</table></div>")
                    if held else "<p class='muted'>None held yet.</p>"))
                parts.append(who_represents(s_, holders, held_votes))
            head_extra = ""
            if here:
                parts.append("<h2>Where</h2><div id='map' class='map small'></div>"
                             + MAP_JS % (_script_json([{
                                 "name": s_["name"], "lat": here[0], "lon": here[1],
                                 "stage": label, "colour": colour, "url": "#"}]), "map"))
                head_extra = LEAFLET
            parts.append("<h2>Everything else we hold</h2>"
                         + value_table(s_["id"], skip={p for p, _ in CLAIMS} if planning else
                                       {p for p, _ in SERIES + ROLES}))
            put(f"site/{s_['id']}.html", s_["name"], "".join(parts), 1, head=head_extra)

        for a in apps:
            readings = _rows(conn, (
                "SELECT c.id AS claim, c.property, json_extract(c.value, '$.value') AS value, "
                "c.valid_from, s.url, s.url_raw AS href, s.domain FROM claims c "
                "JOIN events e ON e.id = c.event_id "
                "JOIN sources s ON s.id = e.source_id WHERE c.entity_id = :id "
                "AND c.status = 'merged' AND c.property IN ('comments_until', "
                "'neighbour_consultation_expires', 'advert_expires', 'committee_at', "
                "'determination_deadline', 'status', 'objections', 'representations') "
                "ORDER BY c.property, COALESCE(c.valid_from, c.recorded_at)"), {"id": a["id"]})
            hist = "".join(
                f"<tr><td>{e(r['property'].replace('_', ' '))}</td><td>{e(r['value'])}</td>"
                f"<td>{e(r['valid_from'] or '')}</td><td><a href='{e(r.get('href') or r['url'])}'>"
                f"{e(r['domain'])}</a></td></tr>" for r in readings
                if r["valid_from"] and r["claim"] not in hidden)
            decided_in = [v for v in held_votes if v["id"] == decided_by.get(a["id"])]
            if decided_in:
                # its motion and amendment are quoted on this page, and only they (D66g)
                for r in _rows(conn, "SELECT claim_ids FROM current_values WHERE "
                               "entity_id = ? AND property IN ('motion', 'amendment') "
                               "AND standing = 'current'", (decided_in[0]["id"],)):
                    shown_claims.update(c for c in json.loads(r["claim_ids"] or "[]")
                                        if c not in hidden)
            body = (f"<h1>{e(a.get('permit_number') or a['name'])}</h1>"
                    f"<p class='lede'>{e(a['name'])}</p>"
                    f"<p class='step'>{e(step(a))}.</p>"
                    + (f"<p><a href='{e(a['docket_url'])}'>The authority's own page</a></p>"
                       if a.get("docket_url") else "")
                    + (f"<p>Who decides it: {e(LEVEL[a['decision_level']][1])}.</p>"
                       if a.get("decision_level") in LEVEL else "")
                    + ("<h2>The committee's vote</h2>"
                       + committee_vote(decided_in[0], holders, None, depth=1)
                       if decided_in else "")
                    + "<h2>What we hold</h2>" + value_table(a["id"])
                    + (("<h2>Every reading, dated</h2><p class='muted'>Deadlines and counts "
                        "as each reading of the authority's page gave them.</p><div "
                        "class='wrap'><table><tr><th>What</th><th>Value</th><th>Read on"
                        "</th><th>Source</th></tr>" + hist + "</table></div>") if hist else ""))
            put(f"application/{a['id']}.html", a.get("permit_number") or a["name"], body, 1)

        src = "".join(
            f"<tr><td><a href='{e(r.get('href') or u)}'>{e(r['domain'] or u)}</a></td>"
            f"<td>{e(r['source_type'].replace('_', ' '))}</td><td>{e(r['publisher'] or '')}"
            f"</td><td>{e(r['published_at'] or '')}</td></tr>"
            for u, r in sorted(cited.items()))
        hosts = {urlsplit(u).netloc for u in cited}
        credit = "".join(f"<p class='muted'>{e(line)}</p>" for host, line in
                         ATTRIBUTION.items() if host in hosts)
        put("sources.html", "Sources", "<h1>Sources</h1><div class='wrap'><table><tr><th>"
            "Source</th><th>Type</th><th>Publisher</th><th>Published</th></tr>" + src
            + "</table></div>" + credit, 0)

        # ------------------------------------------------- what it cost (D60)
        from .footprint import footprint
        # a sectioned site was worked through its nations' scopes: their runs are its cost
        from .brief import parse_where

        def clauses(where: list[str]) -> set:
            """A scope's clauses as its members are matched: `region = england` is
            `region=England`, as `brief._matches` reads them."""
            def fold(v):
                return v.casefold() if isinstance(v, str) else v
            return {(f, op, tuple(sorted(fold(x) for x in v)) if isinstance(v, list)
                     else fold(v))
                    for f, op, v in (parse_where(w) for w in where)}
        nations = [clauses([*(sc.get("where") or []), f"{by}={n}"]) for n in sections]
        def plain(s: dict) -> bool:
            """A scope that is its query alone: no anchor, no listed ids."""
            return not s.get("anchor") and not s.get("ids")
        # only a scope that is its query alone is the sum of its sections' scopes
        worked = [w["name"] for w in watch_list(store) if plain(sc) and w["name"] != scope
                  and w["type"] == sc.get("type") and clauses(w["where"]) in nations
                  and plain(scope_get(store, schema, w["name"]))
                  # a scope worked only through local-only channels is the person's
                  # alone, and so is what working it cost (D66)
                  and not ((ch := _channels(store, w["name"]))
                           and all(c.get("local_only") for c in ch))]
        # a public page carries no run kept local (D66)
        fp = footprint(store, scope, also=worked, public=True)
        checked = who_checked(conn, shown_claims)
        put("methods.html", "How it was made", made_page(checked, contact)
            + methods_page(fp), 0)

        # ------------------------------------------------------------ as data
        by_id = {s_["id"]: s_ for s_ in sites}
        put_data("sites.geojson", json.dumps({
            "type": "FeatureCollection", "name": scope, "licence": licence,
            "attribution": "analects; each site's point is one a cited source publishes: "
                           + (whence.replace(" (PlanIt, from the council's record)",
                                             " (PlanIt)") if planning else whence),
            "features": [{"type": "Feature",
                          "geometry": {"type": "Point", "coordinates": [p_["lon"], p_["lat"]]},
                          "properties": {"name": p_["name"], "authority": p_["authority"],
                                         "stage": p_["stage"], "page": p_["url"],
                                         "mw": mw_shown(by_id[p_["id"]])[0],
                                         "mw_standing": (mw_shown(by_id[p_["id"]])[1]
                                                         or "stated") if mw_shown(
                                                             by_id[p_["id"]])[0] else None,
                                         **({"applications": len(mine[p_["id"]])}
                                            if planning else {})}}
                         for p_ in sorted(points, key=lambda x: x["name"])]},
            indent=1, ensure_ascii=False) + "\n")
        out = io.StringIO()
        cols = ["reference", "site", "authority", "type", "status", "filed_at",
                "validated_at", "decided_at", "comments_until", "determination_deadline",
                "eia_required", "representations", "objections", "supporting",
                "coordinates", "authority_page"]
        w = csv.writer(out, lineterminator="\n")
        w.writerow(cols)
        for a in sorted(apps, key=lambda a: (a.get("for") or "", when(a))):
            w.writerow([_plain(v) for v in (
                        a.get("permit_number"), a.get("for"), a.get("authority"),
                        a.get("permit_type"), a.get("status"), a.get("filed_at"),
                        a.get("validated_at"), a.get("decided_at"), a.get("comments_until"),
                        a.get("determination_deadline"), a.get("eia_required"),
                        a.get("representations"), a.get("objections"), a.get("supporting"),
                        a.get("coordinates"), a.get("docket_url"))])
        if planning:
            put_data("applications.csv", out.getvalue())
        # every site, one row each, its values as the site's own view holds them
        out = io.StringIO()
        cols = ["name", "status", "country", "region", "county", "locality",
                "planning_authority", "coordinates", "it_power_mw", "grid_capacity_mw",
                "compute_h100e", "capex", "developer", "operator", "owner", "tenant",
                *(f"{p}_forecast" for p in MW_PROPS), "applications", "page"]
        w = csv.writer(out, lineterminator="\n")
        w.writerow(cols)
        for s_ in sorted(sites, key=lambda x: x["name"] or ""):
            w.writerow([_plain(s_.get(c)) for c in cols[:-2 - len(MW_PROPS)]]
                       + [_plain(ahead.get(s_["id"], {}).get(p)) for p in MW_PROPS]
                       + [len(mine[s_["id"]]), f"site/{s_['id']}.html"])
        put_data("sites.csv", out.getvalue())
    finally:
        conn.close()

    for rel, text in written.items():
        f = dest / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    (dest / "site.json").write_text(json.dumps(
        {"scope": scope, "built": built, "licence": licence, "sites": len(sites),
         "applications": len(apps), "open_for_comment": len(live),
         "located": len(points), "planning": planning,
         "footprint": {"runs": fp["coverage"]["runs"], "disclosed": fp["coverage"]["disclosed"],
                       "energy_wh": fp["total"]["energy_wh"], "co2_g": fp["total"]["co2_g"],
                       "water_l": fp["total"]["water_l"], "method": fp["method"]["version"]}},
        indent=2))
    return {"dir": str(dest), "pages": len(written), "sites": len(sites),
            "applications": len(apps), "open_for_comment": len(live),
            "located": len(points), "contact": contact}


#: The figures a site's size is read by, in order of preference.
MW_PROPS = ("grid_capacity_mw", "it_power_mw")


def forecasts(conn, ids: list[str], props: tuple[str, ...],
              hidden: set[str] = frozenset()) -> dict[str, dict[str, float | None]]:
    """Each entity's latest forecast for each property, on its public evidence only:
    a forecast some of whose sources are kept local stands on the rest, dated by
    them, and one with none left is not shown (D66, D66g)."""
    rows: list[dict] = []
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        marks = ",".join("?" for _ in part)
        pm = ",".join("?" for _ in props)
        rows += _rows(conn, (
            f"SELECT cv.entity_id, cv.property, cv.value_num, cv.claim_ids "
            f"FROM current_values cv WHERE cv.standing='projection' AND cv.kind='property' "
            f"AND cv.entity_id IN ({marks}) AND cv.property IN ({pm})"), (*part, *props))
    claims = {c for r in rows for c in json.loads(r["claim_ids"] or "[]")} - set(hidden)
    said: dict[str, tuple[str, float | None]] = {}
    listed = sorted(claims)
    for i in range(0, len(listed), 500):
        part = listed[i:i + 500]
        marks = ",".join("?" for _ in part)
        for c in _rows(conn, f"SELECT id, recorded_at, value FROM claims "
                             f"WHERE id IN ({marks})", tuple(part)):
            v = json.loads(c["value"] or "{}").get("value")
            # a date a source gives as 2026-Q1 compares by the first day it can mean
            said[c["id"]] = (start_bound(c["recorded_at"]) or "",
                             float(v) if isinstance(v, (int, float)) else None)
    ranked = []
    for r in rows:
        public = [said[c] for c in json.loads(r["claim_ids"] or "[]") if c in said]
        if public:
            # its date and its figure are its latest public claim's own: a value
            # a kept-local claim gave the group is never shown (D66)
            ranked.append((max(public, key=lambda x: x[0]), r))
    out: dict[str, dict[str, float | None]] = {}
    # the latest said is the developer's word now; kept even as a range with no
    # single figure (None), so an older single figure is never shown in its place
    for (_, value), r in sorted(ranked, key=lambda x: x[0][0], reverse=True):
        out.setdefault(r["entity_id"], {}).setdefault(r["property"], value)
    return out


#: Who let a value onto the page, as the review log records it (D44), in the
#: words a reader needs.
CHECKED = [("person", "accepted by a person, named by id or decided in the review queue"),
           ("agent", "accepted by an AI agent, named by id or decided in the review queue"),
           ("unrecorded", "accepted by id or in the review queue, by someone analects did not "
                          "record"),
           ("policy", "let through in a batch under the write policy, which this graph's "
                      "own settings decide; nobody looked at each one"),
           ("import", "read by an importer straight from its publisher's own record"),
           ("other", "accepted before analects recorded who accepted what, or with an entity "
                     "once that was confirmed")]


def who_checked(conn, claim_ids: set[str]) -> dict[str, int]:
    """How many of the claims a site quotes each kind of review let through: the
    latest merge recorded for each (D44, D66g)."""
    ids = sorted(claim_ids)
    last: dict[str, tuple[str, str]] = {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        marks = ",".join("?" for _ in part)
        for r in _rows(conn, (
                f"SELECT target_id, actor, via FROM reviews WHERE target_table='claims' "
                f"AND action='merged' AND target_id IN ({marks}) ORDER BY created_at"),
                tuple(part)):
            last[r["target_id"]] = (r["actor"], r["via"])
    counts = {k: 0 for k, _ in CHECKED}
    for c in ids:
        actor, via = last.get(c, ("", ""))
        # how a row was chosen comes first: a batch a person started was still
        # chosen by the policy or the importer, not looked at one by one
        kind = ("import" if via == "import" else "policy" if via == "policy"
                else ("person" if actor == "user" else "agent" if actor == "agent"
                      else "unrecorded") if via in ("named", "queue") else "other")
        counts[kind] += 1
    return counts


def made_page(checked: dict[str, int], contact: str | None) -> str:
    """Who found the values and who let each one onto the site (D66g)."""
    total = sum(checked.values())
    out = ["<h1>How it was made</h1><p class='lede'>AI research agents read the public "
           "records, the applicants' documents and the press, and proposed each value with "
           "the exact words that support it. A value reaches this site only once it has "
           "been accepted, and each page shows its quote and links its source, so any of "
           "them can be checked by anyone.</p>"]
    if total:
        out.append(f"<h2>Who accepted what</h2><p>Of the {num(total)} values quoted on the "
                   "site and application "
                   "pages:</p><ul>" + "".join(
                       f"<li><b>{num(checked[k])}</b> ({checked[k] / total:.0%}) were {e(words)}"
                       "</li>" for k, words in CHECKED if checked.get(k)) + "</ul>")
    out.append("<p>An agent can misread a page, and a council's record can be wrong or "
               "out of date. Where sources disagree, both are shown and the value is marked "
               "disputed; a figure the developer only forecasts is marked as a forecast.")
    out.append(f" Found something wrong? {write_to(contact)}, naming the page, the value "
               "and the source that shows it.</p>" if contact else "</p>")
    return "".join(out)


REGISTER = "https://find-and-update.company-information.service.gov.uk/company/{}"


def _value(conn, entity: str, prop: str, hidden: set[str] = frozenset()) -> Any:
    got = current(conn, entity, prop, hidden=hidden)
    return got[0]["value"] if got else None


def controllers(conn, org: str, hidden: set[str] = frozenset()) -> list[dict]:
    """The companies an organisation's control record names now (D61): what the
    graph believes on the day the site is built, with neither the edge nor the
    company kept local."""
    return [{"id": r["object_id"], "name": r["object_name"], "attributes": r["attributes"]}
            for r in current(conn, org, "controlled_by", kind="relation", hidden=hidden)]


def chain_of(conn, org: str, hidden: set[str] = frozenset()) -> list[dict]:
    """A company and the companies above it, as far as the register goes: a
    company controlled by two stops there, and names both."""
    out, seen, at = [], set(), org
    while at and at not in seen and len(out) < 10:
        seen.add(at)
        up = controllers(conn, at, hidden)
        out.append({"id": at, "name": name_of(conn, at),
                    "number": _value(conn, at, "companies_house_id", hidden),
                    "control": up[0]["attributes"] if len(up) == 1 else {}})
        if len(up) != 1:
            if len(up) > 1:
                out.append({"id": None, "number": None, "control": {},
                            "name": " and ".join(u["name"] for u in up)})
            break
        at = up[0]["id"]
    return out


def sites_behind(conn, sites: list[str], orgs: set[str],
                 hidden: set[str] = frozenset()) -> dict[str, list[str]]:
    """For each site, the companies behind it: its permits' applicants, then its
    developer, operator and owner (scopes.BEHIND)."""
    from .scopes import BEHIND
    edges = {e for _, e in BEHIND} | {"for"}
    rows = [r for r in conn.execute(
        "SELECT entity_id, type, property, object_id, claim_ids FROM current_values "
        f"WHERE kind='relation' AND standing='current' AND property IN "
        f"({','.join('?' for _ in edges)})", tuple(sorted(edges))).fetchall()
        if any(c not in hidden for c in json.loads(r[4] or "[]"))]
    permit_site = {r[0]: r[3] for r in rows if r[2] == "for" and r[1] == "permit"}
    out: dict[str, list[str]] = {s: [] for s in sites}
    for subject, type_, edge, obj, _ in rows:
        if (type_, edge) not in BEHIND:
            continue
        site = permit_site.get(subject) if edge == "applicant" else subject
        if site in out and obj in orgs and obj not in out[site]:
            out[site].append(obj)
    return out


CONTROL_WORDS = {"shares": "owns {} of the shares", "votes": "holds {} of the votes"}


def _control_words(attrs: dict) -> str:
    bands = {"25-50": "over 25%", "50-75": "over 50%", "75-100": "75% or more"}
    words = [CONTROL_WORDS[k].format(bands.get(attrs[k], attrs[k]))
             for k in ("shares", "votes") if attrs.get(k)]
    if attrs.get("appoints_directors"):
        words.append("appoints the directors")
    if attrs.get("significant_influence"):
        words.append("has significant influence")
    return ", ".join(words)


def companies_page(conn, linked: list[dict],
                   chains: dict[str, list[dict]], hidden: set[str]) -> str:
    """Who is behind each company a site names: its chain of controlling companies,
    as the register records it. People are counted, never named (D61)."""
    def link(c: dict) -> str:
        return (f"<a href='{e(REGISTER.format(c['number']))}'>{e(c['name'])}</a>"
                if c.get("number") else e(c["name"]))

    def people(org: str | None) -> str:
        if not org:
            return ""
        n = _value(conn, org, "individual_controllers", hidden)
        if n is None:
            on_register = _value(conn, org, "companies_house_id", hidden)
            return ("<span class='unstated'>not yet read</span>" if on_register else
                    "<span class='unstated'>registered outside the UK: not read</span>")
        if not n:
            return "none listed"
        what = sorted({r["value"] for r in current(conn, org, "individual_control",
                                                    hidden=hidden)})
        number = _value(conn, org, "companies_house_id", hidden)
        named = (f" — <a href='{e(REGISTER.format(number))}/persons-with-significant-control'>"
                 "named on the register</a>" if number else "")
        return (f"{n} individual{'s' if n != 1 else ''}"
                + (f" ({e('; '.join(what))})" if what else "") + named)

    out = ["<h1>Who is behind them</h1><p class='lede'>A planning application names a "
           "company, often one set up for the one site. The company register says which "
           "company controls it, and which controls that. Each step below is the "
           "register's own control record, linked. Where the register lists a person as "
           "having significant control, this page says how many and what control, and "
           "links to the register, which names them: this site names no one.</p>"]
    read = [o for o in linked if chains.get(o["id"]) and chains[o["id"]][0].get("number")]
    unread = [o for o in linked if o not in read]
    tops: dict[str, list[dict]] = {}
    for o in read:
        tops.setdefault(chains[o["id"]][-1]["name"], []).append(o)
    for top, orgs in sorted(tops.items()):
        out.append(f"<h2>{e(top)}</h2><div class='wrap'><table><tr><th>Company</th>"
                   "<th>Controlled by</th><th>People with significant control</th></tr>")
        shown: set[str] = set()
        for o in orgs:
            for i, c in enumerate(chains[o["id"]]):
                if not c["id"] or c["id"] in shown:
                    continue
                shown.add(c["id"])
                nxt = chains[o["id"]][i + 1] if i + 1 < len(chains[o["id"]]) else None
                out.append(f"<tr><td>{link(c)}</td><td>"
                           + (f"{link(nxt)}" + (f" ({e(_control_words(c['control']))})"
                                                if c["control"] else "") if nxt else "—")
                           + f"</td><td>{people(c['id'])}</td></tr>")
        out.append("</table></div>")
        siblings = _siblings(conn, {c["id"] for o in orgs for c in chains[o["id"]]
                                             if c["id"]}, {o["id"] for o in linked}, hidden)
        if siblings:
            out.append("<p>Controlled from the same place, with no application found yet: "
                       + ", ".join(link(s) for s in siblings) + ".</p>")
    if unread:
        out.append("<h2>Not yet traced</h2><p class='muted'>Named by a site, and not yet "
                   "matched to one company on the register.</p><ul>"
                   + "".join(f"<li>{e(o['name'])}</li>" for o in unread) + "</ul>")
    return "".join(out)


def _siblings(conn, family: set[str], linked: set[str], hidden: set[str]) -> list[dict]:
    """Companies controlled from inside a chain that no site names: siblings."""
    marks = ",".join("?" for _ in family)
    out = []
    for (org,) in conn.execute(
            "SELECT DISTINCT entity_id FROM current_values WHERE kind='relation' AND "
            f"property='controlled_by' AND standing='current' AND object_id IN ({marks})",
            tuple(family)).fetchall():
        if org in linked or org in hidden or org in family:
            continue
        if any(c["id"] in family for c in controllers(conn, org, hidden)):
            out.append({"id": org, "name": name_of(conn, org),
                        "number": _value(conn, org, "companies_house_id", hidden)})
    return sorted(out, key=lambda s: s["name"])


def _range(band: dict, fmt) -> str:
    return f"{fmt(band['low'])}–{fmt(band['high'])}"


def methods_page(fp: dict) -> str:
    """What making this cost, as each run disclosed it and as ranges (D60).
    Runs are named by what they were, never by who ran them."""
    from .footprint import _g, _l, _tok, _wh, span
    cov, tot = fp["coverage"], fp["total"]
    out = ["<h2>What it cost to make this</h2><p class='lede'>This data about data centres "
           "was gathered by AI research agents, which run in data centres. Each run says "
           "what it used — how many tokens the model read and wrote, and how it knows — "
           "and the figures below turn that into energy, carbon and water. They are "
           "estimates with wide ranges: no AI company publishes what a token costs, so "
           "the figures rest on the open estimates cited at the foot of this page. analects "
           "cannot check what a run says it used.</p>"]
    if not cov["runs"]:
        out.append("<p class='muted'>No run that made this data has said what it used "
                   "yet.</p>")
        return "".join(out)
    research, tooling = fp["parts"]["research"], fp["parts"]["tooling"]
    facts = [(str(research["runs"]), "research runs"),
             (_range(research["energy_wh"], _wh), "of electricity"),
             (_range(research["co2_g"], _g), "CO2e"),
             (_range(research["water_l"], _l), "of water")]
    out.append("<div class='facts'>" + "".join(
        f"<div class='fact'><b>{e(n)}</b><span>{e(what)}</span></div>" for n, what in facts)
        + "</div>")
    out.append(f"<p>For the research runs, the central estimate is "
               f"{e(_wh(research['energy_wh']['central']))}, "
               f"{e(_g(research['co2_g']['central']))} CO2e and "
               f"{e(_l(research['water_l']['central']))} of water.")
    if cov["unknown"]:
        out.append(f" {cov['disclosed']} of {cov['runs']} runs gave token counts; "
                   f"{len(cov['unknown'])} could not see theirs and said so, and are "
                   "counted as runs and given no numbers.")
    out.append("</p>")
    if fp.get("extrapolated"):
        x = fp["extrapolated"]
        out.append(f"<p class='muted'>If the {x['runs']} run(s) that could not say were like "
                   f"the median run that did, they would add about {e(_wh(x['energy_wh']))} "
                   "— an extrapolation, not a count, and not in the figures above.</p>")
    if tooling["runs"]:
        out.append(f"<p><b>Not in the figures above:</b> the working session that ran "
                   f"these research runs and recorded what they found also built the "
                   f"software that does it, and the two cannot be told apart. It used "
                   f"{e(_range(tooling['energy_wh'], _wh))} of electricity (central "
                   f"{e(_wh(tooling['energy_wh']['central']))}) and "
                   f"{e(_range(tooling['co2_g'], _g))} CO2e, mostly on the building. "
                   f"With it, the whole comes to {e(_range(tot['energy_wh'], _wh))} (central "
                   f"{e(_wh(tot['energy_wh']['central']))}).</p>")
    if fp.get("rejected"):
        out.append(f"<p>Of it, {e(span(fp['rejected']['energy_wh']))} went on "
                   f"{fp['rejected']['runs']} run(s) whose work was later rejected: the "
                   "energy was used all the same.</p>")
    t = fp["tokens"]
    out.append("<h2>Why most of it is reading</h2><p>An agent reads its whole working "
               "context again at every step, so it reads far more than it writes: here "
               f"{e(_tok(sum(t[k] or 0 for k in ('input', 'cached_input', 'cache_write'))))} "
               f"tokens read against {e(_tok(t['output'] or 0))} written. Most of what it "
               "reads comes from a "
               "cache, which costs much less than reading afresh — how much less nobody "
               "outside the companies knows, which is most of the width of the ranges.</p>")
    out.append("<div class='wrap'><table><tr><th>Counted by</th><th>Energy</th><th>CO2e"
               "</th><th>Water</th></tr>")
    for label, part in (("What the model wrote (EcoLogits)", fp["floor"]),
                        ("What the model read (analects' own estimate)", fp["input_term"]),
                        ("Together", tot)):
        out.append(f"<tr><td>{e(label)}</td><td>{e(span(part['energy_wh']))}</td>"
                   f"<td>{e(span(part['co2_g'], _g))}</td>"
                   f"<td>{e(span(part['water_l'], _l))}</td></tr>")
    out.append("</table></div>")
    out.append("<h2>The runs</h2><div class='wrap'><table><tr><th>When</th><th>Run</th>"
               "<th>Model</th><th>How it knows</th><th>Read afresh</th><th>Read from cache"
               "</th><th>Written to cache</th><th>Written</th><th>Searches</th><th>Pages"
               "</th></tr>")
    for run in fp["runs"]:
        when = (run["started_at"] or run["recorded_at"] or "")[:10]
        for m in run["models"]:
            tk = m["tokens"]
            cell = lambda v: e(_tok(v)) if v is not None else "—"     # noqa: E731
            out.append(f"<tr><td>{e(when)}</td><td>{e(run['label'] or 'a research run')}"
                       + (" (work rejected)" if run["work"] == "rejected" else "")
                       + (" (mostly building the software)" if run["part"] == "tooling"
                          else "")
                       + f"</td><td>{e(m['model'])}</td><td>{e(m['known'])}"
                       + (f"<br><span class='muted'>{e(m['basis'])}</span>" if m["basis"]
                          else "")
                       + f"</td><td>{cell(tk['input'])}</td><td>{cell(tk['cached_input'])}"
                       f"</td><td>{cell(tk['cache_write'])}</td><td>{cell(tk['output'])}</td>"
                       f"<td>{cell(m['web_searches'])}</td><td>{cell(m['page_fetches'])}"
                       "</td></tr>")
    out.append("</table></div>")
    notes = [(r["label"] or "a run", m["note"]) for r in fp["runs"] for m in r["models"]
             if m.get("note")]
    stand = sorted({(m["model"], m["floor"]["stand_in"]["as"], m["floor"]["stand_in"]["why"])
                    for r in fp["runs"] for m in r["models"]
                    if m["floor"].get("stand_in")})
    meth = fp["method"]
    c_in = meth["input"]
    out.append("<h2>How it is worked out</h2><ul>"
               f"<li><b>What the model wrote</b> is counted by <a href='https://ecologits.ai/'>"
               f"EcoLogits</a> {e(meth['ecologits'] or '')}, an open method from the "
               "CodeCarbon non-profit. It does not count what a model reads yet.</li>"
               f"<li><b>What the model read</b> is analects' own estimate: "
               f"{c_in['fresh']['low']}–{c_in['fresh']['high']} Wh per million tokens read "
               f"afresh, a token read from a cache at "
               f"{c_in['cached']['share_of_fresh']['low']:.0%}–"
               f"{c_in['cached']['share_of_fresh']['high']:.0%} of that, and one written "
               f"to a cache at {c_in['cache_write']['share_of_fresh']['central']:.0%}.</li>"
               "<li>Both use EcoLogits' figures for each provider's data centres and grid "
               "(overhead, cooling water, the grid's carbon and water).</li>")
    for model, as_, why in stand:
        out.append(f"<li>EcoLogits has no size for {e(model)}, so it is counted as "
                   f"{e(as_)}: {e(why)}</li>")
    out.append("<li>Not counted: " + e("; ".join(fp["not_counted"])) + ".</li></ul>")
    if notes:
        out.append("<p class='muted'>" + "<br>".join(f"{e(label)}: {e(n)}"
                                                      for label, n in notes) + "</p>")
    out.append("<h2>Where the figures come from</h2><div class='wrap'><table><tr><th>"
               "Source</th><th>What it says</th></tr>")
    by_url: dict[str, list[dict]] = {}
    for src in meth["sources"].values():
        by_url.setdefault(src["url"], []).append(src)
    for url, srcs in by_url.items():
        first = srcs[0]
        out.append(f"<tr><td><a href='{e(url)}'>{e(first['publisher'])}</a>"
                   + (f" ({e(first['published'])})" if first.get("published") else "")
                   + "</td><td>" + "<br>".join(f"“{e(x['quote'])}”" for x in srcs)
                   + "</td></tr>")
    out.append("</table></div>")
    return "".join(out)


CURRENCY = {"GBP": "£", "USD": "$", "EUR": "€"}


def shown_value(prop: str, value: Any) -> str:
    """A figure as a reader writes it: "18.92 ha (46.8 acres)", "£2.1bn",
    "~128,863 m²" — never a float's last digits."""
    if isinstance(value, (int, float)):
        return num(value)
    text = str(value)
    m = re.fullmatch(r"(~?)([A-Z]{3}) ([\d,.]+)", text)
    if m and m.group(2) in CURRENCY:
        n = float(m.group(3).replace(",", ""))
        for size, word in ((1e9, "bn"), (1e6, "m")):
            if n >= size:
                return f"{m.group(1)}{CURRENCY[m.group(2)]}{n / size:.3g}{word}"
        return f"{m.group(1)}{CURRENCY[m.group(2)]}{n:,.0f}"
    if prop == "acreage":
        a = re.match(r"(~?)([\d,.]+)", text)
        if a:
            acres = float(a.group(2).replace(",", ""))
            ha = f"{acres / 2.47105:.2f}".rstrip("0").rstrip(".")
            return f"{a.group(1)}{ha} ha ({acres:.1f} acres)"
    text = re.sub(r"(\d+\.\d{2})\d{3,}", r"\1", text)
    return re.sub(r"\bm2\b", "m²", text)


def _listing(text: str) -> str | None:
    m = re.search(r"open it from (\S+)", text or "")
    return m.group(1) if m else None


def _plain(v: Any) -> Any:
    """A count as a count: 7105, not 7105.0."""
    return int(v) if isinstance(v, float) and v.is_integer() else v


def _day(iso: str | None) -> str:
    """`2026-06-04` as a reader writes it: `4 Jun 2026`."""
    try:
        d = date.fromisoformat(str(iso)[:10])
    except (TypeError, ValueError):
        return str(iso or "")
    return f"{d.day} {d.strftime('%b %Y')}"
