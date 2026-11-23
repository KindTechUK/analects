"""Planning in Scotland, England and Wales, read from the councils' own portals
and the national casework services (D57, D64).

    analects import planning <applications.yaml>
    analects import scottish-planning <applications.yaml>      the same importer (D64)

A council publishes its applications on one of a handful of portal products —
Idox Public Access in most places, Atrium registers, Agile Applications and
Ocella in others — and none has a national feed (D36c). Above the councils,
appeals, call-ins and national projects are published by the DPEA (Scotland),
the Planning Inspectorate (England, and national projects in Wales) and PEDW
(Wales). This reads the pages a person reads, politely (one request every few
seconds, and only when analects.yaml allows a recording step to fetch).

An application is a few pages, or one, and each is its own cited source:

- **the application**: reference, proposal, status, decision, received and
  validated dates — the permit itself, and its link to the site;
- **its dates**: the consultation and advertisement expiries, the committee
  date, the determination deadline and the decision date. These move, so each
  is dated by the day it was read, and a later reading supersedes an earlier;
- **its counts** of representations, objections and support, where shown;
- **its details**: the applicant, when the applicant is a company, and who
  decides it.

**What is never read.** A council's pages list the names and addresses of the
people who wrote in, and name agents and officers. The movement this serves is
made of those people. So the capture of every page is only the rows this
importer reads — never the page — and a comments page is reduced to its counts
before anything is stored (D57). A case service's page names its inspectors
and, often, a private appellant; neither is read. A named person reaches this
graph only through a source that is about them.

The input names the site each application is for, because nothing on a portal
says which data center an application builds: the address is a field, not a
name (hard rule 4). The site must already be held, from research with its own
sources. The council is claimed only when the page names it.

**Finding applications** (D64): an entry `search: planit` reads PlanIt's
search for data-centre applications and records what it finds as candidates of
each nation's scope — pointers, never claims. See `planit.py`.

**Read once, politely** (D58, D63, `polite.Visit`): a page read within the last
`refresh_hours` is not read again, and each server is asked for at most its
day's pages. A server that refuses is left alone for this run and the next.
"""

from __future__ import annotations

import re
from typing import Any, Iterator
from urllib.parse import urlsplit

from ...polite import rows_text
from .. import Dataset, ImportFailed, Record
from ..web import WebImporter
from . import records as R
from .cases import NSIP_REGISTER, Case, case_for, dpea_fields, nsip_reference, nsip_rows
from .common import NOTHING, iso_date, permit_type, worth_reading
from .planit import (ABOUT, AREAS, FOLLOW_UP, PLANIT_AREAS, area_for, area_rows, hit_rows,
                     nation_of, next_search_page, not_a_proposal, planit_rows, planit_url,
                     search_url, since_default)
from .portals import Idox, Portal, portal_for, unread_product

#: The portals whose council is not named on the application's own page.
AUTHORITIES = {
    "edevelopment.falkirk.gov.uk": "Falkirk Council",
    "planning.fife.gov.uk": "Fife Council",
    "citydev-portal.edinburgh.gov.uk": "City of Edinburgh Council",
    "eplanning.east-ayrshire.gov.uk": "East Ayrshire Council",
    "eplanning.northlanarkshire.gov.uk": "North Lanarkshire Council",
    "eplanning.southlanarkshire.gov.uk": "South Lanarkshire Council",
    "eplanning.scotborders.gov.uk": "Scottish Borders Council",
    "planning.westlothian.gov.uk": "West Lothian Council",
    "pa.eastlothian.gov.uk": "East Lothian Council",
    "publicaccess.aberdeencity.gov.uk": "Aberdeen City Council",
    "planning.inverclyde.gov.uk": "Inverclyde Council",
    "eplanning.north-ayrshire.gov.uk": "North Ayrshire Council",
    "publicaccess.eastdunbarton.gov.uk": "East Dunbartonshire Council",
    "eplanning.dumgal.gov.uk": "Dumfries and Galloway Council",
    "eaccess.dumgal.gov.uk": "Dumfries and Galloway Council",
    "pabs.stirling.gov.uk": "Stirling Council",
    "planning.eastdunbarton.gov.uk": "East Dunbartonshire Council",
    "publicaccess.southlanarkshire.gov.uk": "South Lanarkshire Council",
    "www.eplanning.north-ayrshire.gov.uk": "North Ayrshire Council",
    "pl-bs.renfrewshire.gov.uk": "Renfrewshire Council",
    "wam.highland.gov.uk": "The Highland Council",
    "upa.aberdeenshire.gov.uk": "Aberdeenshire Council",
}
#: The channel a search's candidates are recorded under, in every scope.
SEARCH_CHANNEL = "planit-search"


class Planning(WebImporter):
    name = "planning"
    description = ("Planning applications from the councils' own portals (Idox, Atrium, "
                   "Agile, Ocella), appeals and national projects from the DPEA, the "
                   "Planning Inspectorate and PEDW, and a search that finds applications: "
                   "stages, deadlines, counts and decisions, read politely and never naming "
                   "who objected")
    reading = "the portals"

    def load(self, path: str | None, *, store=None, refresh: bool = False
             ) -> list[Dataset]:
        from ... import fetch
        items = self.begin(path, store, refresh, shape=list,
                           what="a YAML list of {site, applications: [portal URL], "
                                "appeals: [case URL]}, or {search: planit, terms, since, "
                                "scopes: {England: <scope>, Wales: <scope>}}")
        datasets: list[Dataset] = []
        self.sites, self.searches, self._areas = [], [], None
        agreed_before = len(fetch.AGREED)
        self.store = store

        def read(url: str, reduce, **how) -> tuple[list, str] | None:
            """A page's rows and the day they were read: from a reading kept
            within the window, or read now — or None, and the page is noted as
            one this run could not read."""
            got = self.visit.read(url, reduce, empty=NOTHING, **how) if self.visit else None
            if got is None and self.visit and self.visit.unread:
                why = self.visit.unread.pop().split(": ", 1)[-1]
                datasets.append(Dataset(text=f"could not read: {why}", url=url,
                                        source_type="official_record",
                                        publisher=_unread(url)))
            return got
        self.read = read

        for item in items:
            if item.get("search"):
                datasets += self._search(item)
                continue
            site = item.get("site")
            if not site or not isinstance(site, str):
                raise ImportFailed("every entry names, by its name in the graph, the site "
                                   "its applications are for. A site comes from research "
                                   "with its own sources; a portal page never says which "
                                   "data centre an application builds")
            self.sites.append(site)
            for url in item.get("applications") or []:
                portal = portal_for(url)
                if portal is None:
                    datasets.append(_dataset(
                        {"site": site, "url": url, "product": unread_product(url),
                         "observed": ""}, "unread_portal", [], url=url))
                elif isinstance(portal, Idox):
                    datasets += self._idox(portal, url, site, item)
                else:
                    datasets += self._one_page(portal, url, site, item)
            for url in (item.get("appeals") or []) + (item.get("cases") or []):
                datasets += self._case(case_for(url) or Case("dpea", url, dpea_fields,
                                                              publisher="DPEA"), site)
        self.end()
        self.agreed = list(dict.fromkeys(fetch.AGREED[agreed_before:]))
        if not datasets:
            raise ImportFailed(f"{path}: no application, case or search to read")
        return datasets

    # -------------------------------------------------------------- reading

    def _led(self, url: str) -> bool:
        """Is there already a lead, open or closed, for this document?"""
        return bool(self.store is not None and self.store.query(
            "SELECT 1 FROM deferred WHERE source_url=? AND status!='rejected' LIMIT 1", (url,)))

    def _areas_list(self) -> list[dict]:
        if self._areas is None:
            got = self.read(AREAS, area_rows, parse="json", keep="json", sig="planit-areas/1")
            self._areas = got[0] if got else []
        return self._areas

    def _placed(self, meta: dict, base: str, reference: str) -> list[Dataset]:
        """Where the application is, from PlanIt, for a page that gives none."""
        host = urlsplit(base).netloc
        area = None if host in PLANIT_AREAS else (
            area_for(self._areas_list(), url=base) or {}).get("area_name")
        where = planit_url(base, reference, area)
        if not where:
            return []
        got = self.read(where, lambda body, ref=reference: planit_rows(body, ref))
        return [_dataset({**meta, "observed": got[1]}, "planit", got[0], url=where)] \
            if got is not None else []

    def _documents(self, listed: list[tuple[str, str]]) -> tuple[list, list]:
        # a reading reused from the log is filtered again: the rules may have
        # grown since it was kept
        listed = [(d, v) for d, v in listed if worth_reading(v.rsplit(" | ", 1)[0])]
        return listed, [(d, v) for d, v in listed if not self._led(v.rsplit(" | ", 1)[-1])]

    def _idox(self, portal: Idox, url: str, site: str, item: dict) -> list[Dataset]:
        out: list[Dataset] = []
        host = urlsplit(url).netloc
        authority = item.get("authority") or AUTHORITIES.get(host) or host
        summary_page, *tabs = portal.pages(url)
        got = self.read(summary_page.url, summary_page.reduce)
        if got is None:
            return out
        summary, observed = got
        named = dict(summary).get("Published by")
        # its table's row, or the page heading where a council shows no table
        reference = portal.reference(dict(summary), summary_page.url) or ""
        meta = {"kind": "idox", "portal": "idox", "site": site,
                "authority": named or authority, "authority_quoted": bool(named),
                "base": summary_page.url, "reference": reference, "observed": observed}
        out.append(_dataset(meta, "summary", summary, url=summary_page.url))
        for page in tabs:
            got = self.read(page.url, page.reduce)
            if got is not None:
                out.append(_dataset({**meta, "observed": got[1]}, page.tab, got[0],
                                    url=page.url))
        out += self._placed(meta, summary_page.url, reference)
        if reference and permit_type(reference) != "pan":
            docs = portal.documents(url)
            got = self.read(docs.url, docs.reduce)
            if got is not None:
                listed, fresh = self._documents(got[0])
                out.append(_dataset({**meta, "observed": got[1], "documents_tab": docs.url,
                                     "fresh": fresh}, "documents", listed, url=docs.url))
        return out

    def _one_page(self, portal: Portal, url: str, site: str, item: dict) -> list[Dataset]:
        """A portal that shows an application on one page (Atrium, Ocella) or
        one record (Agile): one reading, every record cites it."""
        [page] = portal.pages(url)
        got = self.read(page.url, page.reduce, parse=page.parse)
        if got is None:
            return []
        rows, observed = got
        named = dict(rows).get("Published by")
        base = portal.docket(url)
        known = area_for(self._areas_list(), url=base) if not named and not item.get(
            "authority") else None
        authority = named or item.get("authority") or (known or {}).get("long_name") \
            or urlsplit(base).netloc
        docs = [(d, v) for d, v in rows if re.fullmatch(r"\d{2}/\d{2}/\d{4}", d)]
        _, fresh = self._documents(docs)
        meta = {"kind": portal.product, "portal": portal.product, "site": site,
                "authority": authority, "authority_quoted": bool(named), "base": base,
                "observed": observed, "documents_tab": base, "fresh": fresh,
                "locator": "application"}
        out = [_dataset(meta, "all", rows, url=page.url)]
        reference = portal.reference(dict(rows), base)
        placed = portal.value(dict(rows), "easting") and portal.value(dict(rows), "northing")
        if reference and not placed:
            out += self._placed({**meta, "reference": reference}, base, reference)
        return out

    def _case(self, case: Case, site: str) -> list[Dataset]:
        meta: dict[str, Any] = {"kind": case.service, "site": site}
        if case.service == "nsip":
            ref = nsip_reference(case.url)
            got = self.read(NSIP_REGISTER, lambda body, r=ref: nsip_rows(body, r),
                            keep="json", sig=f"project={ref}")
            if got is None:
                return []
            meta.update(reference=ref, page=case.url, observed=got[1])
            out = [_dataset(meta, "nsip", [tuple(r) for r in got[0]], url=NSIP_REGISTER,
                            publisher=case.publisher)]
            page = self.read(case.url, case.reduce)
            if page is not None:
                out.append(_dataset({**meta, "observed": page[1]}, "nsip_page", page[0],
                                    url=case.url, publisher=case.publisher))
            return out
        got = self.read(case.url, case.reduce)
        if got is None:
            return []
        return [_dataset({**meta, "observed": got[1]}, case.service, got[0], url=case.url,
                         publisher=case.publisher)]

    def _search(self, item: dict) -> list[Dataset]:
        """PlanIt's search, read into candidates for each nation's scope (D64)."""
        if item.get("search") != "planit":
            raise ImportFailed(f"no search called {item.get('search')!r}: the one analects reads "
                               "is `search: planit`")
        scopes = item.get("scopes") or {}
        if not isinstance(scopes, dict) or not scopes:
            raise ImportFailed("a search says which scope each nation's applications go to: "
                               "scopes: {England: england-data-centres, Wales: …}")
        self._check_scopes(scopes)
        terms = item.get("terms") or ["data centre"]
        since = str(item.get("since") or since_default())
        until = str(item["until"]) if item.get("until") else None
        areas = self._areas_list()
        hits: dict[str, dict] = {}
        listings = []
        for term in terms:
            url = search_url(term, since, until)
            got = self.read(url, hit_rows, parse="json", keep="json",
                            sig=f"planit-search/1:{term}:{since}:{until}",
                            next_page=next_search_page(term, since, until), pages=20)
            if got is None:
                continue
            listings.append((url, term, len(got[0]), got[1]))
            for hit in got[0]:
                hits.setdefault(hit["name"], hit)
        about = {n: h for n, h in hits.items()
                 if "withheld" in h or ABOUT.search(h.get("description", ""))}
        self.searches.append({"scopes": scopes, "hits": list(about.values()), "areas": areas,
                              "since": since, "read": len(hits)})
        return [_dataset({"observed": seen, "hits": n, "term": term, "since": since},
                         "search", [("search", f'"{term}" since {since}'), ("hits", str(n))],
                         url=url, publisher="PlanIt")
                for url, term, n, seen in listings]

    def _check_scopes(self, scopes: dict) -> None:
        from ...scopes import channels, scope_get
        if self.store is None:
            return
        for nation, scope in scopes.items():
            try:
                sc = scope_get(self.store, _schema(self.store), scope)
            except Exception as exc:                        # noqa: BLE001
                raise ImportFailed(f"{nation}: {exc}") from exc
            if not any(c["name"] == SEARCH_CHANNEL for c in channels(self.store, scope)):
                raise ImportFailed(f"{scope} has no {SEARCH_CHANNEL} channel: add the pack's "
                                   f"channels first (analects scope channel from-pack {scope})")
            if FOLLOW_UP not in [x["rule"] for x in sc["exclusions"]]:
                raise ImportFailed(f"{scope} does not exclude what is plainly not a proposal. "
                                   f'Add the rule: analects scope add {scope} --exclude "{FOLLOW_UP}"')

    # -------------------------------------------------------------- finishing

    def finish(self, store, schema, changeset_id: str) -> list[dict]:
        """Place each site at its earliest application's point (D58), and in
        the nation its quoted council lies in (D59); record what a search
        found as candidates of each nation's scope (D64)."""
        from ...geo import locate, place
        from ...writes import resolve_ref
        ids = []
        for name in dict.fromkeys(getattr(self, "sites", [])):
            try:
                ids.append(resolve_ref(store, schema, name, "data_center"))
            except Exception:                               # noqa: BLE001 - not held
                continue
        out = (locate(store, schema, ids, changeset_id=changeset_id)
               + place(store, schema, ids, changeset_id=changeset_id))
        out += [{"agreed": host} for host in getattr(self, "agreed", [])]
        for search in getattr(self, "searches", []):
            out += record_search(store, schema, search)
        self.searches = []
        return out

    def records(self, data: Dataset, limit: int | None = None) -> Iterator[Record]:
        meta = data.meta
        if not meta:
            yield Record(subject=data.url, locator="page", quote="", ops=[],
                         skip=data.text)
            return
        made = {"summary": R.summary, "dates": R.dates, "comments": R.comments,
                "details": R.details, "dpea": R.dpea, "planit": R.planit,
                "documents": R.documents, "all": R.whole_page, "pins": R.pins,
                "nsip": R.nsip, "nsip_page": R.nsip, "pedw": R.pedw,
                "unread_portal": R.unread_portal, "search": _search_record,
                }[meta["tab"]](data, meta)
        for record in (made if isinstance(made, list) else [made]):
            if record:
                yield record


IMPORTER = Planning()


def _schema(store):
    from ...config import graph_schema
    return graph_schema(store.path)


def _unread(url: str) -> str:
    return AUTHORITIES.get(urlsplit(url).netloc, urlsplit(url).netloc)


def _dataset(meta: dict, tab: str, rows: list[tuple[str, str]], *, url: str,
             publisher: str | None = None) -> Dataset:
    return Dataset(text=rows_text(rows, NOTHING), url=url,
                   source_type="aggregator" if tab in ("planit", "search") else "official_record",
                   publisher=publisher or {"dpea": "DPEA", "planit": "PlanIt"}.get(
                       tab, meta.get("authority")),
                   published_at=meta.get("observed") or None, rows=rows,
                   meta={**meta, "tab": tab})


def _search_record(data: Dataset, meta: dict) -> Record:
    return Record(subject=f'PlanIt search "{meta["term"]}"', locator="search", quote="",
                  ops=[], skip=f"{meta['hits']} hits, recorded as candidates of their "
                               "nation's scope — pointers, never claims (D38, D64)")


# ------------------------------------------------------------------ candidates


def held_sites(store) -> dict[tuple[str, str], str]:
    """The applications held, by (host, reference), and the site each is for."""
    import json
    out = {}
    for row in store.query(
            "SELECT n.value AS number, d.value AS docket, s.value AS site FROM claims n "
            "JOIN claims d ON d.entity_id=n.entity_id AND d.property='docket_url' "
            "JOIN claims s ON s.entity_id=n.entity_id AND s.property='for' "
            "WHERE n.property='permit_number' AND n.status IN ('staged','merged') "
            "AND n.retracted=0 AND s.retracted=0"):
        number = str(json.loads(row.number).get("value", "")).casefold()
        host = urlsplit(str(json.loads(row.docket).get("value", ""))).netloc
        out[(host, number)] = str(json.loads(row.site).get("value", ""))
    return out


def record_search(store, schema, search: dict) -> list[dict]:
    """What a search found, as candidates of each nation's scope: matched when
    the application is held, excluded when it is plainly not a proposal, open
    otherwise — and counted, with the portals they are on (D64)."""
    from ...scopes import sweep_record
    held = held_sites(store)
    by_scope: dict[str, list[dict]] = {}
    products: dict[str, dict[str, int]] = {}
    skipped = 0
    for hit in search["hits"]:
        nation = nation_of(hit, search["areas"])
        scope = search["scopes"].get(nation or "")
        if not scope:
            skipped += 1
            continue
        area = area_for(search["areas"], name=hit.get("area_name")) or {}
        url = hit.get("url") or ""
        portal = portal_for(url)
        kind = portal.product.capitalize() if portal else (
            unread_product(url).split(" (")[0] if unread_product(url)[:1].isupper() else "other")
        products.setdefault(scope, {})[kind] = products.get(scope, {}).get(kind, 0) + 1
        words = hit.get("description") or hit.get("withheld") or ""
        cand: dict[str, Any] = {
            "name": hit["name"], "channel": SEARCH_CHANNEL, "url": url or None,
            "note": "; ".join(x for x in (hit.get("app_size"), hit.get("app_type"),
                                          hit.get("app_state"), hit.get("start_date")) if x)
                    + f": {words[:200]}",
            "fields": {"country": "GB", "region": nation,
                       **({"planning_authority": area["long_name"]}
                          if area.get("long_name") else {})}}
        site = held.get((urlsplit(url).netloc, str(hit.get("uid", "")).casefold()))
        why_not = not_a_proposal(hit)
        if site:
            cand.update(member=site, why=f"its application {hit.get('uid')} is held for it")
        elif why_not:
            cand["excluded"] = {"rule": FOLLOW_UP, "why": why_not}
        by_scope.setdefault(scope, []).append(cand)
    out = []
    for scope, cands in by_scope.items():
        got = sweep_record(store, schema, scope, {
            "checked": [{"channel": SEARCH_CHANNEL,
                         "note": f"PlanIt's search since {search['since']}: "
                                 f"{len(cands)} application(s) in this scope"}],
            "candidates": cands}, surface="import")
        recorded = got.get("candidates") or []
        tally: dict[str, int] = {}
        for c in recorded:
            key = "seen before" if c.get("seen_before") else c.get("disposition", "open")
            tally[key] = tally.get(key, 0) + 1
        out.append({"search": scope, "names": len(recorded), **tally,
                    "portals": products.get(scope, {})})
    if skipped:
        out.append({"search": "(no scope)", "names": skipped,
                    "why": "in a nation the search was not asked to record"})
    return out


__all__ = ["IMPORTER", "Planning", "AUTHORITIES", "iso_date"]
