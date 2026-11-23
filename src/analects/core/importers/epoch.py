"""Epoch AI's AI Data Centers dataset.

    https://epoch.ai/data/ai-data-centers        (CC-BY 4.0, credited in the source row)

The download is a zip of several CSVs. Two of them matter here:

  data_centers.csv           one row per site: name, country, address, owner,
                             users, energy companies
  data_center_timelines.csv  one row per dated observation of a site: buildings
                             operational, IT power, grid power, H100-equivalents,
                             capital cost, and a sentence describing what changed

That second file is the reason this dataset is worth importing: it is a buildout
history, so the values arrive already dated and land as ranges on a timeline
rather than as a single "current" number with nothing behind it. Rows dated after
the dataset was published are Epoch's forecast, and are stored as projections
(D31e) — which is also what makes them expire on their own through the
`projection_passed` stale rule.

Two judgements the importer makes, both visible in the output:

  * Epoch tags owners, users and investors `#confident`, `#likely` or
    `#speculative`. A `#speculative` tag becomes a `rumoured` relation, so it is
    listed under Rumours and scores half. The other two are stated.
  * Status is not in the dataset. `Buildings operational` is, so status is a
    `derived` claim from that count — operational once a building is, otherwise
    under construction — with the buildings claim as its input, so it is scored
    from it and flagged if it is ever withdrawn.

Everything Epoch cites in `Selected Sources` is a primary document we would
rather have: an air permit, an SEC filing, a utility board update, the builder's
own project page. The row itself is an aggregator claim at 0.40, which is how
the pack says to treat it — but the citation is not nothing, and dropping it was
the reason every imported value sat one source deep forever. Each site now
carries a parked note listing what Epoch cites and has not been read, attached
to the site so it shows in that site's brief. `--fetch` is how you close it
(D39c).
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from pathlib import Path
from typing import Iterator

from . import Dataset, ImportFailed, Record

URL = "https://epoch.ai/data/data_centers/data_centers.zip"
PUBLISHER = "Epoch AI"
SITES = "data_centers.csv"
TIMELINES = "data_center_timelines.csv"

#: Only the countries this dataset actually uses; an unknown one is left unset
#: rather than guessed, and shows up as a missing required property.
ISO = {
    "United States": "US", "United States of America": "US", "China": "CN",
    "Norway": "NO", "Malaysia": "MY", "United Kingdom": "GB", "Indonesia": "ID",
    "Australia": "AU", "Portugal": "PT", "United Arab Emirates": "AE",
    "Japan": "JP", "France": "FR", "Germany": "DE", "Canada": "CA",
    "India": "IN", "South Korea": "KR", "Saudi Arabia": "SA", "Sweden": "SE",
    "Finland": "FI", "Ireland": "IE", "Netherlands": "NL", "Spain": "ES",
    "Israel": "IL", "Singapore": "SG", "Switzerland": "CH", "Italy": "IT",
    "Poland": "PL", "Denmark": "DK", "Brazil": "BR", "Taiwan": "TW",
}

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL",
    "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT",
    "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI",
    "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC",
}

#: Address cells that name only the country carry no location at all.
COUNTRY_ONLY = {k.lower() for k in ISO} | {"usa", "us", "united states of america"}

#: Epoch's own confidence tag -> the claim kind we store it as.
TAG_KIND = {"confident": "stated", "likely": "stated", "speculative": "rumoured"}


# ------------------------------------------------------------------ reading


def _csv_records(text: str) -> Iterator[tuple[int, dict[str, str], str]]:
    """Yield (row number, row, the row's own text) — the text verbatim (D31c).

    `csv.reader` pulls lines from the iterator only as it needs them, so the
    lines drawn between two rows are exactly that row's text, embedded newlines
    and all. That is what lets a row quote itself.
    """
    pending: list[str] = []

    def lines() -> Iterator[str]:
        for line in io.StringIO(text, newline=""):
            pending.append(line)
            yield line

    reader = csv.reader(lines())
    header = next(reader, None)
    if not header:
        raise ImportFailed("empty CSV")
    pending.clear()
    for number, values in enumerate(reader, start=2):
        raw = "".join(pending).strip("\r\n")
        pending.clear()
        if not any(v.strip() for v in values):
            continue
        row = dict(zip(header, values))
        yield number, row, raw


def _bundle(files: dict[str, str]) -> str:
    """The snapshot: both CSVs, each under a line naming it (D31c)."""
    return "\n".join(f"=== {name} ===\n{files[name]}" for name in sorted(files))


class EpochDataCenters:
    name = "epoch-data-centers"
    description = ("Epoch AI's AI Data Centers dataset (CC-BY): sites, owners "
                   "and a dated buildout timeline for each")

    def load(self, path: str | None) -> Dataset:
        files, retrieved = self._read(path)
        missing = {SITES, TIMELINES} - set(files)
        if missing:
            raise ImportFailed(f"the dataset is missing {', '.join(sorted(missing))}")
        # A live aggregator feed carries no publication date of its own, so the
        # honest date is the day we retrieved this copy. `analects import
        # --published-at` pins it when the copy is older than the file.
        return Dataset(text=_bundle(files), url=URL, source_type="aggregator",
                       publisher=PUBLISHER, published_at=retrieved)

    def _read(self, path: str | None) -> tuple[dict[str, str], str]:
        if path is None:
            raise ImportFailed(
                f"say where the dataset is: download {URL} and pass the .zip, or "
                f"a directory holding {SITES} and {TIMELINES}")
        source = Path(path)
        if not source.exists():
            raise ImportFailed(f"{path} does not exist")
        if source.is_dir():
            files = {n: (source / n).read_text(encoding="utf-8")
                     for n in (SITES, TIMELINES) if (source / n).exists()}
            stamps = [(source / n).stat().st_mtime for n in files]
            return files, _day(max(stamps)) if stamps else ""
        if zipfile.is_zipfile(source):
            with zipfile.ZipFile(source) as z:
                wanted = [i for i in z.infolist()
                          if Path(i.filename).name in (SITES, TIMELINES)]
                files = {Path(i.filename).name: z.read(i.filename).decode("utf-8")
                         for i in wanted}
                built = max((i.date_time for i in wanted), default=None)
                return files, ("%04d-%02d-%02d" % built[:3]) if built else ""
        raise ImportFailed(f"{path} is neither a directory nor a zip")

    # ------------------------------------------------------------- records

    def records(self, data: Dataset, limit: int | None = None) -> Iterator[Record]:
        files = _unbundle(data.text)
        sites = list(_csv_records(files[SITES]))
        if limit:
            sites = sites[:limit]
        wanted = {row["Name"] for _, row, _ in sites}

        for number, row, raw in sites:
            yield _site_record(number, row, raw)

        # An observation holds until the next one of the same site replaces it
        # (D31f). Left open-ended they would all overlap, and a site would read
        # as disputing every figure with its own earlier self.
        by_site: dict[str, list] = {}
        for number, row, raw in _csv_records(files[TIMELINES]):
            if row.get("Data center") in wanted:
                by_site.setdefault(row["Data center"], []).append((number, row, raw))
        for observations in by_site.values():
            observations.sort(key=lambda o: (o[1].get("Date") or "", o[0]))
            for index, (number, row, raw) in enumerate(observations):
                nxt = observations[index + 1][1] if index + 1 < len(observations) else None
                record = _timeline_record(number, row, raw, data.published_at,
                                          (nxt.get("Date") or "")[:10] if nxt else None)
                if record:
                    yield record


IMPORTER = EpochDataCenters()


def _unbundle(text: str) -> dict[str, str]:
    files, current = {}, None
    for line in text.split("\n"):
        if line.startswith("=== ") and line.endswith(" ==="):
            current = line[4:-4]
            files[current] = []
        elif current:
            files[current].append(line)
    return {k: "\n".join(v) for k, v in files.items()}


def _day(stamp: float) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(stamp, timezone.utc).date().isoformat()


# ------------------------------------------------------------- site records


def _tagged(cell: str) -> list[tuple[str, str]]:
    """`"OpenAI #likely, Microsoft #confident"` -> [(name, kind), ...]."""
    out = []
    for part in cell.split(","):
        part = part.strip()
        if not part:
            continue
        name, _, tag = part.partition("#")
        name = name.strip()
        if name:
            out.append((name, TAG_KIND.get(tag.strip().lower(), "stated")))
    return out


def _place(address: str) -> dict[str, str]:
    """City and state out of a US postal address; nothing when it is not one."""
    parts = [p.strip() for p in address.split(",") if p.strip()]
    if len(parts) < 2:
        return {}
    tail = parts[-1].split()
    if tail and tail[0].upper() in US_STATES:
        return {"region": tail[0].upper(), "locality": parts[-2]}
    return {}


def _org_ops(ref: str, name: str) -> dict:
    return {"op": "entity", "as": ref, "type": "organisation", "from": "$event",
            "fields": {"name": name, "type": "company"}}


def _site_record(number: int, row: dict[str, str], raw: str) -> Record:
    name = row["Name"].strip()
    fields = {"name": name}
    country = ISO.get(row.get("Country", "").strip())
    if country:
        fields["country"] = country
    address = row.get("Address", "").strip()
    if address and address.lower() not in COUNTRY_ONLY:
        fields["address"] = address
    if country == "US":
        fields.update(_place(address))

    ops: list[dict] = []
    edges: dict[str, str] = {}
    seen: dict[str, str] = {}

    def org(org_name: str) -> str:
        if org_name not in seen:
            ref = f"$org{len(seen)}"
            seen[org_name] = ref
            ops.append(_org_ops(ref, org_name))
        return seen[org_name]

    owners = _tagged(row.get("Owner", ""))
    if owners:
        edges["owner"] = org(owners[0][0])

    site = {"op": "entity", "as": "$site", "type": "data_center", "from": "$event",
            "fields": fields, "edges": edges}
    ops.append(site)

    # extra owners, users and energy companies are relations rather than part of
    # creation, so a #speculative one can carry its own kind
    for extra, kind in owners[1:]:
        ops.append({"op": "relation", "subject": "$site", "edge": "owner",
                    "object": org(extra), "from": "$event", "kind": kind})
    for user, kind in _tagged(row.get("Users", "")):
        ops.append({"op": "relation", "subject": "$site", "edge": "tenant",
                    "object": org(user), "from": "$event", "kind": kind})
    for builder, kind in _tagged(row.get("Construction companies", "")):
        ops.append({"op": "relation", "subject": "$site", "edge": "developer",
                    "object": org(builder), "from": "$event", "kind": kind})

    for index, (utility, kind) in enumerate(_tagged(row.get("Energy companies", ""))):
        ref = f"$utility{index}"
        ops.append({"op": "entity", "as": ref, "type": "utility", "from": "$event",
                    "fields": {"name": utility,
                               **({"country": country} if country else {})}})
        ops.append({"op": "relation", "subject": "$site", "edge": "served_by",
                    "object": ref, "from": "$event", "kind": kind})

    cited = _cited(row.get("Selected Sources", ""))
    if cited:
        ops.append({"op": "defer", "entity": "$site", "reason": "unread_source",
                    "text": f"Epoch cites {len(cited)} document(s) for this site "
                            f"that we have not read: " + "; ".join(cited)})

    # organisations must exist before the site that points at them
    ops.sort(key=lambda o: 0 if o.get("type") in ("organisation", "utility") else 1)
    return Record(subject=name, locator=f"{SITES} row {number}", quote=raw, ops=ops,
                  provides=name, subject_ref="$site")


#: Epoch writes its citations as a markdown list, `- [title](url)`.
CITATION = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")


def _cited(text: str) -> list[str]:
    """What this row points at, as `title — url`, in the order Epoch wrote it."""
    return [f"{title.strip()} — {url}" for title, url in CITATION.findall(text or "")]


# --------------------------------------------------------- timeline records

#: Epoch's column -> (our property, how to convert the number)
TIMELINE_PROPS = (
    ("IT power (MW)", "it_power_mw", lambda v: f"{v:g}"),
    ("Power (MW)", "grid_capacity_mw", lambda v: f"{v:g}"),
    ("H100 equivalents", "compute_h100e", lambda v: f"{round(v):d}"),
    ("Buildings operational", "buildings", lambda v: f"{round(v):d}"),
    ("Total capital cost (2025 USD billions)", "capex",
     lambda v: f"USD {v * 1e9:.0f}"),
)


def _number(cell: str) -> float | None:
    try:
        return float(cell.replace(",", "").strip())
    except (ValueError, AttributeError):
        return None


def _timeline_record(number: int, row: dict[str, str], raw: str,
                     published_at: str | None,
                     until: str | None = None) -> Record | None:
    site = row.get("Data center", "").strip()
    date = (row.get("Date") or "").strip()[:10]
    if not (site and date):
        return None

    # a row dated after the dataset was published is Epoch's forecast (D31e)
    kind = "projection" if published_at and date > published_at else "stated"
    ops: list[dict] = []
    buildings_ref = None
    for column, prop, render in TIMELINE_PROPS:
        value = _number(row.get(column, ""))
        if value is None:
            continue
        if prop != "buildings" and value == 0:
            continue                    # "nothing built yet" is not a measurement
        op = {"op": "claim", "entity": site, "property": prop,
              "value": render(value), "from": "$event", "valid_from": date,
              "valid_to": until, "kind": kind}
        if prop == "buildings":
            op["as"] = buildings_ref = "$buildings"
        ops.append(op)

    if buildings_ref:
        built = _number(row.get("Buildings operational", "")) or 0
        status = {"op": "claim", "entity": site, "property": "status",
                  "value": "operational" if built > 0 else "construction",
                  "from": "$event", "valid_from": date, "valid_to": until}
        if kind == "projection":
            # A status read off a forecast building count is itself a forecast
            # (D32b). Called `derived` it would become the site's current status,
            # so a campus with nothing built read as "operational".
            status["kind"] = "projection"
        else:
            status.update(kind="derived", method="epoch_buildings_operational",
                          inputs=[buildings_ref])
        ops.append(status)
    if not ops:
        return None
    return Record(subject=f"{site} @ {date}", locator=f"{TIMELINES} row {number}",
                  quote=raw, ops=ops, needs=site)
