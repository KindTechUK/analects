"""NESO's Transmission Entry Capacity register: who may connect, how much, when.

    https://api.neso.energy/api/3/action/datastore_search?resource_id=<tec>&q=<term>

The TEC register is the queue for connecting to the GB transmission system. One
row is one connection: the project's name, the company holding it, the substation
it connects to, the megawatts, the date the capacity takes effect, and where the
project has got to. It is published under the Open Government Licence and needs
no key.

**Why this register matters to a data-center graph.** A proposal's megawatts are
an ambition until somebody is holding a connection for them, and the date on that
connection is the earliest the site can draw power whatever a press release says.
The register is the check on both.

**It has no category for a data center.** `Plant Type` is a generation taxonomy —
wind, solar, storage, nuclear — with one load category, `Demand`, carrying 105 of
the 2,198 rows. A data center enters as `Demand`, usually beside
`Energy Storage System` where a battery shares the site, and the row is named
after the battery. So this importer splits `Plant Type` into one claim per part
rather than storing the string: `Demand` is then something you can query for,
which is the closest the register comes to naming a data center (D36).

**It never links a connection to a site.** Nothing in the register says which
data center a queue entry powers — the name is a substation and a battery, the
holder is a numbered SPV. Guessing from a shared place name is exactly the close
call an importer may not make (hard rule 4), so this one creates the connection
and the company and stops. A person draws the `for` edge, and `analects find` is what
puts the candidates in front of them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

from . import Dataset, ImportFailed, Record

API = ("https://api.neso.energy/api/3/action/datastore_search"
       "?resource_id=17becbab-e3e8-473f-b303-3806f43a6a10")
PUBLISHER = "National Energy System Operator"

#: The register's own project statuses, in the pack's vocabulary. These are real
#: distinctions — a project awaiting consents holds a connection agreement and a
#: project scoping does not — so the pack gained states rather than collapsing
#: five register values into two of ours.
STATUS = {
    "scoping": "queued",
    "awaiting consents": "awaiting_consents",
    "consents approved": "consented",
    "under construction/commissioning": "under_construction",
    "built": "energised",
}

AGREEMENT = {"direct connection": "direct_connection", "embedded": "embedded"}

#: `HOST TO` is the transmission owner the connection is with.
HOST = {"NGET": "National Grid Electricity Transmission",
        "SPT": "SP Transmission", "SHET": "Scottish Hydro Electric Transmission",
        "OFTO": "Offshore Transmission Owner"}


def _text(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)


def _clean(value: Any) -> str:
    return str(value).strip() if value not in (None, "") else ""


class NesoTec:
    name = "neso-tec"
    description = ("The GB transmission connection queue (NESO's TEC register): "
                   "one connection per row, with the company holding it")

    def load(self, path: str | None) -> Dataset:
        if path is None:
            raise ImportFailed(
                f"say which connections: pass a captured datastore_search "
                f"response from {API}&q=<search term>")
        file = Path(path)
        if not file.exists():
            raise ImportFailed(f"{path} does not exist")
        body = json.loads(file.read_text(encoding="utf-8"))
        result = body.get("result") or {}
        if "records" not in result:
            raise ImportFailed(f"{file.name} is not a datastore_search response "
                               f"(no result.records): pass the JSON from {API}")
        url = _clean(result.get("_links", {}).get("self")) or API
        if not url.startswith("http"):
            url = "https://api.neso.energy" + url
        return Dataset(text=_text(body), url=url, source_type="official_record",
                       publisher=PUBLISHER)

    def records(self, data: Dataset, limit: int | None = None) -> Iterator[Record]:
        body = json.loads(data.text)
        records = body["result"]["records"]
        for count, row in enumerate(records):
            if limit and count >= limit:
                return
            record = _connection_record(row, count)
            if record:
                yield record


IMPORTER = NesoTec()


def _connection_record(row: dict, index: int) -> Record | None:
    queue_id = _clean(row.get("Project ID")) or _clean(row.get("Project Number"))
    if not queue_id:
        return None
    host = _clean(row.get("HOST TO"))
    fields: dict[str, Any] = {
        "queue_id": queue_id,
        "project_name": _clean(row.get("Project Name")),
        "iso_or_utility": HOST.get(host, host or "NESO"),
    }
    if _clean(row.get("Connection Site")):
        fields["connection_site"] = _clean(row["Connection Site"])
    mw = row.get("Cumulative Total Capacity (MW)")
    if mw not in (None, ""):
        fields["requested_mw"] = str(mw)
    if _clean(row.get("MW Effective From")):
        fields["expected_in_service"] = _clean(row["MW Effective From"])[:10]
    status = STATUS.get(_clean(row.get("Project Status")).casefold())
    if status:
        fields["status"] = status
    agreement = AGREEMENT.get(_clean(row.get("Agreement Type")).casefold())
    if agreement:
        fields["agreement_type"] = agreement

    ops: list[dict[str, Any]] = [
        {"op": "entity", "as": "$connection", "type": "interconnection_request",
         "from": "$event", "fields": fields}]

    # One claim per part. The register writes "Demand;Energy Storage System" for a
    # load sharing a site with a battery, and a graph that stored that as one
    # string could not answer "which of these is a load".
    for part in _clean(row.get("Plant Type")).split(";"):
        if part.strip():
            ops.append({"op": "claim", "entity": "$connection",
                        "property": "plant_type", "value": part.strip(),
                        "from": "$event"})

    customer = _clean(row.get("Customer Name"))
    if customer:
        ops.append({"op": "entity", "as": "$customer", "type": "organisation",
                    "from": "$event", "fields": {"name": customer, "type": "company"}})
        ops.append({"op": "relation", "subject": "$connection", "edge": "customer",
                    "object": "$customer", "from": "$event"})

    return Record(subject=f"{fields['project_name'] or queue_id} ({queue_id})",
                  locator=f"records[{index}]", quote=_text(row), ops=ops,
                  subject_ref="$connection")
