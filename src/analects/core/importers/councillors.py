"""The councillors elected for the councils that decide a scope's applications,
by ward, from Democracy Club (D62).

    https://candidates.democracyclub.org.uk/api/next/ballots/?election_id=local.<council>.2022-05-05
    https://candidates.democracyclub.org.uk/api/next/ballots/?is_by_election=1&...

Scotland's councils were last elected together on 5 May 2022, and seats have
been filled at by-elections since. Democracy Club records each ballot with the
ward (and its GSS code), the candidates, and who was elected — the one open,
stable id a Scottish councillor has. It is an aggregator, compiled from each
council's declarations, and says so.

- **Only the elected are read.** A candidate who lost holds no office and is
  never stored; the file's other fields are dropped as it is read.
- **Elected, not sitting.** A by-election fills one seat, and the record does not
  say whose: the councillor it replaced is still listed as elected in 2022. So
  each councillor's seat is dated from their election, and a ward with a
  by-election since is reported, to be checked against the council's own list.

    scope: scotland-data-centres     # the councils its sites' applications go to
    councils: ["Falkirk Council"]    # or name them
    lists:                           # a council's own list, where it publishes one
      The City of Edinburgh Council: https://democracy.edinburgh.gov.uk

**A council's own list says who sits now** (D66). A council on ModernGov
publishes its councillors by ward (`mgWebService.asmx/GetCouncillorsByWard`).
A councillor held as sitting for a ward who is not on that ward's list has left
it: their seat, ward, council and house are ended, by the date of the ward's
by-election since their election, citing the list. Only a ward with such a
by-election, and more councillors held than listed, ends anyone: a name the list
writes otherwise ("Joanna" for "Jo") is the same councillor. The list is checked
against the councillors already held, so it ends nothing on a first import. Only each ward's title and each
councillor's name, party and term are read; the list's photographs, addresses,
telephone numbers and emails never are.
"""

from __future__ import annotations

import json
import re
from typing import Iterator
from urllib.parse import urlencode

from . import Dataset, ImportFailed, Record
from .web import WebImporter

API = "https://candidates.democracyclub.org.uk/api/next/ballots/"
PUBLISHER = "Democracy Club"
ELECTION = "2022-05-05"
#: Councils whose Democracy Club name is not their own, shortened.
SLUGS = {"comhairle nan eilean siar": "na-h-eileanan-an-iar",
         "na h-eileanan siar": "na-h-eileanan-an-iar",
         "eilean siar": "na-h-eileanan-an-iar"}
PAGES = 5


def council_slug(name: str) -> str:
    """"The City of Edinburgh Council" is `edinburgh` in an election id."""
    n = " ".join(str(name).casefold().split())
    n = re.sub(r"^the\s+", "", n)
    n = re.sub(r"\s+council$", "", n)
    n = re.sub(r"^city of\s+", "", n)
    return SLUGS.get(n) or re.sub(r"[^a-z0-9]+", "-", n.replace("&", "and")).strip("-")


#: A councillor's name as a council's list writes it, without the office.
TITLES = re.compile(r"^(?:councillor|cllr\.?|bailie|depute lord provost|lord provost|"
                    r"provost|depute provost)\s+", re.I)


def list_rows(page: str) -> list[tuple[str, str]]:
    """A ModernGov council's councillors by ward, reduced to who sits where: one
    row per councillor, `ward: name (party)`, and nothing else from the list."""
    import html
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(page.encode() if isinstance(page, str) else page)
    except ET.ParseError:
        return []
    out = []
    for ward in root.iter("ward"):
        title = " ".join((ward.findtext("wardtitle") or "").split())
        for c in ward.iter("councillor"):
            name = " ".join(html.unescape(c.findtext("fullusername") or "").split())
            party = " ".join((c.findtext("politicalpartytitle") or "").split())
            if title and name:
                out.append((title, f"{name} ({party})" if party else name))
    return out


def ward_name(title: str) -> str:
    """"Ward 1 - Almond" is the ward Democracy Club calls "Almond"."""
    return re.sub(r"^ward\s+\d+\s*[-–:]\s*", "", title.strip(), flags=re.I)


def person_name(listed: str) -> str:
    return TITLES.sub("", re.sub(r"\s*\([^)]*\)\s*$", "", listed)).strip()


def ballot_rows(body: dict) -> list[dict]:
    """Each ballot's ward and who it elected — no one else, and nothing more."""
    out = []
    for b in (body or {}).get("results") or []:
        elected = [{"id": str((c.get("person") or {}).get("id")),
                    "name": (c.get("person") or {}).get("name"),
                    "party": c.get("party_name") or (c.get("party") or {}).get("name")}
                   for c in b.get("candidacies") or []
                   if c.get("elected") and (c.get("person") or {}).get("id")]
        if not elected:
            continue
        post = b.get("post") or {}
        out.append({"ballot": b.get("ballot_paper_id"),
                    "election": (b.get("election") or {}).get("name"),
                    "date": (b.get("election") or {}).get("election_date"),
                    "ward": post.get("label"),
                    "gss": str(post.get("id") or "").removeprefix("gss:"),
                    "by_election": ".by." in str(b.get("ballot_paper_id") or ""),
                    "elected": elected})
    return out


class Councillors(WebImporter):
    name = "councillors"
    description = ("Democracy Club: the councillors elected for each council a scope's "
                   "sites apply to, by ward, since the 2022 elections (D62)")
    reading = "Democracy Club"

    def __init__(self) -> None:
        super().__init__()
        self.namesakes: dict[str, dict] = {}
        self.separate: dict[str, list[str]] = {}

    def load(self, path: str | None, *, store=None, refresh: bool = False
             ) -> list[Dataset]:
        spec = self.begin(path, store, refresh,
                          what="a YAML file with `scope:` or `councils:`")
        councils = [str(c) for c in spec.get("councils") or []]
        if spec.get("scope") and store is not None:
            from ..config import graph_schema
            from ..scopes import scope_councils
            councils += scope_councils(store, graph_schema(store.path), spec["scope"])
        councils = list(dict.fromkeys(councils))
        if not councils:
            raise ImportFailed("no council to read: name `councils:`, or a `scope:` whose "
                               "sites have a planning authority")
        slugs = {council_slug(c): c for c in councils}

        def read(url: str, keep=lambda rows: rows, sig: str = ""):
            """Every page of one listing, kept as the ballots read from it — and
            of a listing for all Scotland, only the councils asked about."""
            return self.visit.read(url, lambda body: keep(ballot_rows(body)), parse="json",
                                   keep="json", sig=sig, pages=PAGES,
                                   next_page=lambda body: body.get("next"))

        datasets: list[Dataset] = []
        missing: list[str] = []
        for slug, council in slugs.items():
            url = API + "?" + urlencode({"election_id": f"local.{slug}.{ELECTION}",
                                         "page_size": 100})
            got = read(url)
            if got is None:
                continue
            if not got[0]:
                missing.append(council)
                continue
            datasets.append(_dataset(url, got[0], got[1], {slug: council}))
        by_url = API + "?" + urlencode({"is_by_election": 1, "election_type": "local",
                                        "election_date_range_after": "2022-05-06",
                                        "filter_by_region": "UKM", "page_size": 100})
        got = read(by_url, lambda rows: [b for b in rows if _slug_of(b["ballot"]) in slugs],
                   sig=",".join(sorted(slugs)))
        if got is not None:
            ours = got[0]
            if ours:
                datasets.append(_dataset(by_url, ours, got[1], slugs))
            by: dict[str, list[str]] = {}
            for b in ours:
                by.setdefault(slugs[_slug_of(b["ballot"])], []).append(
                    f"{b['ward']} {b['date']}")
            self.report["by_elections"] = [f"{c}: {len(w)} since 2022 ({'; '.join(w)})"
                                           for c, w in sorted(by.items())]
        for council, base in (spec.get("lists") or {}).items():
            if council not in councils:
                continue
            url = f"{str(base).rstrip('/')}/mgWebService.asmx/GetCouncillorsByWard"
            got = self.visit.read(url, list_rows)
            if got is None or not got[0]:
                continue
            datasets.append(Dataset(
                text="\n".join(f"{w}: {who}" for w, who in got[0]), url=url,
                source_type="official_record", publisher=str(council), published_at=got[1],
                rows=got[0], meta={"list": council,
                                   "endings": _endings(store, str(council), got[0], got[1])}))
        self.end()
        self.report["missing"] = missing
        # a councillor named like someone held from another register — an MSP
        # elected in 2026 who sat on a council, or another person of that name —
        # is set aside for a person to decide, never joined by the name (D22)
        separate = {str(i) for i in spec.get("separate") or []}
        people = list({p["id"]: p for d in datasets if "list" not in d.meta for b in d.rows
                       for p in b["elected"]}.values())
        found = namesakes(store, people) if store is not None else {}
        self.namesakes = {k: v for k, v in found.items() if k not in separate}
        # listed as separate: the namesake held is someone else
        self.separate = {k: [v["id"]] for k, v in found.items() if k in separate}
        if not datasets:
            raise ImportFailed("no councillor was read"
                               + (f": Democracy Club has no {ELECTION} election for "
                                  f"{', '.join(missing)}" if missing else ""))
        return datasets

    def records(self, data: Dataset, limit: int | None = None) -> Iterator[Record]:
        if "list" in data.meta:
            yield from _ended(data)
            return
        councils = data.meta["councils"]
        lines = iter(data.text.splitlines())
        count = 0
        for ballot in data.rows:
            council = councils.get(_slug_of(ballot["ballot"]))
            for person in ballot["elected"]:
                line = next(lines)
                count += 1
                if limit and count > limit:
                    return
                when = ballot["date"]
                subject = f"{person['name']} ({ballot['ward']})"
                held = self.namesakes.get(person["id"])
                if held:
                    self.report.setdefault("namesakes", []).append(
                        {**held, "councillor": person, "council": council,
                         "ward": ballot["ward"], "subject": subject})
                    yield Record(subject=subject, locator=f"{ballot['ballot']} person "
                                 f"{person['id']}", quote=line, ops=[],
                                 skip=f"named like {held['name']} ({held['id']}), held from "
                                      "another register: one person, or two?")
                    continue
                fields = {"name": person["name"], "democracy_club_person_id": person["id"],
                          "house": "council"}
                ops: list[dict] = [{"op": "entity", "as": "$person", "type": "person",
                                    "from": "$event", "fields": fields}]
                apart = self.separate.get(person["id"])
                if apart:
                    ops[0]["distinct_from"] = apart
                for prop, value in (("council", council), ("ward", ballot["ward"]),
                                    ("seat_code", ballot["gss"]),
                                    ("party", person["party"]), ("status", "sitting")):
                    if value:
                        ops.append({"op": "claim", "entity": "$person", "property": prop,
                                    "value": value, "from": "$event", "valid_from": when})
                yield Record(subject=subject,
                             locator=f"{ballot['ballot']} person {person['id']}", quote=line,
                             ops=ops, subject_ref="$person")

    def finish(self, store, schema, changeset_id: str) -> list[dict]:
        from ..notes import defer
        report, out = self.report, []
        for n in report.get("namesakes", []):
            c = n["councillor"]
            text = (f"{c['name']}, elected for {n['ward']} ({n['council']}), Democracy Club "
                    f"person {c['id']}, is named like {n['name']}, held from another register. "
                    "If they are one person (a councillor elected to Holyrood), add the "
                    f"councillor's id to them — `analects add claim {n['id']} "
                    f"democracy_club_person_id={c['id']}` — and import again; if not, list "
                    f"{c['id']} under `separate:` and import again")
            defer(store, text=text, reason="ambiguous_entity", entity_id=n["id"],
                  changeset_id=changeset_id)
            out.append({"namesake": f"{c['name']} ({n['council']}, {n['ward']})",
                        "held": n["name"]})
        for line in report.get("by_elections", []):
            out.append({"by-elections": line,
                        "check": "a by-election does not say whose seat it filled: compare "
                                 "the council's own list of councillors for those wards"})
        for council in report.get("missing", []):
            out.append({"missing": council, "why": f"Democracy Club has no {ELECTION} "
                        f"election for it (looked for local.{council_slug(council)})"})
        return out + self.unread_report()


IMPORTER = Councillors()


def _key(text: str) -> str:
    """A ward's name with its spacing and punctuation gone: "Southside / Newington"
    is "Southside/Newington", and "Jedburgh & District" "Jedburgh and District"."""
    return re.sub(r"[^a-z0-9]", "", ward_name(str(text)).casefold().replace("&", "and"))


def _same_person(held: str, listed: str) -> bool:
    """Is a listed councillor the one held, allowing a council's fuller or later
    form of a name ("Joanna Mowat" for "Jo Mowat", "Adam Nols-McVey" for "Adam
    McVey")? A surname word in common and the same first initial."""
    a = re.findall(r"[a-z]+", held.casefold())
    b = re.findall(r"[a-z]+", listed.casefold())
    if not a or not b:
        return False
    surname_a = set(re.findall(r"[a-z]+", held.casefold().split()[-1]))
    surname_b = set(re.findall(r"[a-z]+", listed.casefold().split()[-1]))
    return bool(surname_a & surname_b) and a[0][0] == b[0][0]


def _endings(store, council: str, rows: list[tuple[str, str]], read_on: str) -> list[dict]:
    """The councillors a ward's by-election replaced: held as sitting for a ward
    where a by-election has been held since they were elected, not on the
    council's own list for it, in a ward that holds more sitting councillors than
    the list shows. Nothing else is ended — a name the list writes differently
    is not a councillor who left."""
    if store is None:
        return []
    listed: dict[str, list[str]] = {}
    for title, who in rows:
        listed.setdefault(_key(title), []).append(person_name(who))
    held = store.query(
        "SELECT w.entity_id AS person, json_extract(w.value, '$.value') AS ward, "
        "w.valid_from AS since FROM claims w JOIN claims c ON c.entity_id = w.entity_id "
        "AND c.property = 'council' AND c.status = 'merged' AND c.retracted = 0 "
        "AND json_extract(c.value, '$.value') = ? WHERE w.property = 'ward' "
        "AND w.status = 'merged' AND w.retracted = 0 AND w.valid_to IS NULL", (council,))
    by_ward: dict[str, list] = {}
    for h in held:
        by_ward.setdefault(_key(h.ward or ""), []).append(h)
    out = []
    for ward, people in by_ward.items():
        if ward not in listed:
            continue                    # a ward the list does not show: say nothing
        sitting = [h for h in people if store.query(
            "SELECT 1 FROM claims WHERE entity_id = ? AND property = 'status' AND status = "
            "'merged' AND retracted = 0 AND json_extract(value, '$.value') = 'sitting' "
            "AND valid_to IS NULL LIMIT 1", (h.person,))]
        if len(sitting) <= len(listed[ward]):
            continue                    # no more held than the council lists
        for h in sitting:
            names = [str(json.loads(r.value).get("value")) for r in store.query(
                "SELECT value FROM claims WHERE entity_id = ? AND property IN ('name', "
                "'aliases') AND status = 'merged' AND retracted = 0", (h.person,))]
            if any(_same_person(n, l) for n in names for l in listed[ward]):
                continue
            # the ward's by-election since this councillor's election
            elected_since = [x.since for x in sitting if (x.since or "") > (h.since or "")]
            if not elected_since:
                continue                # no by-election: a name to check, not a leaver
            seats = [str(json.loads(r.value).get("value")) for r in store.query(
                "SELECT value FROM claims WHERE entity_id = ? AND property = 'seat_code' AND "
                "status = 'merged' AND retracted = 0 AND valid_to IS NULL "
                "AND json_extract(value, '$.value') LIKE 'S13%'", (h.person,))]
            out.append({"person": h.person, "ward": h.ward, "seats": seats,
                        "ended_by": max(elected_since)[:10]})
    return out


def _ended(data: Dataset) -> Iterator[Record]:
    council = data.meta["list"]
    rows = data.rows
    for e in data.meta.get("endings") or []:
        # the ward's whole list, as the council publishes it: who sits there now
        quote = "\n".join(f"{w}: {who}" for w, who in rows if _key(w) == _key(e["ward"]))
        ops = [{"op": "claim", "entity": e["person"], "property": prop, "value": value,
                "from": "$event", "ended_by": e["ended_by"]}
               for prop, value in (("status", "sitting"), ("ward", e["ward"]),
                                   ("council", council), ("house", "council"),
                                   *(("seat_code", code) for code in e.get("seats") or []))]
        yield Record(subject=f"{e['person']}: {e['ward']}, {council}",
                     locator=f"councillors by ward: {e['ward']}", quote=quote, ops=ops)


# ------------------------------------------------------------------ helpers


def _slug_of(ballot: str) -> str:
    parts = str(ballot).split(".")
    return parts[1] if len(parts) > 2 else ""


def _line(b: dict, person: dict) -> str:
    return (f"{b['ballot']} | {b['election']}, {b['date']} | {b['ward']} ({b['gss']}) | "
            f"elected: {person['name']} (Democracy Club person {person['id']}), "
            f"{person['party']}")


def _dataset(url: str, rows: list[dict], when: str, councils: dict) -> Dataset:
    lines = [_line(b, p) for b in rows for p in b["elected"]]
    return Dataset(text="\n".join(lines), url=url, source_type="aggregator",
                   publisher=PUBLISHER, published_at=when, rows=rows,
                   meta={"councils": councils})


def namesakes(store, people: list[dict]) -> dict[str, dict]:
    """Councillors the resolver would join to someone already held without
    their Democracy Club id — by name, the one thing that never decides it.
    Asked of the resolver itself, so a name it normalises alike counts too."""
    from ..config import graph_schema
    from ..resolve import find
    schema = graph_schema(store.path)
    held_ids = {str(json.loads(r.value).get("value")) for r in store.query(
        "SELECT value FROM claims WHERE property='democracy_club_person_id' "
        "AND status != 'rejected'")}
    out: dict[str, dict] = {}
    for p in people:
        if p["id"] in held_ids:
            continue
        for c in find(store, schema, p["name"], "person", fields={"name": p["name"]}).candidates:
            if c.status == "match":
                out[p["id"]] = {"id": c.entity_id, "name": c.name}
                break
    return out
