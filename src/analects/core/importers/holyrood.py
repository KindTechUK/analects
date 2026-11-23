"""MSPs, how they voted on the motions that matter, and what they asked — from
the Scottish Parliament's open data (D62).

    https://data.parliament.scot/api/members                   who
    https://data.parliament.scot/api/memberparties             their parties, dated
    https://data.parliament.scot/api/MemberElectionConstituencyStatuses   their seats,
    https://data.parliament.scot/api/MemberElectionregionStatuses         dated
    https://data.parliament.scot/api/votesmotion?year=Y         every MSP's vote
    https://data.parliament.scot/api/motionsquestionsanswersmotions       every motion
    https://data.parliament.scot/api/motionsquestionsanswersquestions?year=Y

The Parliament publishes whole datasets, not pages: a year of divisions is one
file, every motion ever lodged another. Each is read once, and only the rows
this importer reads are kept — the rows about the motions listed and the
questions and motions whose words match. A photograph, a birth date or a gender
is never among them (D62).

- **An MSP is named because they hold office**, from the Parliament's own
  record, with their party and seat as dated spells. Their seat's GSS code is
  kept too: region names differ between sources, and the code is what joins a
  site to who represents it.
- **A division is a vote**: its reference (S7M-01177.3), its counts and its
  result as the Parliament states them, and one `cast` per MSP who voted. "Not
  Voted" stores nothing: it is not an abstention.
- **What was voted on** is the motion's or amendment's own text, from the
  motions file. A vote for a motion is for its words at that moment; the
  amendments decided before it are divisions of their own.
- **A question** is a statement made by the MSP who lodged it, and its answer
  a statement of its own that `answers` it, made by the minister who answered.

The input names what to read:

    motions: [S7M-01177, S6M-07442]         # every division on these, and their amendments
    search: ["data centre", "data center"]  # questions and motions whose words match
    years: [2023, 2025, 2026]               # which years of divisions and questions
"""

from __future__ import annotations

import html
import json
import re
from typing import Any, Iterator

from . import Dataset, ImportFailed, Record
from .web import WebImporter

API = "https://data.parliament.scot/api"
PUBLISHER = "Scottish Parliament"
SEARCH = ("data centre", "data center")
#: How the Parliament records a member's vote, in the pack's words. "Not Voted"
#: is not here: the absence of a vote is not a decision (as for the Commons).
VOTE = {"Yes": "aye", "No": "no", "Abstain": "abstain"}
RESULT = {"Carried": "passed", "Defeated": "rejected"}
#: The fields read from each dataset. Everything else — a photograph, a birth
#: date, a gender — is dropped as the file is read, and never kept (D62).
FIELDS = {
    "members": ("PersonID", "ParliamentaryName", "PreferredName", "IsCurrent"),
    "memberparties": ("PersonID", "PartyID", "ValidFromDate", "ValidUntilDate"),
    "parties": ("ID", "ActualName"),
    "constituencies": ("ID", "ConstituencyCode", "Name"),
    "regions": ("ID", "RegionCode", "Name"),
    "MemberElectionConstituencyStatuses": ("PersonID", "ConstituencyID", "ValidFromDate",
                                           "ValidUntilDate", "ElectionStatusID"),
    "MemberElectionregionStatuses": ("PersonID", "RegionID", "ValidFromDate",
                                     "ValidUntilDate", "ElectionStatusID"),
}
MOTION_FIELDS = ("UniqueID", "EventID", "MSPID", "Party", "ApprovedDate", "Title",
                 "ItemText")
QUESTION_FIELDS = MOTION_FIELDS + ("AnswerText", "AnswerDate", "AnsweredByMSP")


def plain(value: Any) -> str:
    """The Parliament's HTML fragments as the words they show."""
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    return " ".join(html.unescape(text).replace("\xa0", " ").split())


def day(value: Any) -> str | None:
    return str(value)[:10] if value else None


def split_name(parliamentary: str) -> tuple[str, str]:
    """"Harvie, Patrick" is the Parliament's surname-first form: the one split
    the source itself makes (D31i)."""
    surname, _, given = parliamentary.partition(",")
    return surname.strip(), given.strip()


def display(member: dict) -> str:
    surname, given = split_name(member.get("ParliamentaryName") or "")
    return " ".join(p for p in ((member.get("PreferredName") or given).strip(), surname) if p)


def matches(text: str, terms: tuple[str, ...]) -> bool:
    low = text.casefold()
    return any(t.casefold() in low for t in terms)


def voted_on(reference: str, motions: tuple[str, ...]) -> bool:
    """A listed motion, or one of its amendments (S7M-01177.3)."""
    return any(reference == m or reference.startswith(m + ".") for m in motions)


def reduce(rows: list[dict], fields: tuple[str, ...]) -> list[dict]:
    return [{k: r.get(k) for k in fields} for r in rows if isinstance(r, dict)]


def vote_row(row: dict) -> dict:
    """One member's line in a division, as read: the division, the member, the vote."""
    detail, motion = row.get("Detail") or {}, row.get("Motion") or {}
    person, time = row.get("Person") or {}, row.get("Time") or {}
    return {"Reference": motion.get("Reference") or detail.get("Reference"),
            "Title": motion.get("Title"),
            "Item": detail.get("MotionAgendaItemID") or detail.get("BackupAgendaItemID"),
            "Date": day(time.get("Start")), "For": detail.get("VoteFor"),
            "Against": detail.get("VoteAgainst"), "Result": detail.get("VoteResult"),
            "PersonID": person.get("ID"), "ParliamentaryName": person.get("ParliamentaryName"),
            "DisplayName": person.get("DisplayName"), "Party": person.get("PartyName"),
            "Seat": person.get("ConstituencyRegion"), "Vote": detail.get("VoteMSP")}


# ------------------------------------------------------------------ the importer


class Holyrood(WebImporter):
    name = "holyrood"
    description = ("Scottish Parliament: MSPs with their parties and seats, every MSP's "
                   "vote on the motions listed, and the questions and motions that "
                   "mention data centres (D62)")
    reading = "the Parliament's data"

    def load(self, path: str | None, *, store=None, refresh: bool = False
             ) -> list[Dataset]:
        spec = self.begin(path, store, refresh,
                          what="a YAML file with `motions:`, `search:` and `years:`")
        motions = tuple(str(m).strip().upper() for m in spec.get("motions") or [])
        terms = tuple(str(t) for t in (spec.get("search") or SEARCH))
        years = [int(y) for y in spec.get("years") or []]
        if not years and (motions or terms):
            raise ImportFailed(f"{path}: say which `years:` to read divisions and "
                               "questions for (the Parliament publishes them a year a file)")

        def read(url: str, keep, sig: str = "") -> tuple[list[dict], str] | None:
            """A whole dataset, reduced to the rows read as it arrives; reused
            within `refresh_hours` when it was kept for the same question."""
            return self.visit.read(url, lambda body: keep(body if isinstance(body, list)
                                                         else []),
                                   parse="json", keep="json", sig=sig)

        tables: dict[str, list[dict]] = {}
        read_on: dict[str, str] = {}
        for name, fields in FIELDS.items():
            got = read(f"{API}/{name}", lambda body, f=fields: reduce(body, f))
            if got is None:
                raise ImportFailed(f"could not read {API}/{name}: "
                                   + "; ".join(self.visit.unread[-1:]))
            tables[name], read_on[f"{API}/{name}"] = got

        # the divisions on the motions listed, a year at a time
        votes: list[dict] = []
        vote_urls: dict[int, str] = {}
        for year in years if motions else []:
            url = f"{API}/votesmotion?year={year}"
            got = read(url, lambda body: [
                v for v in (vote_row(r) for r in body if isinstance(r, dict))
                if v["Reference"] and voted_on(str(v["Reference"]), motions)],
                sig="motions=" + ",".join(motions))
            if got:
                votes += [{**v, "_year": year} for v in got[0]]
                vote_urls[year], read_on[url] = url, got[1]

        # the motions: those divided on, and those whose words match
        def motion_kept(body: list) -> list[dict]:
            out = []
            for r in body:
                if not isinstance(r, dict):
                    continue
                ref = str(r.get("EventID") or "")
                words = f"{r.get('Title') or ''} {plain(r.get('ItemText'))}"
                if voted_on(ref, motions) or matches(words, terms):
                    out.append({**{k: r.get(k) for k in MOTION_FIELDS},
                                "ItemText": plain(r.get("ItemText")),
                                "Title": plain(r.get("Title"))})
            return out

        motions_read: list[dict] = []
        url = f"{API}/motionsquestionsanswersmotions"
        got = read(url, motion_kept, sig=f"motions={','.join(motions)};search={','.join(terms)}")
        if got:
            motions_read, read_on[url] = got

        def question_kept(body: list) -> list[dict]:
            out = []
            for r in body:
                if not isinstance(r, dict):
                    continue
                if matches(f"{r.get('Title') or ''} {plain(r.get('ItemText'))}", terms):
                    out.append({**{k: r.get(k) for k in QUESTION_FIELDS},
                                "Title": plain(r.get("Title")),
                                "ItemText": plain(r.get("ItemText")),
                                "AnswerText": plain(r.get("AnswerText"))})
            return out

        questions: list[dict] = []
        question_urls: dict[int, str] = {}
        for year in years if terms else []:
            url = f"{API}/motionsquestionsanswersquestions?year={year}"
            got = read(url, question_kept, sig=f"search={','.join(terms)}")
            if got:
                questions += [{**q, "_year": year} for q in got[0]]
                question_urls[year], read_on[url] = url, got[1]

        self.end()
        return _datasets(tables, read_on, votes, vote_urls, motions_read, questions,
                         question_urls, self.report)

    def records(self, data: Dataset, limit: int | None = None) -> Iterator[Record]:
        part = data.meta["part"]
        yield from {"members": _members, "parties": _parties, "seats": _seats,
                    "votes": _votes, "motions": _motions,
                    "questions": _questions}[part](data, limit)

    def finish(self, store, schema, changeset_id: str) -> list[dict]:
        report, out = self.report, []
        for ref, n in sorted(report.get("divisions", {}).items()):
            out.append({"division": ref, "votes": n})
        if report.get("statements"):
            out.append({"questions and motions": report["statements"]})
        return out + self.unread_report()


IMPORTER = Holyrood()


# ------------------------------------------------------------ the datasets
#
# Each file read is one source, and its kept text is one line per row read, so
# every quote is a line of it and no line appears twice (D31c).


def _datasets(tables, read_on, votes, vote_urls, motions_read, questions, question_urls,
              report) -> list[Dataset]:
    members = {int(m["PersonID"]): m for m in tables["members"] if m.get("PersonID")}
    parties = {p["ID"]: p.get("ActualName") for p in tables["parties"]}
    const = {c["ID"]: c for c in tables["constituencies"]}
    regions = {r["ID"]: r for r in tables["regions"]}
    by_display = {}
    for pid, m in members.items():
        by_display.setdefault(display(m).casefold(), []).append(pid)

    # who is named: the MSPs sitting now, and anyone the rows read name
    wanted = {pid for pid, m in members.items() if m.get("IsCurrent")}
    wanted |= {int(v["PersonID"]) for v in votes if v.get("PersonID")}
    wanted |= {int(r["MSPID"]) for r in motions_read + questions if r.get("MSPID")}
    answerers: dict[str, int] = {}
    for q in questions:
        who = str(q.get("AnsweredByMSP") or "").strip()
        hits = by_display.get(who.casefold(), [])
        if who and len(hits) == 1:
            answerers[who] = hits[0]
            wanted.add(hits[0])
    wanted &= set(members)

    out: list[Dataset] = []

    def add(part: str, url: str, lines: list[str], rows: list, extra: dict | None = None):
        if not lines:
            return
        data = Dataset(text="\n".join(lines), url=url, source_type="official_record",
                       publisher=PUBLISHER, published_at=read_on.get(url))
        data.rows, data.meta = rows, {"part": part, **(extra or {})}
        out.append(data)

    # members
    rows = [members[p] for p in sorted(wanted)]
    add("members", f"{API}/members",
        [_member_line(m) for m in rows], rows)
    # parties
    rows = sorted((r for r in tables["memberparties"] if int(r["PersonID"]) in wanted),
                  key=lambda r: (r["PersonID"], r["ValidFromDate"] or ""))
    rows = [{**r, "Party": parties.get(r["PartyID"])} for r in rows if parties.get(r["PartyID"])]
    add("parties", f"{API}/memberparties", [_party_line(r, members) for r in rows], rows)
    # seats
    for name, places, key, kind in (
            ("MemberElectionConstituencyStatuses", const, "ConstituencyID", "constituency"),
            ("MemberElectionregionStatuses", regions, "RegionID", "region")):
        rows = []
        for r in tables[name]:
            place = places.get(r.get(key))
            # every row is a seat held: its status says only whether it is
            # held now (1, "Current") or ended (2, "Not Current")
            if int(r["PersonID"]) in wanted and place:
                rows.append({**r, "kind": kind, "Seat": place["Name"],
                             "Code": place.get("ConstituencyCode") or place.get("RegionCode")})
        rows.sort(key=lambda r: (r["PersonID"], r["ValidFromDate"] or ""))
        add("seats", f"{API}/{name}", [_seat_line(r, members) for r in rows], rows)
    # divisions, a year at a time
    divisions: dict[str, int] = {}
    for year, url in vote_urls.items():
        rows = [v for v in votes if v["_year"] == year]
        lines, seen = [], set()
        for v in sorted(rows, key=lambda v: (v["Reference"], v["Item"] or 0,
                                             v.get("ParliamentaryName") or "")):
            key = _division_key(v)
            if key not in seen:
                seen.add(key)
                lines.append(_division_line(v))
            if v.get("Vote") in VOTE:
                lines.append(_vote_line(v))
                divisions[v["Reference"]] = divisions.get(v["Reference"], 0) + 1
        add("votes", url, lines, rows)
    report["divisions"] = divisions
    # motions: each knows the divisions held on its words
    divided: dict[str, set[str]] = {}
    for v in votes:
        divided.setdefault(str(v["Reference"]), set()).add(_division_key(v))
    rows = sorted(motions_read, key=lambda r: str(r.get("EventID")))
    add("motions", f"{API}/motionsquestionsanswersmotions",
        [_motion_line(r, members) for r in rows], rows,
        {"divided": divided, "named": wanted})
    # questions and their answers
    for year, url in question_urls.items():
        rows = sorted((q for q in questions if q["_year"] == year),
                      key=lambda q: str(q.get("EventID")))
        lines = []
        for q in rows:
            lines.append(_question_line(q, members))
            if q.get("AnswerText"):
                lines.append(_answer_line(q))
        add("questions", url, lines, rows, {"answerers": answerers, "named": wanted})
    report["statements"] = len(motions_read) + len(questions)
    return out


def _member_line(m: dict) -> str:
    return (f"Person {m['PersonID']}: {m.get('ParliamentaryName')}; known as "
            f"{display(m)}; {'a current member' if m.get('IsCurrent') else 'a former member'}")


def _who(members: dict, pid: Any) -> str:
    m = members.get(int(pid)) if pid else None
    return f"{m.get('ParliamentaryName')} (person {pid})" if m else f"person {pid}"


def _party_line(r: dict, members: dict) -> str:
    return (f"{_who(members, r['PersonID'])}: {r['Party']}, from {day(r['ValidFromDate'])}"
            + (f" to {day(r['ValidUntilDate'])}" if r.get("ValidUntilDate") else ""))


def _seat_line(r: dict, members: dict) -> str:
    return (f"{_who(members, r['PersonID'])}: elected for the {r['kind']} {r['Seat']} "
            f"({r['Code']}), from {day(r['ValidFromDate'])}"
            + (f" to {day(r['ValidUntilDate'])}" if r.get("ValidUntilDate") else ""))


def _division_key(v: dict) -> str:
    return f"division {v['Reference']} {v.get('Item') or ''}".strip()


def _division_line(v: dict) -> str:
    return (f"{v['Reference']} | {v.get('Title')} | {v.get('Date')} | division "
            f"{v.get('Item')} | For {v.get('For')}, Against {v.get('Against')} | "
            f"{v.get('Result')}")


def _vote_line(v: dict) -> str:
    return (f"{v['Reference']} | {v.get('ParliamentaryName')} (person {v.get('PersonID')}), "
            f"{v.get('Party')}, {v.get('Seat')}: {v.get('Vote')}")


def _motion_line(r: dict, members: dict) -> str:
    return (f"{r.get('EventID')} | lodged {day(r.get('ApprovedDate'))} by "
            f"{_who(members, r.get('MSPID'))}, {r.get('Party')} | {r.get('Title')}: "
            f"{r.get('ItemText')}")


def _question_line(q: dict, members: dict) -> str:
    return (f"{q.get('EventID')} | asked {day(q.get('ApprovedDate'))} by "
            f"{_who(members, q.get('MSPID'))}, {q.get('Party')}: {q.get('ItemText')}")


def _answer_line(q: dict) -> str:
    return (f"{q.get('EventID')} | answered {day(q.get('AnswerDate'))} by "
            f"{q.get('AnsweredByMSP')}: {q.get('AnswerText')}")


# ------------------------------------------------------------ the records


def _msp(pid: Any) -> str:
    return f"msp {int(pid)}"


def _person_ref(pid: Any) -> dict:
    """An MSP the members file introduced earlier in this run."""
    return {"needs": _msp(pid), "uses": {"$person": _msp(pid)}}


def _members(data: Dataset, limit: int | None) -> Iterator[Record]:
    for n, (m, line) in enumerate(zip(data.rows, data.text.splitlines())):
        if limit and n >= limit:
            return
        surname, given = split_name(m.get("ParliamentaryName") or "")
        fields = {"name": display(m), "surname": surname,
                  "given_name": (m.get("PreferredName") or given).strip(),
                  "scottish_parliament_person_id": str(m["PersonID"]),
                  "house": "scottish_parliament"}
        ops: list[dict] = [{"op": "entity", "as": "$person", "type": "person",
                            "from": "$event", "fields": fields}]
        if m.get("ParliamentaryName") and m["ParliamentaryName"] != fields["name"]:
            ops.append({"op": "claim", "entity": "$person", "property": "aliases",
                        "value": m["ParliamentaryName"], "from": "$event"})
        yield Record(subject=fields["name"], locator=f"person {m['PersonID']}", quote=line,
                     ops=ops, provides=_msp(m["PersonID"]), subject_ref="$person")


def _parties(data: Dataset, limit: int | None) -> Iterator[Record]:
    for r, line in zip(data.rows, data.text.splitlines()):
        claim = {"op": "claim", "entity": "$person", "property": "party",
                 "value": r["Party"], "from": "$event",
                 "valid_from": day(r["ValidFromDate"])}
        if r.get("ValidUntilDate"):
            claim["valid_to"] = day(r["ValidUntilDate"])
        yield Record(subject=f"person {r['PersonID']}: {r['Party']}",
                     locator=f"person {r['PersonID']} party", quote=line, ops=[claim],
                     **_person_ref(r["PersonID"]))


def _seats(data: Dataset, limit: int | None) -> Iterator[Record]:
    rows = data.rows
    last = {}
    for r in rows:
        last[r["PersonID"]] = r                     # rows are sorted by person, then date
    for r, line in zip(rows, data.text.splitlines()):
        prop = "constituency" if r["kind"] == "constituency" else "electoral_region"
        span = {"valid_from": day(r["ValidFromDate"])}
        if r.get("ValidUntilDate"):
            span["valid_to"] = day(r["ValidUntilDate"])
        ops = [{"op": "claim", "entity": "$person", "property": prop, "value": r["Seat"],
                "from": "$event", **span},
               {"op": "claim", "entity": "$person", "property": "seat_code",
                "value": r["Code"], "from": "$event", **span}]
        if not r.get("ValidUntilDate"):
            ops.append({"op": "claim", "entity": "$person", "property": "status",
                        "value": "sitting", "from": "$event",
                        "valid_from": day(r["ValidFromDate"])})
        elif last.get(r["PersonID"]) is r:
            ops.append({"op": "claim", "entity": "$person", "property": "status",
                        "value": "former", "from": "$event",
                        "valid_from": day(r["ValidUntilDate"])})
        yield Record(subject=f"person {r['PersonID']}: {r['Seat']}",
                     locator=f"person {r['PersonID']} {r['kind']}", quote=line, ops=ops,
                     **_person_ref(r["PersonID"]))


def _votes(data: Dataset, limit: int | None) -> Iterator[Record]:
    lines = iter(data.text.splitlines())
    rows = data.rows
    seen: set[str] = set()
    count = 0
    for v in sorted(rows, key=lambda v: (v["Reference"], v["Item"] or 0,
                                         v.get("ParliamentaryName") or "")):
        key = _division_key(v)
        if key not in seen:
            seen.add(key)
            line = next(lines)
            fields = {"holyrood_motion_reference": v["Reference"],
                      # three divisions on one motion share its title: the
                      # reference says which each was
                      "title": f"{v.get('Title') or 'Division'} ({v['Reference']})",
                      "date": v["Date"],
                      "house": "scottish_parliament"}
            if v.get("Item"):
                # the agenda item: the order the divisions were taken in
                fields["item"] = str(v["Item"])
            ops: list[dict] = [
                {"op": "entity", "as": "$division", "type": "vote", "from": "$event",
                 "fields": fields},
                {"op": "entity", "as": "$parliament", "type": "organisation",
                 "from": "$event", "fields": {"name": PUBLISHER, "type": "public_body",
                                              "country": "GB"}},
                {"op": "relation", "subject": "$division", "edge": "held_by",
                 "object": "$parliament", "from": "$event"}]
            for prop, key_ in (("ayes", "For"), ("noes", "Against")):
                if v.get(key_) is not None:
                    ops.append({"op": "claim", "entity": "$division", "property": prop,
                                "value": str(v[key_]), "from": "$event"})
            # the Parliament states the result: it is quoted, not worked out
            if RESULT.get(v.get("Result")):
                ops.append({"op": "claim", "entity": "$division", "property": "result",
                            "value": RESULT[v["Result"]], "from": "$event"})
            yield Record(subject=f"{v['Reference']}: {fields['title'][:50]}",
                         locator=f"division {v['Reference']}", quote=line, ops=ops,
                         provides=key, subject_ref="$division")
        if v.get("Vote") not in VOTE:
            continue
        line = next(lines)
        count += 1
        if limit and count > limit:
            return
        yield Record(
            subject=f"{v.get('DisplayName') or v['PersonID']}: {v['Vote']} on {v['Reference']}",
            locator=f"{v['Reference']} person {v['PersonID']}", quote=line,
            ops=[{"op": "relation", "subject": "$person", "edge": "cast",
                  "object": "$division", "from": "$event", "on": v["Date"],
                  "attributes": {"decision": VOTE[v["Vote"]]}}],
            needs=key, uses={"$division": key, "$person": _msp(v["PersonID"])})


def _motions(data: Dataset, limit: int | None) -> Iterator[Record]:
    divided, named = data.meta["divided"], data.meta["named"]
    for n, (r, line) in enumerate(zip(data.rows, data.text.splitlines())):
        if limit and n >= limit:
            return
        ref, when = str(r["EventID"]), day(r.get("ApprovedDate"))
        ops: list[dict] = [
            {"op": "entity", "as": "$motion", "type": "statement", "from": "$event",
             "fields": {"holyrood_reference": ref, "date": when, "venue": "holyrood_motion",
                        "quote": r["ItemText"]}}]
        uses = {}
        if r.get("MSPID") and int(r["MSPID"]) in named:
            ops.append({"op": "relation", "subject": "$motion", "edge": "made_by",
                        "object": "$person", "from": "$event", "on": when})
            uses["$person"] = _msp(r["MSPID"])
        yield Record(subject=f"{ref}: {r.get('Title')}", locator=ref, quote=line, ops=ops,
                     uses=uses, subject_ref="$motion")
        # what a division was on: the motion's or the amendment's own words
        for key in sorted(divided.get(ref, ())):
            yield Record(subject=f"{ref}: what was voted on", locator=ref, quote=line,
                         ops=[{"op": "claim", "entity": "$division", "property": "motion",
                               "value": r["ItemText"], "from": "$event"}],
                         needs=key, uses={"$division": key})


def _questions(data: Dataset, limit: int | None) -> Iterator[Record]:
    answerers = data.meta["answerers"]
    named = data.meta["named"]
    lines = iter(data.text.splitlines())
    for n, q in enumerate(data.rows):
        if limit and n >= limit:
            return
        ref, asked = str(q["EventID"]), day(q.get("ApprovedDate"))
        line = next(lines)
        ops: list[dict] = [
            {"op": "entity", "as": "$question", "type": "statement", "from": "$event",
             "fields": {"holyrood_reference": ref, "date": asked,
                        "venue": "holyrood_question", "quote": q["ItemText"]}}]
        uses = {}
        if q.get("MSPID") and int(q["MSPID"]) in named:
            ops.append({"op": "relation", "subject": "$question", "edge": "made_by",
                        "object": "$person", "from": "$event", "on": asked})
            uses["$person"] = _msp(q["MSPID"])
        yield Record(subject=f"{ref}: question", locator=ref, quote=line, ops=ops,
                     uses=uses, provides=f"question {ref}", subject_ref="$question")
        if not q.get("AnswerText"):
            continue
        line = next(lines)
        answered = day(q.get("AnswerDate")) or asked
        answer_ops: list[dict] = [
            {"op": "entity", "as": "$answer", "type": "statement", "from": "$event",
             "fields": {"date": answered, "venue": "holyrood_answer",
                        "in_answer_to": ref, "quote": q["AnswerText"]},
             "edges": {"answers": "$question"}}]
        answer_uses = {"$question": f"question {ref}"}
        who = str(q.get("AnsweredByMSP") or "").strip()
        if who in answerers:
            answer_ops.append({"op": "relation", "subject": "$answer", "edge": "made_by",
                               "object": "$person", "from": "$event", "on": answered})
            answer_uses["$person"] = _msp(answerers[who])
        yield Record(subject=f"{ref}: answer", locator=f"{ref} answer", quote=line,
                     ops=answer_ops, needs=f"question {ref}", uses=answer_uses,
                     subject_ref="$answer")
