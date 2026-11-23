"""The Register of Members' Financial Interests, from the Interests API.

    https://interests-api.parliament.uk/api/v1/Interests?MemberId={id}

One register entry is one record. The register is already structured the way
the graph wants it — every entry has its own id, its category, the date it was
registered, and a list of named fields — so nothing here is parsed out of prose.
The entry's `id` is its `register_entry_id`, which means re-importing the same
member updates the entries we hold instead of filing them again.

Three things this importer is careful about.

**A donor is only an organisation when the register says so.** `DonorStatus`
tells us whether the money came from a company, a trade union, a trust or a
person. For an organisation we create one and resolve it — with its Companies
House number when the register gives one, so the donor behind two different
spellings is one node. For a person we store `donor_name` as text and stop: the
pack's resolution notes say not to make entities for individual donors, and a
donor's name in a register is not enough to tell one Neil Hudgell from another.

**A payer is not a donor.** An employment entry names who paid for the work.
That is a different relationship from a donation, and conflating them would make
"who funds this MP" answer with their employer.

**A child entry keeps its parent.** A £1,500 payment registered under a
`Guest Panellist` employment carries no payer of its own — the payer is on the
parent entry. The register links them with `parentInterestId`, so we store that
link as `part_of` rather than copying the parent's fields down into the child,
where they would look like facts the child's own record supports.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

from . import Dataset, ImportFailed, Record

API = "https://interests-api.parliament.uk/api/v1/Interests"
PUBLISHER = "UK Parliament"

#: The register's category numbers, as the categories endpoint lists them.
#: `1.1` and `1.2` are sub-categories of employment and land in the same place.
CATEGORY = {"1": "employment", "2": "donation", "3": "gift", "4": "overseas_visit",
            "5": "gift", "6": "land_property", "7": "shareholding",
            "8": "miscellaneous", "9": "family_employed", "10": "family_lobbying"}

#: `DonorStatus` values that name an organisation rather than a person. A status
#: not listed here — "Individual", or one the register adds later — leaves the
#: donor as text, which is the safe direction: an unresolved name loses a link,
#: an invented organisation puts words in somebody's mouth.
DONOR_ORG_TYPE = {"company": "company", "limited liability partnership": "company",
                  "trade union": "nonprofit", "trust": "nonprofit",
                  "unincorporated association": "nonprofit",
                  "friendly society": "nonprofit", "registered party": "political_party",
                  "building society": "company", "other": "other"}


def _text(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)


def _fields(item: dict) -> dict[str, Any]:
    return {f["name"]: f["value"] for f in item.get("fields") or []}


def _currency(item: dict) -> str:
    for field in item.get("fields") or []:
        if field["name"] == "Value":
            return ((field.get("typeInfo") or {}).get("currencyCode") or "GBP")
    return "GBP"


class ParliamentInterests:
    name = "parliament-interests"
    description = ("One member's entries in the Register of Members' Financial "
                   "Interests, with company donors resolved by Companies House id")

    def load(self, path: str | None) -> Dataset:
        if path is None:
            raise ImportFailed(
                f"say whose register: pass a captured response from "
                f"{API}?MemberId={{id}}")
        file = Path(path)
        if not file.exists():
            raise ImportFailed(f"{path} does not exist")
        body = json.loads(file.read_text(encoding="utf-8"))
        if "items" not in body:
            raise ImportFailed(f"{file.name} is not an Interests response "
                               f"(no 'items'): pass the JSON from {API}")
        url = next((link["href"] for link in body.get("links") or []
                    if link.get("rel") == "self"), API)
        return Dataset(text=_text(body), url=url, source_type="official_record",
                       publisher=PUBLISHER)

    def records(self, data: Dataset, limit: int | None = None) -> Iterator[Record]:
        body = json.loads(data.text)
        items = body.get("items") or []
        if not items:
            return

        member = items[0].get("member") or {}
        person = (member.get("nameDisplayAs") or "").strip()
        if not person or not member.get("id"):
            raise ImportFailed("the first entry does not say whose register this is")
        yield _person_record(member, person, data.published_at)

        # Parents before children, so a payment can point at the employment it
        # was paid for. Within each group the register's own order is kept.
        summaries = {item["id"]: (item.get("summary") or "").strip() for item in items}
        ordered = sorted(enumerate(items), key=lambda p: p[1].get("parentInterestId")
                         is not None)
        for count, (index, item) in enumerate(ordered):
            if limit and count >= limit:
                return
            yield _interest_record(person, index, item, summaries)


IMPORTER = ParliamentInterests()


def _person_record(member: dict, person: str, published_at: str | None) -> Record:
    """Whose register this is. The register names them, so it may create them.

    Party, seat and House are dated to the day this copy of the register was
    published, and are left out entirely when we do not know that day. They are
    `valid_range` properties: the block says what was true when the page was
    served, and storing that undated would make a claim with no beginning that
    no later defection could ever supersede. The identity — the name and the
    member id — is not dated, because it is not that kind of fact.
    """
    fields = {"name": person, "parliament_member_id": str(member["id"])}
    ops: list[dict] = [{"op": "entity", "as": "$person", "type": "person",
                        "from": "$event", "fields": fields}]
    if published_at:
        for prop, key in (("house", "house"), ("constituency", "memberFrom"),
                          ("party", "party")):
            if member.get(key):
                value = member[key]
                ops.append({"op": "claim", "entity": "$person", "property": prop,
                            "value": value.casefold() if prop == "house" else value,
                            "from": "$event", "valid_from": published_at})
    if member.get("nameListAs") and member["nameListAs"] != person:
        ops.append({"op": "claim", "entity": "$person", "property": "aliases",
                    "value": member["nameListAs"], "from": "$event"})
    return Record(subject=person, locator="items[0].member", quote=_text(member),
                  ops=ops, provides=person, subject_ref="$person")


def _interest_record(person: str, index: int, item: dict,
                     summaries: dict[int, str]) -> Record:
    entry_id = str(item["id"])
    values = _fields(item)
    number = (item.get("category") or {}).get("number", "")
    category = CATEGORY.get(number) or CATEGORY.get(number.split(".")[0])
    if not category:
        raise ImportFailed(f"entry {entry_id}: unknown register category {number!r}")

    fields: dict[str, Any] = {
        "register_entry_id": entry_id,
        "summary": (item.get("summary") or "").strip(),
        "category": category,
        "registered_at": item.get("registrationDate"),
    }
    if values.get("Value") is not None:
        fields["value"] = f"{_currency(item)} {values['Value']}"
    for prop, key in (("received_at", "ReceivedDate"), ("arose_at", "AroseOn"),
                      ("ended_at", "EndDate")):
        if values.get(key):
            fields[prop] = str(values[key])[:10]
    if not fields.get("arose_at") and values.get("StartDate"):
        fields["arose_at"] = str(values["StartDate"])[:10]
    if values.get("DonorName"):
        fields["donor_name"] = values["DonorName"]
    if values.get("PayerName"):
        fields["payer_name"] = values["PayerName"]

    ops: list[dict[str, Any]] = [
        {"op": "entity", "as": "$interest", "type": "interest", "from": "$event",
         "fields": fields},
        {"op": "relation", "subject": "$interest", "edge": "declared_by",
         "object": person, "from": "$event", "on": item.get("registrationDate")},
    ]

    donor = _donor_op(values)
    if donor:
        ops.append(donor)
        ops.append({"op": "relation", "subject": "$interest", "edge": "donor",
                    "object": "$donor", "from": "$event"})

    parent = item.get("parentInterestId")
    if parent and summaries.get(parent):
        # Only when the parent is in this same response. A link to an entry we
        # have never seen would be a relation to a thing we cannot name.
        ops.append({"op": "relation", "subject": "$interest", "edge": "part_of",
                    "object": summaries[parent], "from": "$event"})

    return Record(subject=f"{person}: {fields['summary'][:60]}",
                  locator=f"items[{index}]", quote=_text(item), ops=ops,
                  needs=person, subject_ref="$interest")


def _donor_op(values: dict[str, Any]) -> dict[str, Any] | None:
    """The donor as an organisation, when the register says it is one."""
    status = str(values.get("DonorStatus") or "").strip().casefold()
    org_type = DONOR_ORG_TYPE.get(status)
    if not org_type:
        return None
    name = (values.get("DonorCompanyName") or values.get("DonorName") or "").strip()
    if not name:
        return None
    fields = {"name": name, "type": org_type}
    identifier = str(values.get("DonorCompanyIdentifier") or "").strip()
    source = str(values.get("DonorCompanyIdentifierSource") or "").strip().casefold()
    if identifier and source == "companies house":
        # The id, and only the id. "A Companies House number means a GB company"
        # is true and is still not something this document says, and an entity
        # whose country nobody wrote down is better than one where we cannot
        # tell which values came from a register and which from us.
        fields["companies_house_id"] = identifier
    return {"op": "entity", "as": "$donor", "type": "organisation",
            "from": "$event", "fields": fields}
