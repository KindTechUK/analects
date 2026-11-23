"""Who represents a site, and how they voted (D62): the public site's pages.

An elected representative is named for what they did in office, from the
official record: an MSP from the Scottish Parliament's own data, a councillor
from Democracy Club's record of their election, a committee's vote from its
minute. Nobody else is named. The site's last check — a titled person refuses
a page — still runs, and the names of the office holders a page shows are the
one thing it steps over.

Everything here is read from what the graph believes — the current-values table
and its per-type views, on the read-only connection the site is built on — so
an entity merged into another, a retracted claim and a superseded value are
already accounted for, as on every other page (D50).
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Any

#: The ids an office holder is held by: each is an official record's or a
#: listed register's, so nobody reaches these pages from a news report.
OFFICE_IDS = ("scottish_parliament_person_id", "democracy_club_person_id",
              "parliament_member_id")
#: What a seat is, by its GSS code: the office it makes its holder, and the
#: property that names it. One person can hold a ward and a Holyrood seat at
#: once, so a role is a seat held, never the person's `house` (D62).
ROLES = {"S13": ("councillor for", "ward"),
         "S16": ("MSP for", "constituency"),
         "S17": ("regional MSP for", "electoral_region"),
         "S14": ("MP for", "constituency"),
         "E14": ("MP for", "constituency"),
         "W07": ("MP for", "constituency")}
#: Offices whose names read like a person's title.
OFFICE_TITLES = ("Lord Provost", "Provost")
DECISION_SAID = {"aye": "for", "no": "against", "abstain": "abstained",
                 "motion": "for the motion", "amendment": "for the amendment",
                 "teller": "teller", "absent": "absent"}
RESULT_SAID = {"passed": "carried", "rejected": "defeated",
               "motion_carried": "the motion carried",
               "amendment_carried": "the amendment carried",
               "agreed": "agreed without a vote"}
#: Who decides an application (D62): in a table cell, and in a sentence.
LEVEL = {"delegated": ("officers decide", "council officers, under delegated powers"),
         "committee": ("committee decides", "the council's planning committee"),
         "full_council": ("full council decides", "the full council"),
         "local_review_body": ("local review body", "the council's local review body"),
         "reporter": ("a reporter decides", "a Scottish Government reporter"),
         "ministers": ("Ministers decide", "Scottish Ministers"),
         # England and Wales (D64)
         "inspector": ("an inspector decides", "a planning inspector"),
         "secretary_of_state": ("the Secretary of State decides", "the Secretary of State"),
         "welsh_ministers": ("Welsh Ministers decide", "Welsh Ministers")}
MOTION_PAGE = "https://www.parliament.scot/chamber-and-committees/votes-and-motions/{}"
QUESTION_PAGE = ("https://www.parliament.scot/chamber-and-committees/questions-and-answers/"
                 "question?ref={}")
ATTRIBUTION = {
    "data.parliament.scot": "Contains information licensed under the Scottish Parliament "
                            "Copyright Licence.",
    "candidates.democracyclub.org.uk": "Councillors from Democracy Club, CC BY 4.0.",
    "mapit.mysociety.org": "Wards, constituencies and regions from mySociety's MapIt: "
                           "contains Ordnance Survey and ONS data © Crown copyright and "
                           "database right.",
    "epoch.ai": "Data centres from Epoch AI's Frontier Data Centers dataset, CC BY 4.0; "
                "its figures are Epoch AI's own estimates.",
}


def _rows(conn, sql: str, params: tuple = ()) -> list[dict]:
    cur = conn.execute(sql, params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _shown(claim_ids: Any, hidden: set[str]) -> bool:
    """A value is shown unless every claim behind it is kept local."""
    ids = json.loads(claim_ids) if isinstance(claim_ids, str) else list(claim_ids or [])
    return not ids or any(i not in hidden for i in ids)


def _num(v: Any) -> Any:
    return int(v) if isinstance(v, float) and v.is_integer() else v


def code(value: Any) -> str | None:
    m = re.search(r"\(([A-Z]\d{8})\)\s*$", str(value or ""))
    return m.group(1) if m else None


# ------------------------------------------------------------ who they are


def _visible(conn, rows: list[dict], type_name: str, hidden) -> list[dict]:
    from .views import visible
    return visible(conn, rows, type_name, hidden)


def office_holders(conn, hidden: set[str]) -> dict[str, dict]:
    """Every person held as an office holder, with each seat they hold now."""
    cond = " OR ".join(f"{p} IS NOT NULL" for p in OFFICE_IDS)
    people = {r["id"]: r for r in _visible(conn, _rows(conn, f"SELECT * FROM v_person WHERE {cond}"),
                                          "person", hidden)
              if r["id"] not in hidden}
    extra: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for r in _rows(conn, "SELECT entity_id, property, value, claim_ids FROM current_values "
                         "WHERE type='person' AND kind='property' AND standing='current' "
                         "AND property IN ('seat_code', 'aliases')"):
        if r["entity_id"] in people and _shown(r["claim_ids"], hidden):
            extra[r["entity_id"]][r["property"]].append(r["value"])
    out = {}
    for pid, p in people.items():
        seats = []
        for c in sorted(extra[pid]["seat_code"]):
            role, prop = ROLES.get(c[:3], ("representative for", "constituency"))
            seats.append({"code": c, "role": role, "seat": p.get(prop)})
        out[pid] = {"id": pid, "name": p.get("name") or pid,
                    "aliases": extra[pid]["aliases"], "party": p.get("party"),
                    "status": p.get("status"), "seats": seats,
                    "claim_ids": p.get("claim_ids")}
    return out


def office_names(holders: dict[str, dict]) -> list[str]:
    """The words the titled-person check steps over: office holders' own names,
    longest first, and the offices that read like a title (D62)."""
    names = {n for h in holders.values() for n in [h["name"], *h["aliases"]] if n}
    return sorted(names | set(OFFICE_TITLES), key=len, reverse=True)


def names_nobody(text: str, stepped: list[str]) -> bool:
    """Does the text name no titled person other than an office holder? A
    motion that agrees with a company's founder, by title, names someone who
    holds no office: the page gives its reference and its link, and not its
    words (D62)."""
    from .importers.planning.common import PERSON
    for name in stepped:
        text = text.replace(name, "·")
    return not PERSON.search(text)


WITHHELD = ("<span class='muted'>its words name someone who holds no office: read them on "
            "the Parliament's site</span>")


def seats_of(site: dict) -> dict[str, str]:
    """A site's seats, from its row in the site's own view."""
    return {p: site[p] for p in ("council_ward", "holyrood_constituency", "holyrood_region",
                                 "westminster_constituency")
            if site.get(p)}


def representing(holders: dict[str, dict], seats: dict[str, str]) -> list[tuple[dict, dict]]:
    """Who sits for a site's ward, constituency and region, by GSS code: one row
    per seat held, so a councillor who is also an MSP is listed for each."""
    codes = {code(v): p for p, v in seats.items() if code(v)}
    order = {"council_ward": 0, "holyrood_constituency": 1, "holyrood_region": 2,
             "westminster_constituency": 3}
    out = [(h, s) for h in holders.values() for s in h["seats"] if s["code"] in codes]
    return sorted(out, key=lambda hs: (order[codes[hs[1]["code"]]], hs[0]["name"]))


# ------------------------------------------------------------ how they voted


def held_on(store, pid: str, prop: str, day: str, cfg=None) -> Any:
    """What a person held on a day, from every spell the graph holds of it — the
    engine's history, merged entities included. A 2023 vote is shown with the
    party and seat of 2023, not of today."""
    from .claims import history
    from .config import load_config
    live = [h for h in history(store, pid, prop, cfg or load_config())
            if h["status"] == "merged" and not h["retraction"]
            and (not h["valid_from"] or h["valid_from"] <= day)
            and (not h["valid_to"] or h["valid_to"] > day)]
    return live[0]["value"].get("value") if live else None


def votes(conn, hidden: set[str], store=None, cfg=None) -> list[dict]:
    """The Holyrood and council votes held — never a Commons division, which no
    page here shows — each with every member's recorded decision, and for a
    Holyrood division the party and seat each held that day."""
    held = [dict(v, **{k: _num(v.get(k)) for k in ("ayes", "noes", "for_motion",
                                                   "for_amendment")})
            for v in _visible(conn, _rows(conn, "SELECT * FROM v_vote WHERE house IN "
                                                "('scottish_parliament', 'council')"),
                              "vote", hidden)
            if v["id"] not in hidden]
    ids = {v["id"] for v in held}
    casts: dict[str, dict[str, str]] = defaultdict(dict)
    cast_claims: dict[str, list[str]] = defaultdict(list)
    for r in _rows(conn, "SELECT cv.entity_id AS vote, cv.object_id AS person, j.value AS claim, "
                         "json_extract(c.value, '$.attributes.decision') AS decision "
                         "FROM current_values cv, json_each(cv.claim_ids) j "
                         "JOIN claims c ON c.id = j.value WHERE cv.type = 'vote' "
                         "AND cv.kind = 'relation_in' AND cv.property = 'cast' "
                         "AND cv.standing = 'current'"):
        if r["vote"] in ids and r["claim"] not in hidden and r["person"] not in hidden:
            casts[r["vote"]].setdefault(r["person"], r["decision"])
            cast_claims[r["vote"]].append(r["claim"])
    memo: dict[tuple, Any] = {}

    def on(pid: str, prop: str, day: str) -> Any:
        if (pid, prop, day) not in memo:
            memo[pid, prop, day] = held_on(store, pid, prop, day, cfg)
        return memo[pid, prop, day]

    for v in held:
        v["casts"] = casts[v["id"]]
        v["cast_claims"] = cast_claims[v["id"]]
        v["as_voted"] = ({p: (on(p, "party", v["date"]),
                             on(p, "constituency", v["date"])
                             or on(p, "electoral_region", v["date"]))
                          for p in v["casts"]}
                         if store is not None and v.get("house") == "scottish_parliament"
                         and v.get("date") else {})
        # a committee's vote links to its minute: the record its result is quoted from
        found = sources_for(conn, claims_of(v), hidden) if v.get("house") == "council" else []
        v["source"] = next((s for s in found if s["source_type"] == "official_record"), None)
    return held


def statements(conn, hidden: set[str]) -> list[dict]:
    """The Holyrood questions and motions held, each with its answer."""
    rows = {r["id"]: dict(r) for r in _visible(conn, _rows(
        conn, "SELECT * FROM v_statement WHERE venue IN ('holyrood_question', "
              "'holyrood_motion', 'holyrood_answer')"), "statement", hidden)
            if r["id"] not in hidden}
    for r in _rows(conn, "SELECT entity_id, property, object_id, claim_ids FROM current_values "
                         "WHERE type='statement' AND kind='relation' AND standing='current' "
                         "AND property IN ('made_by', 'answers')"):
        if r["entity_id"] in rows and _shown(r["claim_ids"], hidden):
            rows[r["entity_id"]][f"{r['property']}_id"] = r["object_id"]
    answers = {s["answers_id"]: s for s in rows.values()
               if s["venue"] == "holyrood_answer" and s.get("answers_id")}
    asked = [s | {"answer": answers.get(s["id"])} for s in rows.values()
             if s["venue"] != "holyrood_answer"]
    return sorted(asked, key=lambda s: (s.get("date") or "", s.get("holyrood_reference") or ""),
                  reverse=True)


def sources_for(conn, claim_ids: set[str], hidden: set[str]) -> list[dict]:
    """The sources behind the values a page shows, for the sources page."""
    ids = sorted(i for i in claim_ids if i and i not in hidden)
    out = {}
    for chunk in (ids[i:i + 500] for i in range(0, len(ids), 500)):
        marks = ",".join("?" for _ in chunk)
        for r in _rows(conn, f"SELECT s.url, s.url_raw AS href, s.domain, s.source_type, "
                             f"s.publisher, s.published_at FROM claims c "
                             f"JOIN events e ON e.id = c.event_id "
                             f"JOIN sources s ON s.id = e.source_id WHERE c.id IN ({marks})",
                       tuple(chunk)):
            out[r["url"]] = r
    return list(out.values())


def claims_of(*rows: Any) -> set[str]:
    out: set[str] = set()
    for r in rows:
        if not r:
            continue
        ids = r.get("claim_ids") if isinstance(r, dict) else r
        out |= set(json.loads(ids) if isinstance(ids, str) else ids or [])
    return out


# ------------------------------------------------------------ the order they were taken


def _group(v: dict) -> str:
    ref = v.get("holyrood_motion_reference") or ""
    return ref.split(".")[0] if ref else v["id"]


def _order(v: dict) -> tuple:
    """Holyrood decides a motion's amendments before the motion itself: that is
    the order, whatever agenda ids a row carries or lacks; then the agenda item,
    then the reference."""
    ref = v.get("holyrood_motion_reference") or ""
    item = str(v.get("item") or "")
    return ("." not in ref, int(item) if item.isdigit() else 0, ref)


def divisions(held_votes: list[dict]) -> dict[str, list[dict]]:
    """Holyrood's divisions by motion, each group in the order taken."""
    groups: dict[str, list[dict]] = {}
    for v in held_votes:
        if v.get("house") == "scottish_parliament":
            groups.setdefault(_group(v), []).append(v)
    for divs in groups.values():
        divs.sort(key=_order)
    return groups


def amended_by(v: dict, divs: list[dict]) -> list[str]:
    """The amendments agreed to a motion, when this division is on the motion
    itself: then it was on the words as amended, never the words lodged."""
    ref = v.get("holyrood_motion_reference") or ""
    if not ref or "." in ref:
        return []
    return [x["holyrood_motion_reference"] for x in divs if x.get("result") == "passed"
            and "." in (x.get("holyrood_motion_reference") or "")]


def labels(held_votes: list[dict]) -> dict[str, str]:
    """Each Holyrood division's name on a page: a motion put after amendments
    were agreed is "as amended"."""
    out = {}
    for divs in divisions(held_votes).values():
        for d in divs:
            own = d.get("holyrood_motion_reference") or d.get("title") or d["id"]
            out[d["id"]] = f"{own} (as amended)" if amended_by(d, divs) else own
    return out


# ------------------------------------------------------------ the pages


class Voice:
    """How a page says a source's words: in full, unless they name a titled
    person who holds no office (D62); then a title gives way to its reference,
    and a text to a pointer to the record."""

    def __init__(self, holders: dict[str, dict]):
        self.stepped = office_names(holders)

    def ok(self, text: str | None) -> bool:
        return names_nobody(text or "", self.stepped)

    def text(self, text: str | None) -> str:
        from .site import e
        return e(text) if self.ok(text) else WITHHELD

    def title(self, text: str | None, instead: str) -> str:
        from .site import e
        return e(text if self.ok(text) else instead)


def _who(h: dict | None) -> str:
    from .site import e
    if not h:
        return "<span class='muted'>not held</span>"
    return e(h["name"])


def _seat(h: dict | None) -> str:
    if not h:
        return ""
    return "; ".join(s["seat"] or s["code"] for s in h["seats"])


def representatives_page(holders: dict[str, dict], held_votes: list[dict],
                         asked: list[dict], decided: dict[str, dict], built: str,
                         nation: str | None = "Scotland", sections: list[str] | None = None
                         ) -> str:
    """`sections`: the places of a sectioned site (D66f). Scotland's Parliament is
    read; the others' representatives are not yet, and the page says so."""
    from .site import _day, e
    say = Voice(holders)
    also: list[str] = []
    if sections:
        nation = "Scotland" if "Scotland" in sections else None
        also = [n for n in sections if n != "Scotland"]
    if nation != "Scotland":
        # MPs, English councillors and the Senedd are not read yet (D64): the
        # page says so rather than showing a Parliament that is not theirs
        out = ["<h1>How their representatives voted</h1><p class='lede'>Elected "
               "representatives are named here for what they did in office, from the "
               "official record: each council's minutes. Members of Parliament and of the "
               "Senedd, and the councillors elected for each site, are not read yet. "
               "Nobody else is named: not the officers, not the applicants' agents, and not "
               "anyone who wrote in or spoke.</p>"]
        return "".join(out + _councils(held_votes, holders, decided, say))
    out = ["<h1>How their representatives voted</h1><p class='lede'>Elected "
           "representatives are named here for what they did in office, from the official "
           "record: the Scottish Parliament's own data, and each council's minutes. Each "
           "vote is linked to its record. "
           + (f"For {e(' and '.join(also))}, Members of Parliament and of the Senedd, and the "
              "councillors elected for each site, are not read yet. " if also else "")
           + "Nobody else is named: not the officers, not the applicants' agents, and not "
           "anyone who wrote in or spoke.</p>"]
    groups = divisions(held_votes)
    out.append("<h2>At Holyrood</h2>")
    if not groups:
        out.append("<p class='muted'>No division held yet.</p>")
    for ref, divs in sorted(groups.items(), key=lambda g: max(d["date"] or "" for d in g[1]),
                            reverse=True):
        title = re.sub(r"\s*\([^)]*\)$", "", divs[-1].get("title") or ref)
        out.append(f"<h3>{say.title(title, ref)} — {e(_day(divs[-1]['date']))}</h3>"
                   f"<p><a href='{e(MOTION_PAGE.format(ref))}'>{e(ref)} on the Parliament's "
                   "site</a>. The divisions in the order they were taken: an amendment agreed "
                   "changes the words the next division is on, so a vote for the motion at "
                   "the end is for the motion as amended, not as lodged.</p><ol>")
        for d in divs:
            agreed = amended_by(d, divs)
            words = (f"<p class='muted'>As lodged, before those amendments, it read:</p>"
                     f"<blockquote>“{say.text(d['motion'])}”</blockquote>" if agreed else
                     f"<blockquote>“{say.text(d['motion'])}”</blockquote>") \
                if d.get("motion") else ""
            out.append(f"<li><b>{e(d.get('holyrood_motion_reference'))}</b>"
                       + (f", the motion as amended by {e(', '.join(agreed))}" if agreed
                          else "") + ": "
                       f"{e(RESULT_SAID.get(d.get('result') or '', d.get('result') or ''))}"
                       + (f", {e(d['ayes'])} for and {e(d['noes'])} against"
                          if d.get("ayes") is not None else "")
                       + words + "</li>")
        out.append("</ol>")
        # party and seat as they were on the day of the vote
        then = {p: pair for d in divs for p, pair in d.get("as_voted", {}).items()}
        voters = sorted({p for d in divs for p in d["casts"]},
                        key=lambda p: ((then.get(p) or (None,))[0]
                                       or (holders.get(p) or {}).get("party") or "",
                                       (holders.get(p) or {}).get("name") or p))
        out.append(f"<p class='muted'>Party and seat as on {e(_day(divs[-1]['date']))}.</p>"
                   "<div class='wrap'><table><tr><th>Member</th><th>Party</th><th>Seat</th>"
                   + "".join(f"<th>{e(d.get('holyrood_motion_reference'))}</th>" for d in divs)
                   + "</tr>")
        for p in voters:
            h = holders.get(p)
            party, seat = then.get(p) or ((h or {}).get("party"), _seat(h))
            out.append(f"<tr><td>{_who(h)}</td><td>{e(party or '')}</td>"
                       f"<td>{e(seat or '')}</td>" + "".join(
                           f"<td>{e(DECISION_SAID.get(d['casts'].get(p) or '', '—'))}</td>"
                           for d in divs) + "</tr>")
        out.append("</table></div><p class='muted'>A member not listed against a division "
                   "did not vote in it; that is not an abstention.</p>")

    if asked:
        out.append("<h2>Questions and motions on data centres</h2><div class='wrap'><table>"
                   "<tr><th>Date</th><th>Reference</th><th>Member</th><th>The words</th>"
                   "<th>Answer</th></tr>")
        for s in asked:
            page = (QUESTION_PAGE if s["venue"] == "holyrood_question" else MOTION_PAGE)
            ref, ans = s.get("holyrood_reference") or "", s.get("answer")
            out.append(
                f"<tr><td>{e(_day(s.get('date')))}</td><td><a href='{e(page.format(ref))}'>"
                f"{e(ref)}</a></td><td>{_who(holders.get(s.get('made_by_id')))}</td>"
                f"<td>{say.text(s.get('quote'))}</td><td>"
                + (f"{_who(holders.get(ans.get('made_by_id')))}, {e(_day(ans.get('date')))}: "
                   f"{say.text(ans.get('quote'))}" if ans else
                   ("<span class='muted'>not answered yet</span>"
                    if s["venue"] == "holyrood_question" else ""))
                + "</td></tr>")
        out.append("</table></div>")

    return "".join(out + _councils(held_votes, holders, decided, say))


def _councils(held_votes: list[dict], holders: dict[str, dict], decided: dict[str, dict],
              say: Voice) -> list[str]:
    council = [v for v in held_votes if v.get("house") == "council"]
    out = ["<h2>At the councils' committees</h2>"]
    if not council:
        out.append("<p class='muted'>No committee vote held yet.</p>")
    for v in sorted(council, key=lambda v: v.get("date") or "", reverse=True):
        out.append(committee_vote(v, holders, decided.get(v["id"]), depth=0, say=say))
    return out


def committee_vote(v: dict, holders: dict[str, dict], app: dict | None, depth: int,
                   say: Voice | None = None) -> str:
    from .site import _day, e
    say = say or Voice(holders)
    up = "../" * depth
    by_side: dict[str, list[str]] = {}
    for p, side in v["casts"].items():
        by_side.setdefault(side, []).append(_who(holders.get(p)))
    src = v.get("source") or {}
    return (f"<h3>{e(v.get('held_by') or 'Committee')}, {e(_day(v.get('date')))}"
            + (f", item {say.title(v['item'], '')}" if v.get("item") else "") + "</h3>"
            + (f"<p>On <a href='{up}application/{e(app['id'])}.html'>"
               f"{e(app.get('permit_number') or app['name'])}</a>, {e(app.get('for') or '')}"
               "</p>" if app else "")
            + (f"<p>Motion:</p><blockquote>“{say.text(v['motion'])}”</blockquote>"
               if v.get("motion") else "")
            + (f"<p>Amendment:</p><blockquote>“{say.text(v['amendment'])}”</blockquote>"
               if v.get("amendment") else "")
            + f"<p><b>{e(RESULT_SAID.get(v.get('result') or '', v.get('result') or ''))}"
            + (f": {e(v['for_motion'])} for the motion, {e(v['for_amendment'])} for the "
               "amendment"
               if v.get("for_motion") is not None and v.get("for_amendment") is not None else "")
            + ".</b> "
            + " ".join(f"{e(DECISION_SAID.get(side, side)).capitalize()}: "
                       f"{', '.join(sorted(names))}." for side, names in sorted(by_side.items()))
            + (f" <a href='{e(src.get('href') or src['url'])}'>The minute</a>."
               if src.get("url") else "")
            + "</p>")


def who_represents(site: dict, holders: dict[str, dict], held_votes: list[dict]) -> str:
    """A site page's section: its ward, constituency and region, who sits for each,
    and how each voted on what is held."""
    from .site import e
    seats = seats_of(site)
    if not seats:
        return ("<h2>Who represents this site</h2><p class='muted'>Not yet placed in a ward "
                "or constituency: that needs the site's point.</p>")
    words = {"council_ward": "Ward", "holyrood_constituency": "Scottish Parliament "
             "constituency", "holyrood_region": "Scottish Parliament region",
             "westminster_constituency": "UK Parliament constituency"}
    out = ["<h2>Who represents this site</h2><p>"
           + " · ".join(f"{words[p]}: {e(v)}" for p, v in seats.items())
           + " <span class='muted'>(the areas its point lies in, from MapIt)</span></p>"]
    people = representing(holders, seats)
    if not people:
        out.append("<p class='muted'>No representative for these seats is held yet.</p>")
        return "".join(out)
    named = labels(held_votes)
    ordered = sorted(held_votes, key=lambda v: (v.get("date") or "", _order(v)))
    out.append("<div class='wrap'><table><tr><th>Representative</th><th>Seat</th>"
               "<th>Party</th><th>Their votes held</th></tr>")
    for h, seat in people:
        cast = [f"{e(named.get(v['id']) or v.get('holyrood_motion_reference') or v.get('title'))}: "
                f"{e(DECISION_SAID.get(v['casts'][h['id']], v['casts'][h['id']]))}"
                for v in ordered if h["id"] in v["casts"]]
        out.append(f"<tr><td>{e(h['name'])}</td><td>{e(seat['role'])} "
                   f"{e(seat['seat'] or seat['code'])}</td><td>{e(h.get('party') or '')}</td><td>"
                   + ("; ".join(cast) or "<span class='muted'>none held</span>")
                   + "</td></tr>")
    out.append("</table></div><p><a href='../representatives.html'>How their "
               "representatives voted</a>, with what each vote was on.</p>")
    return "".join(out)
