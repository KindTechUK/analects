"""Commons divisions, from the Commons Votes API — per person, or per division.

    per person:   /data/divisions.json/membervoting?queryParameters.memberId={id}
    per division: /data/division/{divisionId}.json

Both shapes go through this one importer because they carry the same facts from
opposite ends, and the file itself says which it is: the member-voting endpoint
returns a JSON array of one member's votes, the division endpoint a single
object with the full lists. D25 says divisions are imported per person or per
topic and never wholesale, which is exactly these two.

**What a record is here.** D25a settled that a bulk import gets one event per
record rather than one per value, and D31c settled that a record is one row of
truth — a CSV row, an API object. A member's entry in a division list *is* an
API object, and it is the thing that says how that member voted, so it is a
record and it carries its own event. The division's own facts (its title, its
date, its counts) are a separate record, quoting the header of the same
document. Eighty votes therefore make eighty-one events, not one and not four
hundred: one per row of truth, which is what D25a asked for.

**Who voted.** The per-division file names every member — id, name, party, seat
— so it may create them. The per-member file names nobody: it has a `MemberId`
and nothing else. We can recognise a member we already hold by that id, but we
cannot honestly invent a person from a record that never says who they are, so
those records wait for `analects import parliament-member` instead (D35b).

**The result.** The API gives the counts and not the outcome. A division is
decided by its counts, so `result` is stored as a `derived` claim naming the
two count claims it was computed from — and only where the counts decide it. A
double-majority division (EVEL) is carried by two counts at once, and where the
API fills those in, this importer does not guess.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

from . import Dataset, ImportFailed, Record
from .parliament import _split_name

MEMBER_VOTING = ("https://commonsvotes-api.parliament.uk/data/divisions.json/"
                 "membervoting?queryParameters.memberId=")
DIVISION = "https://commonsvotes-api.parliament.uk/data/division/"
PUBLISHER = "UK Parliament"

def _text(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)


def _header(text: str) -> str:
    """The header lines, sliced out of the document itself.

    Composing the same fields into a fresh JSON object does not work, and
    should not: it produces a closing brace the document never had, and the
    quote check refuses it. Quoting is cutting, not rebuilding — so this takes
    the span of the real text from the first header field to the member lists
    that follow it.
    """
    start = text.find('"DivisionId"')
    ends = [text.find(f'"{key}"') for key in ("AyeTellers", "Ayes", "Noes")]
    end = min([e for e in ends if e > start], default=-1)
    if start < 0 or end < 0:
        raise ImportFailed("this division is not shaped like a Commons division: "
                           "no DivisionId followed by the vote lists")
    return text[start:end].rstrip()


class CommonsVotes:
    name = "parliament-votes"
    description = ("Commons divisions: one member's voting record, or one "
                   "division and everyone who voted in it")

    def load(self, path: str | None) -> Dataset:
        if path is None:
            raise ImportFailed(
                "say which votes: pass a captured response from either "
                f"{MEMBER_VOTING}{{id}} or {DIVISION}{{divisionId}}.json")
        file = Path(path)
        if not file.exists():
            raise ImportFailed(f"{path} does not exist")
        body = json.loads(file.read_text(encoding="utf-8"))

        if isinstance(body, list):
            if not body:
                raise ImportFailed(f"{file.name} is an empty voting record")
            member_id = body[0].get("MemberId")
            if member_id is None:
                raise ImportFailed(f"{file.name} is a list, but not of votes "
                                   f"(no MemberId in the first entry)")
            url = f"{MEMBER_VOTING}{member_id}"
        elif isinstance(body, dict) and "DivisionId" in body:
            url = f"{DIVISION}{body['DivisionId']}.json"
        else:
            raise ImportFailed(
                f"{file.name} is neither a member's voting record (a JSON array) "
                f"nor a division (an object with DivisionId)")
        return Dataset(text=_text(body), url=url, source_type="official_record",
                       publisher=PUBLISHER)

    def records(self, data: Dataset, limit: int | None = None) -> Iterator[Record]:
        body = json.loads(data.text)
        if isinstance(body, list):
            yield from _member_voting(body, limit)
        else:
            yield from _division(body, limit, data.text)


IMPORTER = CommonsVotes()


# -------------------------------------------------------------- the division


def _date(value: str | None) -> str | None:
    return value[:10] if value else None


def _division_ops(division: dict, ref: str) -> list[dict[str, Any]]:
    """The division itself: what it was, when, and how the House split."""
    division_id = str(division["DivisionId"])
    fields = {"division_id": division_id, "title": division.get("Title", "").strip(),
              "date": _date(division.get("Date")), "house": "commons"}
    ops: list[dict[str, Any]] = [
        {"op": "entity", "as": ref, "type": "vote", "from": "$event",
         "fields": fields}]

    ayes, noes = division.get("AyeCount"), division.get("NoCount")
    if ayes is None or noes is None:
        return ops
    ops.append({"op": "claim", "as": "$ayes", "entity": ref, "property": "ayes",
                "value": str(ayes), "from": "$event"})
    ops.append({"op": "claim", "as": "$noes", "entity": ref, "property": "noes",
                "value": str(noes), "from": "$event"})
    if division.get("DoubleMajorityAyeCount") is None and \
            division.get("DoubleMajorityNoCount") is None and ayes != noes:
        ops.append({"op": "claim", "entity": ref, "property": "result",
                    "value": "passed" if ayes > noes else "rejected",
                    "kind": "derived", "method": "division_result_from_counts",
                    "inputs": ["$ayes", "$noes"], "from": "$event"})
    return ops


def _division_record(division: dict, text: str) -> Record:
    return Record(subject=f"Division {division['DivisionId']}: "
                          f"{division.get('Title', '')[:60]}",
                  locator=f"division {division['DivisionId']}",
                  quote=_header(text), ops=_division_ops(division, "$division"),
                  provides=_key(division), subject_ref="$division")


def _key(division: dict) -> str:
    return f"division {division['DivisionId']}"


# ------------------------------------------------- one division, everyone in it


def _division(body: dict, limit: int | None, text: str) -> Iterator[Record]:
    if "DivisionId" not in body:
        raise ImportFailed("this division has no DivisionId")
    yield _division_record(body, text)

    title = body.get("Title", "").strip()
    count = 0
    # `NoVoteRecorded` is deliberately left out. The House recording no vote for
    # a member is the absence of a record, not a decision they made: they may
    # have been paired, or abroad on select-committee business, or ill. Writing
    # five hundred `absent` claims a division would bury the votes that were
    # actually cast under an inference the source never made.
    for group, decision in (("Ayes", "aye"), ("Noes", "no"),
                            ("AyeTellers", "teller"), ("NoTellers", "teller")):
        for index, member in enumerate(body.get(group) or []):
            if member.get("MemberId") is None:
                continue
            count += 1
            if limit and count > limit:
                return
            yield _cast_record(member, group, index, decision, title,
                               _date(body.get("Date")), _key(body))


def _cast_record(member: dict, group: str, index: int, decision: str, title: str,
                 on: str | None, division_key: str) -> Record:
    """One member's line in a division list: who they are, and how they voted."""
    member_id = str(member["MemberId"])
    fields = {"name": (member.get("Name") or "").strip(),
              "parliament_member_id": member_id, "house": "commons"}
    # `ListAs` is the Commons "surname, forename" convention, the one form D31i
    # found we are entitled to split. A division list is always the Commons.
    fields.update(_split_name((member.get("ListAs") or "").strip(), "commons"))
    ops: list[dict[str, Any]] = [
        {"op": "entity", "as": "$person", "type": "person", "from": "$event",
         "fields": fields}]
    # Party and seat are what they were on the day of the division, which is
    # what a division list is a record of — so they are dated, not current.
    for prop, key in (("party", "Party"), ("constituency", "MemberFrom")):
        if member.get(key):
            ops.append({"op": "claim", "entity": "$person", "property": prop,
                        "value": member[key], "from": "$event", "valid_from": on})
    if member.get("ListAs") and member["ListAs"] != fields["name"]:
        ops.append({"op": "claim", "entity": "$person", "property": "aliases",
                    "value": member["ListAs"], "from": "$event"})
    ops.append({"op": "relation", "subject": "$person", "edge": "cast",
                "object": "$division", "from": "$event", "on": on,
                "attributes": {"decision": decision}})
    return Record(subject=f"{fields['name'] or member_id}: {decision} on {title[:40]}",
                  locator=f"{group}[{index}]", quote=_text(member), ops=ops,
                  needs=division_key, subject_ref="$person",
                  uses={"$division": division_key})


# ------------------------------------------------- one member, their divisions


def _member_voting(body: list[dict], limit: int | None) -> Iterator[Record]:
    member_id = str(body[0]["MemberId"])
    waiting = {"$person": f"member {member_id} is not in the graph — "
                          f"import them first with `analects import parliament-member`, "
                          f"then run this again"}
    for count, item in enumerate(body):
        if limit and count >= limit:
            return
        division = item.get("PublishedDivision") or {}
        if "DivisionId" not in division:
            continue
        decision = ("teller" if item.get("MemberWasTeller") else
                    "aye" if item.get("MemberVotedAye") else
                    "no" if item.get("MemberVotedNo") else None)
        if decision is None:
            continue
        on = _date(division.get("Date"))
        ops: list[dict[str, Any]] = [
            {"op": "entity", "as": "$person", "type": "person", "from": "$event",
             "fields": {"parliament_member_id": member_id}}]
        ops.extend(_division_ops(division, "$division"))
        ops.append({"op": "relation", "subject": "$person", "edge": "cast",
                    "object": "$division", "from": "$event", "on": on,
                    "attributes": {"decision": decision}})
        # The whole item is the record: it is the row that says both what the
        # division was and how this member voted in it.
        yield Record(subject=f"member {member_id}: {decision} on "
                             f"{division.get('Title', '')[:50]}",
                     locator=f"division {division['DivisionId']}",
                     quote=_text(item), ops=ops, subject_ref="$division",
                     requires_existing=waiting)
