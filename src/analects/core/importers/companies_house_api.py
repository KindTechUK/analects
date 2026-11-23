"""Who is behind a company: its chain of controlling companies, from the
Companies House API (D61).

    https://developer-specs.company-information.service.gov.uk/
    /company/{n}                                   the company
    /company/{n}/persons-with-significant-control  who controls it
    /company/{n}/officers                          its directors

A planning application names an SPV — "Apatura DC Project 1 Ltd" — and the
register says who controls it: another company, which is controlled in turn.
The free bulk product carries no control at all, so until now the family of
Apatura companies was a naming convention the graph could not close (D37, the
slice-10 ownership row).

- **Companies only.** A controller that is a company becomes an organisation and
  a `controlled_by` edge, dated and saying what control. An individual with
  significant control, and a director, is counted and described by the nature
  of their control, never named: the register's own page names them, and the
  site links to it. Names are dropped as the response is read, so they reach no
  claim, event, capture or log.
- **The chain is followed up** to `max_depth`, through controllers registered at
  Companies House. One registered elsewhere ends the chain, and says where.
- **A family is confirmed by control, never by name.** Its name is searched for,
  and a company is added only when its own control record names a company
  already in the chain (D37b).
- **Read as a guest** (D58): the key from the environment, each page once within
  `refresh_hours`, under the API's own limit.

The input names what to look up:

    scope: scotland-data-centres     # the organisations linked to its members
    companies: ["16044724"]          # and any by number
    families: ["APATURA DC PROJECT"] # search the register for siblings
    max_depth: 5
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterator
from urllib.parse import quote as urlquote

from ..polite import rows_text
from . import Dataset, ImportFailed, Record
from .web import WebImporter

API = "https://api.company-information.service.gov.uk"
REGISTER = "https://find-and-update.company-information.service.gov.uk/company/{}"
PUBLISHER = "Companies House"
KEY_HELP = ("reading the register needs a free API key: make an account at "
            "developer.company-information.service.gov.uk, create an application and an "
            "API key, and set COMPANIES_HOUSE_API_KEY in the environment or in a .env "
            "file beside analects.yaml (never in analects.yaml, never in a repository)")

#: The register's natures of control, as a reader words them, and what each
#: says on the edge. "-as-firm" and "-as-trust" add who holds it (D61).
_BANDS = {"25-to-50": ("25-50", "more than 25% but not more than 50%"),
          "50-to-75": ("50-75", "more than 50% but less than 75%"),
          "75-to-100": ("75-100", "75% or more")}


def nature(code: str) -> tuple[dict[str, str], str]:
    """One nature of control: its edge attributes, and the words for it."""
    attrs: dict[str, str] = {}
    held = ""
    m = re.search(r"-as-(firm|trust)", code)
    if m:
        attrs["as"] = m.group(1)
        held = f" as a {m.group(1)}"
    m = re.match(r"(ownership-of-shares|voting-rights)-(\d+-to-\d+)-percent", code)
    if m and m.group(2) in _BANDS:
        band, words = _BANDS[m.group(2)]
        if m.group(1) == "ownership-of-shares":
            attrs["shares"] = band
            return attrs, f"owns {words} of the shares{held}"
        attrs["votes"] = band
        return attrs, f"holds {words} of the voting rights{held}"
    if code.startswith("right-to-appoint-and-remove"):
        attrs["appoints_directors"] = "yes"
        return attrs, f"has the right to appoint and remove directors{held}"
    if code.startswith("significant-influence-or-control"):
        attrs["significant_influence"] = "yes"
        return attrs, f"has significant influence or control{held}"
    return {}, code.replace("-", " ")


_WORDS = {words: code for code in (
    [f"{k}-{b}-percent{a}" for k in ("ownership-of-shares", "voting-rights")
     for b in _BANDS for a in ("", "-as-firm", "-as-trust")]
    + [f"{k}{a}" for k in ("right-to-appoint-and-remove-directors",
                           "significant-influence-or-control")
       for a in ("", "-as-firm", "-as-trust")])
    for words in [nature(code)[1]]}

UK_NUMBER = re.compile(r"^(SC|NI|OC|SO|NC|NL|R0|LP|SL|SP|NP)?\d{5,8}$", re.I)
UK_PLACES = ("companies house", "england", "wales", "scotland", "northern ireland",
             "united kingdom")


def uk_number(ident: dict) -> str | None:
    """A controller's Companies House number, when it is registered there."""
    number = str(ident.get("registration_number") or "").replace(" ", "").upper()
    where = " ".join(str(ident.get(k) or "") for k in
                     ("place_registered", "country_registered", "legal_authority")).casefold()
    if not UK_NUMBER.match(number) or not any(p in where for p in UK_PLACES):
        return None
    return number.zfill(8) if number.isdigit() else number


def norm_name(name: str) -> str:
    """A company name as the register would file it, for an exact match only."""
    n = " ".join(str(name).casefold().replace("&", "and").split())
    n = re.sub(r"[.,;:]+$", "", n)
    n = re.sub(r"\blimited$", "ltd", n)
    return re.sub(r"\bpublic limited company$", "plc", n)


# ------------------------------------------------------------ reading a response
#
# A response is reduced to rows as it is read, and only the rows are kept: the
# name of an individual is never among them (D61).


def profile_rows(body: dict) -> list[tuple[str, str]]:
    rows = [("Company", body.get("company_name") or ""),
            ("Company number", body.get("company_number") or "")]
    for key, label in (("company_status", "Status"), ("date_of_creation", "Incorporated"),
                       ("date_of_cessation", "Dissolved"), ("jurisdiction", "Jurisdiction")):
        if body.get(key):
            rows.append((label, str(body[key])))
    office = body.get("registered_office_address") or {}
    line = ", ".join(str(office[k]) for k in ("address_line_1", "address_line_2",
                                              "locality", "region", "postal_code",
                                              "country") if office.get(k))
    if line:
        rows.append(("Registered office", line))
    rows += [("Nature of business", str(code)) for code in body.get("sic_codes") or []]
    rows += [("Previous name", p["name"]) for p in body.get("previous_company_names") or []
             if p.get("name")]
    return [(k, v) for k, v in rows if v]


def _control(item: dict) -> str:
    words = [nature(code)[1] for code in item.get("natures_of_control") or []]
    dates = [f"notified {item['notified_on']}"] if item.get("notified_on") else []
    if item.get("ceased_on"):
        dates.append(f"ceased {item['ceased_on']}")
    return "; ".join(words + dates)


def psc_rows(body: dict) -> list[tuple[str, str]]:
    """Companies first, then individuals — counted, and never named."""
    companies, people = [], []
    for item in body.get("items") or []:
        kind = str(item.get("kind") or "")
        if kind.startswith(("corporate-entity", "legal-person")):
            ident = item.get("identification") or {}
            number = uk_number(ident)
            where = ", ".join(str(ident[k]) for k in ("place_registered", "country_registered")
                              if ident.get(k))
            parts = [str(item.get("name") or "a company not named")]
            parts.append(f"company number {number}" if number
                         else f"registered at {where or 'a register not given'}"
                         + (f" as {ident['registration_number']}"
                            if ident.get("registration_number") else ""))
            label = ("Company with significant control" if kind.startswith("corporate")
                     else "Legal person with significant control")
            companies.append((label, "; ".join(parts) + "; " + _control(item)))
        elif kind.startswith("super-secure"):
            people.append(("Individual with significant control, protected",
                           "the register withholds their details"
                           + (f"; ceased {item['ceased_on']}" if item.get("ceased_on") else "")))
        elif kind.startswith("individual"):
            people.append(("Individual with significant control", _control(item)))
    if not companies and not people:
        return [("Persons with significant control", "none listed")]
    active = sum(1 for _, v in people if "ceased " not in v)
    return companies + people + [("Individuals with significant control, in office",
                                  str(active))]


def officer_rows(body: dict) -> list[tuple[str, str]]:
    serving = [o for o in body.get("items") or []
               if not o.get("resigned_on")
               and not str(o.get("officer_role") or "").startswith("corporate")
               and "director" in str(o.get("officer_role") or "")]
    return [("Individual directors in office", str(len(serving)))]


def search_rows(body: dict) -> list[tuple[str, str]]:
    return [("Result", f"{i.get('title') or i.get('company_name')}; company number "
                       f"{i.get('company_number')}")
            for i in body.get("items") or [] if i.get("company_number")]


def parse_company_row(value: str) -> dict[str, Any]:
    """A controller row back into its parts: the rows are what is kept, so a
    reading reused from the log is followed exactly as a fresh one."""
    parts = value.split("; ")
    out: dict[str, Any] = {"name": parts[0], "number": None, "where": None,
                           "attributes": {}, "notified": None, "ceased": None}
    for part in parts[1:]:
        if part.startswith("company number "):
            out["number"] = part[len("company number "):]
        elif part.startswith("registered at "):
            out["where"] = part[len("registered at "):]
        elif part.startswith("notified "):
            out["notified"] = part[len("notified "):]
        elif part.startswith("ceased "):
            out["ceased"] = part[len("ceased "):]
        elif part in _WORDS:
            out["attributes"].update(nature(_WORDS[part])[0])
    return out


# ------------------------------------------------------------------ the importer


class CompaniesHouseAPI(WebImporter):
    name = "companies-house-api"
    description = ("Companies House API: who controls each company behind a scope's "
                   "sites, up the chain; individuals counted, never named (D61)")
    reading = "the register"

    def load(self, path: str | None, *, store=None, refresh: bool = False
             ) -> list[Dataset]:
        from ..fetch import FetchError, credential_for
        spec = self.begin(path, store, refresh,
                          what="a YAML file with `scope:`, `companies:` and `families:`")
        if not self.visit.replaying and not (credential_for(API) or ("", None))[1]:
            raise ImportFailed(KEY_HELP)
        depth_cap = int(spec.get("max_depth") or 5)

        def read(url: str, reduce) -> tuple[list[tuple[str, str]], str] | None:
            """Each page once in a run, and once within `refresh_hours` (D58); no
            such record reads as a record with nothing on it."""
            try:
                return self.visit.read(url, reduce, parse="json", missing="empty",
                                       fatal=("401",))
            except FetchError as exc:
                raise ImportFailed("the register refused the key (401): check "
                                   "COMPANIES_HOUSE_API_KEY") from exc

        datasets: list[Dataset] = []
        # what each company's control record said, number -> [controller rows]
        controllers: dict[str, list[dict]] = {}
        names: dict[str, str] = {}

        def read_company(number: str) -> bool:
            got = read(f"{API}/company/{number}", profile_rows)
            if got is None or not got[0]:
                return False
            rows, day = got
            names[number] = dict(rows).get("Company", number)
            datasets.append(_dataset("profile", number, rows, day,
                                     f"{API}/company/{number}"))
            psc = read(f"{API}/company/{number}/persons-with-significant-control"
                       "?items_per_page=100", psc_rows)
            if psc is not None:
                datasets.append(_dataset("psc", number, psc[0], psc[1],
                                         f"{API}/company/{number}/persons-with-significant-"
                                         "control"))
                controllers[number] = [parse_company_row(v) for k, v in psc[0]
                                       if k in ("Company with significant control",
                                                "Legal person with significant control")]
            off = read(f"{API}/company/{number}/officers?items_per_page=100", officer_rows)
            if off is not None:
                datasets.append(_dataset("officers", number, off[0], off[1],
                                         f"{API}/company/{number}/officers"))
            return True

        # 1. the companies to start from, and their numbers
        starts: list[str] = [_number(n) for n in spec.get("companies") or []]
        unmatched: list[dict] = []
        from ..config import graph_schema
        from ..scopes import linked_organisations
        orgs = (linked_organisations(store, graph_schema(store.path), spec.get("scope"))
                if store else [])
        for org in orgs:
            if org["number"]:
                starts.append(org["number"])
                continue
            got = read(f"{API}/search/companies?q={urlquote(org['name'])}&items_per_page=20",
                       search_rows)
            hits = [] if got is None else [
                v.rsplit("; company number ", 1)[1] for _, v in got[0]
                if norm_name(v.rsplit("; company number ", 1)[0]) == norm_name(org["name"])]
            if len(set(hits)) == 1:
                starts.append(hits[0])
            else:
                unmatched.append({**org, "why": "no exact match" if not hits
                                  else "more than one company of that name"})

        # 2. each company, then its company controllers, up the chain
        seen: set[str] = set()
        queue = [(n, 0) for n in dict.fromkeys(starts)]
        while queue:
            number, depth = queue.pop(0)
            if number in seen:
                continue
            seen.add(number)
            if not read_company(number):
                continue
            if depth >= depth_cap:
                continue
            for c in controllers.get(number, []):
                if c["number"] and c["number"] not in seen:
                    queue.append((c["number"], depth + 1))

        # 3. a family: its name is a pointer, its control record the evidence
        parents = {c["number"] for cs in controllers.values() for c in cs if c["number"]}
        siblings: list[dict] = []
        for family in spec.get("families") or []:
            got = read(f"{API}/advanced-search/companies?company_name_includes="
                       f"{urlquote(str(family))}&size=100", search_rows)
            for _, value in (got[0] if got else []):
                name, number = value.rsplit("; company number ", 1)
                if number in seen or not norm_name(name).startswith(norm_name(family)):
                    continue
                psc = read(f"{API}/company/{number}/persons-with-significant-control"
                           "?items_per_page=100", psc_rows)
                ctrl = [parse_company_row(v) for k, v in (psc[0] if psc else [])
                        if k == "Company with significant control"]
                shared = [c for c in ctrl if c["number"] in parents]
                if not shared:
                    continue
                seen.add(number)
                read_company(number)
                siblings.append({"number": number, "name": names.get(number, name),
                                 "controlled_by": shared[0]["name"]})

        self.end()
        self.report.update({"controllers": controllers, "names": names,
                            "starts": [n for n in dict.fromkeys(starts)],
                            "siblings": siblings, "unmatched": unmatched})
        # every company's own record first, so each holds its number before any
        # control record names a company: two names alike are then told apart by
        # their numbers, never deferred as possibly the same (D61)
        # — and of those, the ones the graph already holds by name first, so a new
        # parent named like them meets them already numbered
        order = {"profile": 0, "psc": 1, "officers": 2}
        held = _held_names(store) if store is not None else set()
        datasets.sort(key=lambda d: (order[d.meta["part"]],
                                     norm_name(names.get(d.meta["number"], "")) not in held))
        if not datasets:
            raise ImportFailed("nothing was read from the register"
                               + (f": {unmatched[0]['name']} and others have no exact "
                                  "match" if unmatched else ""))
        return datasets

    def records(self, data: Dataset, limit: int | None = None) -> Iterator[Record]:
        number, part, rows = data.meta["number"], data.meta["part"], data.rows
        key = f"ch:{number}"
        if part == "profile":
            fields: dict[str, Any] = {"name": dict(rows)["Company"], "type": "company",
                                      "companies_house_id": number}
            got = dict(rows)
            for label, prop in (("Status", "company_status"), ("Incorporated", "incorporated_at"),
                                ("Registered office", "registered_office"),
                                ("Jurisdiction", "jurisdiction")):
                if got.get(label):
                    fields[prop] = got[label]
            if got.get("Jurisdiction") in ("england-wales", "scotland", "wales",
                                           "northern-ireland", "united-kingdom"):
                fields["country"] = "GB"
            ops: list[dict] = [{"op": "entity", "as": "$co", "type": "organisation",
                                "from": "$event", "fields": fields}]
            ops += [{"op": "claim", "entity": "$co", "property": "sic_codes", "value": v,
                     "from": "$event"} for k, v in rows if k == "Nature of business"]
            ops += [{"op": "claim", "entity": "$co", "property": "aliases", "value": v,
                     "from": "$event"} for k, v in rows if k == "Previous name"]
            yield Record(subject=fields["name"], locator="company profile", quote=data.text,
                         ops=ops, provides=key, subject_ref="$co")
            return
        if part == "officers":
            count = dict(rows).get("Individual directors in office")
            if count is not None:
                yield Record(subject=f"{number} directors", locator="officers",
                             quote=f"Individual directors in office: {count}",
                             ops=[{"op": "claim", "entity": "$co",
                                   "property": "active_directors", "value": int(count),
                                   "from": "$event"}],
                             needs=key, uses={"$co": key})
            return
        # persons with significant control
        for label, value in rows:
            if label not in ("Company with significant control",
                             "Legal person with significant control"):
                continue
            c = parse_company_row(value)
            fields = {"name": c["name"], "type": "company"}
            if c["number"]:
                fields.update({"companies_house_id": c["number"]})
            relation: dict[str, Any] = {"op": "relation", "subject": "$co",
                                        "edge": "controlled_by", "object": "$ctrl",
                                        "from": "$event"}
            if c["attributes"]:
                relation["attributes"] = c["attributes"]
            if c["notified"]:
                relation["valid_from"] = c["notified"]
            if c["ceased"]:
                relation["valid_to"] = c["ceased"]
            yield Record(subject=f"{number} controlled by {c['name']}",
                         locator="persons with significant control",
                         quote=f"{label}: {value}",
                         ops=[{"op": "entity", "as": "$ctrl", "type": "organisation",
                               "from": "$event", "fields": fields}, relation],
                         needs=key, uses={"$co": key})
        people = [(k, v) for k, v in rows if k.startswith("Individual")
                  or k == "Persons with significant control"]
        if people:
            count = dict(rows).get("Individuals with significant control, in office", "0")
            ops = [{"op": "claim", "entity": "$co", "property": "individual_controllers",
                    "value": int(count), "from": "$event"}]
            for k, v in people:
                if k == "Individual with significant control" and "ceased " not in v:
                    ops.append({"op": "claim", "entity": "$co",
                                "property": "individual_control",
                                "value": v.split("; notified ")[0], "from": "$event"})
            yield Record(subject=f"{number} individuals", locator="persons with "
                         "significant control", quote=rows_text(people), ops=ops,
                         needs=key, uses={"$co": key})

    def finish(self, store, schema, changeset_id: str) -> list[dict]:
        """Each chain, each sibling kept as a lead to research, and each name the
        register had no exact match for (D61)."""
        from ..notes import defer
        report, out = self.report, []
        controllers, names = report.get("controllers", {}), report.get("names", {})

        def chain(number: str) -> list[str]:
            path, seen = [names.get(number, number)], {number}
            while True:
                up = [c for c in controllers.get(number, []) if not c["ceased"]]
                if len(up) != 1:
                    if len(up) > 1:
                        path.append(" + ".join(c["name"] for c in up))
                    return path
                path.append(up[0]["name"] + ("" if up[0]["number"] else
                                             f" (registered at {up[0]['where']})"))
                if not up[0]["number"] or up[0]["number"] in seen:
                    return path
                number = up[0]["number"]
                seen.add(number)

        for number in report.get("starts", []):
            if number in names:
                up = chain(number)[1:]
                out.append({"company": names[number],
                            "chain": " → ".join(up) if up else "no company controls it"})
        for s in report.get("siblings", []):
            entity = _entity_of(store, s["number"])
            text = (f"{s['name']} ({s['number']}) is controlled by {s['controlled_by']}, "
                    "like companies behind sites in this scope; no site is known for it "
                    "yet: look for a planning application or notice in its name")
            if entity and not _has_site(store, entity):
                defer(store, text=text, reason="no_site", entity_id=entity,
                      source_url=REGISTER.format(s["number"]), changeset_id=changeset_id)
            out.append({"sibling": s["name"], "controlled_by": s["controlled_by"]})
        for u in report.get("unmatched", []):
            defer(store, text=f"{u['name']}: {u['why']} on the Companies House register; "
                  "find its company number and list it under `companies:`",
                  reason="unsourced", entity_id=u["id"], changeset_id=changeset_id)
            out.append({"unmatched": u["name"], "why": u["why"]})
        return out + self.unread_report()


IMPORTER = CompaniesHouseAPI()


# ------------------------------------------------------------------ helpers


def _number(n: Any) -> str:
    s = str(n).strip().upper()
    return s.zfill(8) if s.isdigit() else s


def _dataset(part: str, number: str, rows: list[tuple[str, str]], day: str,
             url: str) -> Dataset:
    return Dataset(text=rows_text(rows), url=url, source_type="official_record",
                   publisher=PUBLISHER, published_at=day, rows=rows,
                   meta={"part": part, "number": number})


def _held_names(store) -> set[str]:
    """Every organisation name and alias the graph holds, as the register files it."""
    return {norm_name(json.loads(r.value).get("value", "")) for r in store.query(
        "SELECT c.value FROM claims c JOIN entities e ON e.id = c.entity_id "
        "WHERE e.type = 'organisation' AND c.property IN ('name', 'aliases') "
        "AND c.status != 'rejected' AND c.retracted = 0")}


def _entity_of(store, number: str) -> str | None:
    rows = store.query("SELECT entity_id FROM claims WHERE property='companies_house_id' "
                       "AND json_extract(value, '$.value')=? AND status!='rejected' LIMIT 1",
                       (number,))
    return rows[0].entity_id if rows else None


def _has_site(store, org: str) -> bool:
    return bool(store.query(
        "SELECT 1 FROM claims WHERE json_extract(value, '$.ref')=1 AND "
        "json_extract(value, '$.value')=? AND property IN ('applicant', 'developer', "
        "'operator', 'owner') AND status!='rejected' LIMIT 1", (org,)))
