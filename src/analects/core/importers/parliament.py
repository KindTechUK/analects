"""UK Parliament Members API: one member, imported per person (D25a).

    https://members-api.parliament.uk/api/Members/{id}
    https://members-api.parliament.uk/api/Members/{id}/Biography

The overview gives the person; the biography gives the history — every party
affiliation, every seat, every spell in a House, each with its own start and end
date. Those dates are the point of importing it: a party change arrives as two
party claims with adjoining ranges rather than as an edit, so "which party was
she in on this date" has an answer and the defection is visible in the timeline.

Each dated sub-record is its own record, so each cites its own event quoting
exactly the object it came from. A JSON source is snapshotted pretty-printed and
a record quotes itself the same way (D31c); the quote check folds the
indentation, so a nested object still matches the file it came from.

Real people are only ever written from captured real sources like these, never
from invented facts (D29). This importer never composes a sentence about anyone:
every value is a field, and the quote is the record it came from.

Votes are in `votes.py` and the register of interests in `interests.py`; this
one covers the person, their seats, their offices and their committees.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

from . import Dataset, ImportFailed, Record

API = "https://members-api.parliament.uk/api/Members"
PUBLISHER = "UK Parliament"
HOUSE = {1: "commons", 2: "lords"}
#: Titles the pack already treats as filler; dropped when splitting a name.
TITLES = {"mr", "mrs", "ms", "miss", "dr", "sir", "dame", "lord", "lady",
          "baroness", "rt", "hon", "the", "prof", "professor"}


def _text(obj: Any) -> str:
    """The canonical text form of a JSON record: pretty-printed (D31c)."""
    return json.dumps(obj, indent=2, ensure_ascii=False)


def _date(value: str | None) -> str | None:
    return value[:10] if value else None


class ParliamentMember:
    name = "parliament-member"
    description = ("One UK MP or peer from the Members API: name, party, seat, "
                   "House, offices and committees, each with the dates the API "
                   "gives")

    def load(self, path: str | None) -> Dataset:
        if path is None:
            raise ImportFailed(
                f"say which member: pass the captured overview JSON (e.g. 4795.json, "
                f"with 4795-biography.json beside it) from {API}/{{id}}")
        overview_path = Path(path)
        if not overview_path.exists():
            raise ImportFailed(f"{path} does not exist")
        member_id = overview_path.stem
        if not member_id.isdigit():
            raise ImportFailed(f"{overview_path.name} is not named after a member id "
                               f"(expected something like 4795.json)")
        biography_path = overview_path.with_name(f"{member_id}-biography.json")
        if not biography_path.exists():
            raise ImportFailed(f"the biography is missing: expected "
                               f"{biography_path.name} beside {overview_path.name}")

        overview = json.loads(overview_path.read_text(encoding="utf-8"))
        biography = json.loads(biography_path.read_text(encoding="utf-8"))
        bundle = {"member": overview.get("value", {}),
                  "biography": biography.get("value", {})}
        return Dataset(text=_text(bundle), url=f"{API}/{member_id}",
                       source_type="official_record", publisher=PUBLISHER,
                       published_at=_retrieved(overview_path))

    def records(self, data: Dataset, limit: int | None = None) -> Iterator[Record]:
        bundle = json.loads(data.text)
        member, biography = bundle["member"], bundle["biography"]
        member_id = str(member.get("id", ""))
        if not member_id:
            raise ImportFailed("the overview has no member id")

        yield _person_record(member, member_id)

        person = member.get("nameDisplayAs", "").strip()
        sections = (
            ("partyAffiliations", "party", lambda e: e.get("name")),
            ("representations", "constituency", lambda e: e.get("name")),
            ("houseMemberships", "house", lambda e: HOUSE.get(e.get("house"))),
        )
        count = 0
        for key, prop, value_of in sections:
            for index, entry in enumerate(biography.get(key) or []):
                value = value_of(entry)
                if not value:
                    continue
                count += 1
                if limit and count > limit:
                    return
                yield _spell_record(person, key, index, entry, prop, value)

        # The offices. A post is an entity of its own — two MPs hold the same
        # shadow portfolio in succession, and the pack has a `position` type
        # precisely so that is one node with two dated relations, not two
        # strings. A committee is an organisation, because the same node is
        # what a data-center pack would call a body.
        for key in ("governmentPosts", "oppositionPosts", "otherPosts"):
            for index, entry in enumerate(biography.get(key) or []):
                if not entry.get("name"):
                    continue
                count += 1
                if limit and count > limit:
                    return
                yield _post_record(person, key, index, entry)
        for index, entry in enumerate(biography.get("committeeMemberships") or []):
            if not entry.get("name"):
                continue
            count += 1
            if limit and count > limit:
                return
            yield _committee_record(person, index, entry)


IMPORTER = ParliamentMember()


def _retrieved(path: Path) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).date().isoformat()


def _split_name(list_as: str, house: str | None) -> dict[str, str]:
    """`"Elphicke, Mrs Natalie"` -> surname Elphicke, given name Natalie.

    Only for the Commons, and only from `nameListAs`, which there means
    "surname, forename". In the Lords it means something else entirely —
    `"Cameron of Chipping Norton, L."` is a title and an initial, and reading it
    the same way yields the surname "Cameron of Chipping Norton" and the given
    name "L.", both wrong. A peer's surname is not in this record, so it is left
    for a source that has it: the pack warns, which is the honest outcome (D31i).
    """
    if house != "commons":
        return {}
    surname, sep, rest = list_as.partition(",")
    if not sep or not surname.strip():
        return {}
    out = {"surname": surname.strip()}
    given = [w for w in rest.split()
             if w.strip(".").lower() not in TITLES and len(w.strip(".")) > 1]
    if given:
        out["given_name"] = given[0]
    return out


def _person_record(member: dict, member_id: str) -> Record:
    display = member.get("nameDisplayAs", "").strip()
    list_as = member.get("nameListAs", "").strip()
    seat = member.get("latestHouseMembership") or {}
    house = HOUSE.get(seat.get("house"))

    fields = {"name": display, "parliament_member_id": member_id}
    fields.update(_split_name(list_as, house))
    if house:
        fields["house"] = house

    ops: list[dict] = [{"op": "entity", "as": "$person", "type": "person",
                        "from": "$event", "fields": fields}]
    if list_as and list_as != display:
        ops.append({"op": "claim", "entity": "$person", "property": "aliases",
                    "value": list_as, "from": "$event"})
    return Record(subject=display or member_id, locator=f"member {member_id}",
                  quote=_text(member), ops=ops, provides=display,
                  subject_ref="$person")


def _spell_record(person: str, key: str, index: int, entry: dict, prop: str,
                  value: str) -> Record:
    start, end = _date(entry.get("startDate")), _date(entry.get("endDate"))
    ops = [{"op": "claim", "entity": person, "property": prop, "value": value,
            "from": "$event", "valid_from": start, "valid_to": end}]
    if prop == "house":
        # the record says when the seat began and why it ended; both are status
        ops.append({"op": "claim", "entity": person, "property": "status",
                    "value": "sitting", "from": "$event",
                    "valid_from": start, "valid_to": end})
        if end:
            ops.append({"op": "claim", "entity": person, "property": "status",
                        "value": "former", "from": "$event", "valid_from": end})
    return Record(subject=f"{person}: {prop} {value} from {start or '?'}",
                  locator=f"biography.{key}[{index}]", quote=_text(entry), ops=ops,
                  needs=person)


def _rank(key: str, title: str) -> str | None:
    """The rank, where the API's own sections and wording settle it.

    Anything else is left unset. "Minister of State (Home Office)" and
    "Solicitor General" are both government posts, and deciding which rank each
    one is would be our classification rather than the record's — the lesson of
    D31i, applied to offices instead of names.
    """
    if "Whip" in title:
        return "whip"
    if key == "oppositionPosts" and title.startswith("Shadow"):
        return "shadow"
    return None


def _post_record(person: str, key: str, index: int, entry: dict) -> Record:
    """One spell in one office: the office, and the dates this person held it."""
    title = entry["name"].strip()
    body = (entry.get("additionalInfo") or "").strip()
    start, end = _date(entry.get("startDate")), _date(entry.get("endDate"))
    fields = {"title": title}
    if entry.get("id") is not None:
        # The API numbers its own posts, which is the only thing that reliably
        # separates two offices in one department (D38c).
        fields["parliament_post_id"] = str(entry["id"])
    if body:
        fields["body"] = body
    rank = _rank(key, title)
    if rank:
        fields["rank"] = rank
    ref = f"$post_{key}_{index}"
    ops = [{"op": "entity", "as": ref, "type": "position", "from": "$event",
            "fields": fields},
           {"op": "relation", "subject": person, "edge": "holds", "object": ref,
            "from": "$event", "valid_from": start, "valid_to": end}]
    return Record(subject=f"{person}: {title} from {start or '?'}",
                  locator=f"biography.{key}[{index}]", quote=_text(entry), ops=ops,
                  needs=person)


def _committee_record(person: str, index: int, entry: dict) -> Record:
    """A committee is an organisation; sitting on it is `member_of`, dated."""
    name = entry["name"].strip()
    start, end = _date(entry.get("startDate")), _date(entry.get("endDate"))
    ref = f"$committee_{index}"
    fields = {"name": name, "type": "committee"}
    if entry.get("id") is not None:
        # Committees are named alike — Home Affairs against Scottish Affairs —
        # and the API numbers them, so it says which is which (D38c).
        fields["parliament_committee_id"] = str(entry["id"])
    ops = [{"op": "entity", "as": ref, "type": "organisation", "from": "$event",
            "fields": fields},
           {"op": "relation", "subject": person, "edge": "member_of", "object": ref,
            "from": "$event", "valid_from": start, "valid_to": end}]
    return Record(subject=f"{person}: {name} from {start or '?'}",
                  locator=f"biography.committeeMemberships[{index}]",
                  quote=_text(entry), ops=ops, needs=person)
