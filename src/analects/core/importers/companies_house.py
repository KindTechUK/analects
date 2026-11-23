"""Companies House: the company register, from the free bulk product.

    https://download.companieshouse.gov.uk/en_output.html
    BasicCompanyData-YYYY-MM-01-partN_7.zip  ->  one CSV row per company

The register is what turns a name in someone else's document into a node. A
donation is declared to "Neil Hudgell Limited"; a grid connection is held by
"Apatura Project 21 Ltd"; a planning file names a developer. Each is a string
until a company number is attached to it, and then two packs that never met
resolve to the same organisation.

**Free, and keyless.** Companies House's REST API needs an API key; the bulk
product does not, so this importer reads the published CSV. That matters more
than convenience: it is why the slice could be verified end to end against the
real source rather than a fixture somebody hand-wrote.

**The registered office is not the company.** The obvious way to group SPVs is
the address they share, and it is a trap. Measured on the real download, the one
postcode behind the Apatura companies carries over nine hundred companies across
four of the seven parts — it is a serviced office, used by whoever pays for it.
So the address is stored, because it is a fact the register asserts, and it is
never a discriminator and never grounds a merge (D37b). The engine's existing
rule about values a population shares (D32f) then does the rest.

**Previous names become aliases.** A company that was renamed is the same
company, and the register says so with its own dated previous-name columns.
"""

from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path
from typing import Any, Iterator

from . import Dataset, ImportFailed, Record

PRODUCT = "https://download.companieshouse.gov.uk/en_output.html"
PUBLISHER = "Companies House"

#: The columns this importer reads. The bulk file has about fifty; the rest are
#: filing deadlines and mortgage counts, which are not what a research record is
#: for and are left where they are.
NAME = "CompanyName"
NUMBER = " CompanyNumber"          # the register's own header spacing
ADDRESS = ("RegAddress.CareOf", "RegAddress.POBox", "RegAddress.AddressLine1",
           " RegAddress.AddressLine2", "RegAddress.PostTown", "RegAddress.County",
           "RegAddress.PostCode")
STATUS = "CompanyStatus"
INCORPORATED = "IncorporationDate"


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _date(value: str) -> str | None:
    """`28/10/2024` as the register writes it -> an ISO date."""
    parts = _clean(value).split("/")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return None
    day, month, year = parts
    return f"{year}-{month}-{day}"


def _address(row: dict[str, str]) -> str:
    """The registered office on one line, in the register's own order."""
    return ", ".join(p for p in (_clean(row.get(c)) for c in ADDRESS) if p)


def _row_text(header: list[str], row: dict[str, str]) -> str:
    """A record quotes itself as the CSV writes it (D31c)."""
    out = io.StringIO()
    csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="").writerow(
        [row.get(c, "") for c in header])
    return out.getvalue()


class CompaniesHouse:
    name = "companies-house"
    description = ("The UK company register (Companies House free bulk product): "
                   "company numbers, registered offices and previous names")

    def load(self, path: str | None) -> Dataset:
        if path is None:
            raise ImportFailed(
                f"say which companies: pass a BasicCompanyData CSV (or the zip it "
                f"comes in) from {PRODUCT}")
        file = Path(path)
        if not file.exists():
            raise ImportFailed(f"{path} does not exist")
        if file.suffix.casefold() == ".zip":
            with zipfile.ZipFile(file) as archive:
                names = [n for n in archive.namelist() if n.casefold().endswith(".csv")]
                if not names:
                    raise ImportFailed(f"{file.name} holds no CSV")
                text = archive.read(names[0]).decode("utf-8", "replace")
        else:
            text = file.read_text(encoding="utf-8", errors="replace")
        if NAME not in text[:400]:
            raise ImportFailed(
                f"{file.name} is not a BasicCompanyData file (no {NAME!r} column): "
                f"download one from {PRODUCT}")
        return Dataset(text=text, url=PRODUCT, source_type="official_record",
                       publisher=PUBLISHER)

    def records(self, data: Dataset, limit: int | None = None) -> Iterator[Record]:
        reader = csv.DictReader(io.StringIO(data.text))
        header = reader.fieldnames or []
        number = _number_column(header)
        for count, row in enumerate(reader):
            if limit and count >= limit:
                return
            record = _company_record(header, row, number, count)
            if record:
                yield record


IMPORTER = CompaniesHouse()


def _number_column(header: list[str]) -> str:
    """The register ships a leading space in this header; do not rely on it."""
    for column in header:
        if column.strip() == "CompanyNumber":
            return column
    raise ImportFailed("this file has no CompanyNumber column")


def _company_record(header: list[str], row: dict[str, str], number_column: str,
                    index: int) -> Record | None:
    name = _clean(row.get(NAME))
    number = _clean(row.get(number_column))
    if not name or not number:
        return None

    fields: dict[str, Any] = {"name": name, "type": "company",
                              "companies_house_id": number}
    address = _address(row)
    if address:
        fields["registered_office"] = address
    if _clean(row.get(STATUS)):
        fields["company_status"] = _clean(row[STATUS])
    incorporated = _date(_clean(row.get(INCORPORATED, "")))
    if incorporated:
        fields["incorporated_at"] = incorporated

    ops: list[dict[str, Any]] = [
        {"op": "entity", "as": "$company", "type": "organisation",
         "from": "$event", "fields": fields}]
    for previous in _previous_names(row):
        ops.append({"op": "claim", "entity": "$company", "property": "aliases",
                    "value": previous, "from": "$event"})

    return Record(subject=f"{name} ({number})", locator=f"row {index + 1}",
                  quote=_row_text(header, row), ops=ops, subject_ref="$company")


def _previous_names(row: dict[str, str]) -> list[str]:
    """Every name this company has traded under, newest first as filed."""
    out = []
    for n in range(1, 11):
        for column in (f"PreviousName_{n}.CompanyName",
                       f" PreviousName_{n}.CompanyName"):
            value = _clean(row.get(column))
            if value:
                out.append(value)
                break
    return out
