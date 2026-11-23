"""Hansard: what was said in Parliament, and by whom.

    https://hansard-api.parliament.uk/search/contributions/Spoken.json
        ?queryParameters.searchTerm="data centres"
        &queryParameters.house=Commons
        &queryParameters.memberId=4030

Free, keyless, and searchable two ways — by topic and by member — which is why
this importer takes whichever response you captured. A topic search is the one
that crosses packs: "which members have spoken about data centres" returns
people, and those people already have votes, seats and declared interests in the
graph from the Parliament importers.

**A contribution is not always a view.** Hansard attributes every utterance to a
member, including the ones they make while chairing. The record says so itself:
a substantive speaker is `"Chris Hinchliff (North East Hertfordshire) (Lab)"`,
and a member keeping order is `"Karl Turner (in the Chair)"`. Storing the second
kind as a `statement` would have an MP on record as having spoken about farming
when what they said was "Order." — so those are skipped, with the count reported
(D38). It is the source's own attribution doing the work, not a guess of ours.

**The debate is the topic.** `DebateSection` is Hansard's title for the debate a
contribution belongs to. The search term is ours and is never stored: a
contribution that matched "data centres" is not thereby *about* data centres,
and the graph should say what the record says.

**The same contribution comes back twice.** The API repeats a result across
pages, so records are keyed by `ContributionExtId` and a repeat is dropped
rather than filed again.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

from . import Dataset, ImportFailed, Record

API = "https://hansard-api.parliament.uk/search/contributions/Spoken.json"
PUBLISHER = "UK Parliament"

#: How Hansard's own words become the pack's `venue`. Westminster Hall is a
#: Commons sitting, not a committee, so only a section that says "Committee"
#: becomes one.
HOUSE = {"commons": "commons", "lords": "lords"}

#: The marker Hansard puts on an utterance made from the Chair.
IN_THE_CHAIR = "(in the chair)"


def _text(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)


def _clean(value: Any) -> str:
    return str(value).strip() if value not in (None, "") else ""


def _venue(row: dict) -> str | None:
    if "committee" in _clean(row.get("Section")).casefold():
        return "committee"
    return HOUSE.get(_clean(row.get("House")).casefold())


class Hansard:
    name = "hansard"
    description = ("What was said in Parliament: Hansard contributions by topic "
                   "or by member, each attributed to the member who said it")

    def load(self, path: str | None) -> Dataset:
        if path is None:
            raise ImportFailed(
                f"say which contributions: pass a captured response from {API} "
                f"— by topic (queryParameters.searchTerm) or by member "
                f"(queryParameters.memberId)")
        file = Path(path)
        if not file.exists():
            raise ImportFailed(f"{path} does not exist")
        body = json.loads(file.read_text(encoding="utf-8"))
        if not isinstance(body, dict) or "Results" not in body:
            raise ImportFailed(f"{file.name} is not a Hansard contributions "
                               f"response (no 'Results'): pass the JSON from {API}")
        terms = [t for t in (body.get("SearchTerms") or []) if _clean(t)]
        url = API
        if terms:
            # The response states the query it answered; a member search does not,
            # and then the endpoint itself is the most the document supports.
            url = f"{API}?queryParameters.searchTerm={terms[0]}"
        return Dataset(text=_text(body), url=url, source_type="official_record",
                       publisher=PUBLISHER)

    def records(self, data: Dataset, limit: int | None = None) -> Iterator[Record]:
        body = json.loads(data.text)
        seen: set[str] = set()
        count = 0
        for row in body.get("Results") or []:
            ext_id = _clean(row.get("ContributionExtId"))
            if not ext_id or ext_id in seen:
                continue
            seen.add(ext_id)
            record = _statement_record(row, ext_id)
            if record is None:
                continue
            count += 1
            if limit and count > limit:
                return
            yield record


IMPORTER = Hansard()


def _statement_record(row: dict, ext_id: str) -> Record | None:
    member = _clean(row.get("MemberName"))
    debate = _clean(row.get("DebateSection"))
    if from_the_chair(row):
        return Record(subject=f"{member} in the Chair, {debate[:40]}",
                      locator=f"contribution {ext_id}", quote="",
                      skip="Hansard attributes this to the member in the Chair: "
                           "keeping order is not a statement of view")
    member_id = _clean(row.get("MemberId"))
    quote = _clean(row.get("ContributionTextFull")) or _clean(row.get("ContributionText"))
    date = _clean(row.get("SittingDate"))[:10]
    venue = _venue(row)
    if not (member_id and member and quote and date and venue):
        return None

    ops: list[dict[str, Any]] = [
        {"op": "entity", "as": "$person", "type": "person", "from": "$event",
         "fields": {"name": member, "parliament_member_id": member_id,
                    "house": venue if venue in ("commons", "lords") else "commons"}},
        {"op": "entity", "as": "$statement", "type": "statement", "from": "$event",
         "fields": {"hansard_id": ext_id, "date": date, "venue": venue,
                    "quote": quote}},
        {"op": "relation", "subject": "$statement", "edge": "made_by",
         "object": "$person", "from": "$event", "on": date},
    ]
    if debate:
        ops.append({"op": "claim", "entity": "$statement", "property": "topic",
                    "value": debate, "from": "$event"})

    return Record(subject=f"{member} on {debate[:40] or date}",
                  locator=f"contribution {ext_id}", quote=_text(row), ops=ops,
                  subject_ref="$statement")


def from_the_chair(row: dict) -> bool:
    """Hansard's own marker that a member was keeping order, not speaking."""
    return IN_THE_CHAIR in _clean(row.get("AttributedTo")).casefold()
