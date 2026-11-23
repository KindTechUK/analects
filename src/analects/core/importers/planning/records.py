"""From the rows a page was reduced to, the records it is evidence for (D57, D64).

An application's records are the same on every portal — the permit and its
site, its dates, its counts, its applicant and who decides it, where it is,
and the documents worth reading — and each reads the portal's own labels
through its field map. A case's records are its service's own.
"""

from __future__ import annotations

import re
from typing import Any

from .. import Dataset, Record
from .cases import DPEA_TYPES, NSIP_STAGES, NSIP_STATUS, PEDW_TYPES
from .common import (DEVELOPER_DOCS, decision_level, eia_outcome, is_neighbour_consultation,
                     iso_date, organisation_only, permit_type, status_of)
from .portals import BY_PRODUCT, Portal, ocella_date

#: Dates that move: each reading is dated by the day it was read.
MOVING = {"comments_until", "neighbour_consultation_expires", "advert_expires",
          "determination_deadline", "committee_at", "hearing_at"}


def portal_of(meta: dict) -> Portal:
    return BY_PRODUCT[meta.get("portal", "idox")]


def site_op(meta: dict) -> tuple[dict, dict]:
    site = meta["site"]
    return ({"op": "entity", "as": "$site", "type": "data_center", "from": "$event",
             "fields": {"name": str(site)}},
            {"$site": f"no site named {site!r} is held: research it first, with its own "
                      "sources, then attach its applications"})


def claim(entity: str, prop: str, value: Any, **more) -> dict:
    return {"op": "claim", "entity": entity, "property": prop, "value": value,
            "from": "$event", **{k: v for k, v in more.items() if v}}


def on_permit(data: Dataset, meta: dict, locator: str, claims: list[dict]) -> Record | None:
    if not claims:
        return None
    ref = meta["reference"]
    return Record(subject=f"{ref} {locator}", locator=locator, quote=data.text,
                  ops=claims, needs=f"permit:{ref}", uses={"$permit": f"permit:{ref}"})


# ------------------------------------------------------------------ applications


def summary(data: Dataset, meta: dict) -> Record | None:
    portal, rows = portal_of(meta), dict(data.rows)
    reference = portal.reference(rows, meta.get("base") or data.url)
    if not reference:
        return Record(subject=data.url, locator="summary", quote="", ops=[],
                      skip="the page shows no reference: not an application")
    meta["reference"] = reference
    proposal = portal.value(rows, "proposal")
    fields: dict[str, Any] = {"permit_number": reference, "title": proposal or reference,
                              "permit_type": permit_type(reference, portal.value(rows, "type"),
                                                         proposal),
                              "docket_url": meta["base"]}
    if meta.get("authority_quoted"):
        fields["authority"] = meta["authority"]
    received = iso_date(portal.value(rows, "received"))
    if received:
        fields["filed_at"] = received
    validated = iso_date(portal.value(rows, "validated"))
    if validated:
        fields["validated_at"] = validated
    site, needs = site_op(meta)
    ops: list[dict[str, Any]] = [site, {"op": "entity", "as": "$permit", "type": "permit",
                                        "from": "$event", "fields": fields}]
    kind = fields["permit_type"]
    decision = portal.value(rows, "decision")
    status = status_of(rows, kind, status=portal.value(rows, "status"), decision=decision)
    outcome = eia_outcome(decision or "") \
        if kind in ("eia_screening", "eia_scoping") or status == "determined" else None
    if outcome:
        ops.append(claim("$permit", "eia_required", outcome,
                         valid_from=iso_date(portal.value(rows, "decided"))))
    if status:
        early = status in ("validated", "under_review")
        # a decision is a step dated by the day it was decided (D49d, D66d)
        ops.append(claim("$permit", "status", status,
                         valid_from=(validated or received) if early
                         else iso_date(portal.value(rows, "decided"))))
    ops.append({"op": "relation", "subject": "$permit", "edge": "for", "object": "$site",
                "from": "$event"})
    # a neighbour's record of being consulted is not the deciding council's (D66d)
    if meta.get("authority_quoted") and not is_neighbour_consultation(reference, proposal):
        ops.append(claim("$site", "planning_authority", meta["authority"]))
    return Record(subject=f"{reference} ({meta['authority']})", locator=meta.get(
                      "locator", "summary"), quote=data.text, ops=ops, subject_ref="$permit",
                  provides=f"permit:{reference}", requires_existing=needs)


def dates(data: Dataset, meta: dict) -> Record | None:
    portal, found, seen = portal_of(meta), [], set()
    for label, value in data.rows:
        prop = portal.dates.get(label)
        day = iso_date(ocella_date(label, value)) if prop else None
        if not prop or not day or prop in seen:
            continue
        seen.add(prop)
        found.append(claim("$permit", prop, day,
                           valid_from=meta["observed"] if prop in MOVING else None))
    return on_permit(data, meta, "dates", found)


def comments(data: Dataset, meta: dict) -> Record | None:
    portal = portal_of(meta)
    found = [claim("$permit", portal.counts[label], n, valid_from=meta["observed"])
             for label, n in data.rows if label in portal.counts]
    return on_permit(data, meta, "comments", found)


def details(data: Dataset, meta: dict) -> list[Record]:
    portal, rows, ref, out = portal_of(meta), dict(data.rows), meta["reference"], []
    label, applicant = portal.label(rows, "applicant")
    if applicant and organisation_only(applicant):
        out.append(Record(
            subject=f"{ref} applicant", locator="details", quote=f"{label}: {applicant}",
            ops=[{"op": "entity", "as": "$applicant", "type": "organisation",
                  "from": "$event", "fields": {"name": applicant, "type": "company"}},
                 {"op": "relation", "subject": "$permit", "edge": "applicant",
                  "object": "$applicant", "from": "$event"}],
            needs=f"permit:{ref}", uses={"$permit": f"permit:{ref}"}))
    # who decides it, as the portal last said: an expected level can change,
    # so each reading is dated by the day it was read (D62)
    for label in portal.levels:
        level = decision_level(rows.get(label) or "")
        if level:
            out.append(Record(
                subject=f"{ref} decision level", locator="details",
                quote=f"{label}: {rows[label]}",
                ops=[claim("$permit", "decision_level", level, valid_from=meta["observed"])],
                needs=f"permit:{ref}", uses={"$permit": f"permit:{ref}"}))
            break
    return out


def grid(data: Dataset, meta: dict) -> Record | None:
    """An easting and northing the portal publishes: the permit's grid
    reference, from which its point is derived (D58)."""
    portal, rows = portal_of(meta), dict(data.rows)
    east, north = portal.value(rows, "easting"), portal.value(rows, "northing")
    if not (re.fullmatch(r"\d{5,6}(\.\d+)?", east) and re.fullmatch(r"\d{5,7}(\.\d+)?", north)):
        return None
    return on_permit(data, meta, "grid reference",
                     [claim("$permit", "grid_reference", f"E {east} N {north}")])


def planit(data: Dataset, meta: dict) -> Record | None:
    rows = dict(data.rows)
    ref = meta["reference"]
    lat, lon = rows.get("location_y"), rows.get("location_x")
    if not rows:
        return Record(subject=f"{ref} location", locator="PlanIt", quote="", ops=[],
                      skip="PlanIt holds no record of this application")
    if not (lat and lon):
        return Record(subject=f"{ref} location", locator="PlanIt", quote="", ops=[],
                      skip="PlanIt publishes no location for this application")
    return Record(subject=f"{ref} location", locator="PlanIt record",
                  quote=f"location_y: {lat}\nlocation_x: {lon}",
                  ops=[claim("$permit", "coordinates", f"{lat},{lon}")],
                  needs=f"permit:{ref}", uses={"$permit": f"permit:{ref}"})


def documents(data: Dataset, meta: dict) -> Record | None:
    """The documents worth reading, as leads on the site. The lead names the
    page that lists them, because a council hands out a document only in the
    session that listed it (D58)."""
    fresh = meta.get("fresh") or []
    if not fresh:
        return None
    ref = meta["reference"]
    site, needs = site_op(meta)
    ops: list[dict[str, Any]] = [site]
    for day, value in fresh:
        description, link = value.rsplit(" | ", 1)
        what = ("what the developer says it will build: megawatts, floorspace, height, "
                "backup generators and fuel, water, heat, jobs and cost"
                if DEVELOPER_DOCS.search(description) else "what the consultee says")
        ops.append({"op": "defer", "reason": "unread_source", "entity": "$site",
                    "source": link,
                    "text": f"{ref}: {description} ({day}), open it from "
                            f"{meta['documents_tab']} — read it for {what}"})
    return Record(subject=f"{ref} documents", locator="documents", quote=data.text,
                  ops=ops, requires_existing=needs)


def whole_page(data: Dataset, meta: dict) -> list[Record | None]:
    """A portal that shows an application on one page: every record from it,
    each citing the one reading."""
    first = summary(data, meta)
    if first is None or first.skip:
        return [first]
    doc_rows = [(d, v) for d, v in data.rows if re.fullmatch(r"\d{2}/\d{2}/\d{4}", d)]
    meta = {**meta, "fresh": [(d, v) for d, v in meta.get("fresh") or doc_rows]}
    return [first, dates(data, meta), comments(data, meta), *details(data, meta),
            grid(data, meta), documents(data, meta) if meta.get("documents_tab") else None]


def unread_portal(data: Dataset, meta: dict) -> Record:
    """An application on a portal analects has no reader for: said, never guessed at.
    Nothing was read, so there is nothing to cite; the application stays a
    candidate of its scope until someone reads it by hand."""
    return Record(subject=meta["url"], locator="application", quote="", ops=[],
                  skip=f"no reader for {meta['product']}: read the page by hand and "
                       "record it with `analects sweep record`")


# ------------------------------------------------------------------ cases


def dpea(data: Dataset, meta: dict) -> list[Record] | Record:
    rows = dict(data.rows)
    case = rows.get("Case Reference (type of case)", "")
    m = re.match(r"(\S+)\s*\((.+)\)", case)
    if not m:
        return Record(subject=data.url, locator="case", quote="", ops=[],
                      skip="the page shows no case reference")
    reference, kind = m.group(1), m.group(2).casefold()
    fields: dict[str, Any] = {
        "permit_number": reference,
        "title": rows.get("Case Detail") or f"{m.group(2)} {reference}",
        "permit_type": next((v for k, v in DPEA_TYPES.items() if k in kind), "appeal"),
        "docket_url": data.url}
    if rows.get("Published by"):
        fields["authority"] = rows["Published by"]      # as the page names itself
    received = iso_date(rows.get("Date of receipt to DPEA") or rows.get("Date of receipt to PAD")
                        or "")
    if received:
        fields["filed_at"] = received
    issued = rows.get("Date decision issued (Decision of Case)") or rows.get(
        "Date decision issued") or ""
    m_issued = re.match(r"(\d{1,2} \w{3} \d{4})\s*(?:\((.+)\))?", issued)
    decided = iso_date(m_issued.group(1)) if m_issued else None
    if decided:
        fields["decided_at"] = decided
    ops = case_ops(meta, fields)
    status = (rows.get("Case Status") or "").casefold()
    if decided:
        ops.append(claim("$case", "status", "determined", valid_from=decided))
        outcome = eia_outcome(m_issued.group(2) or "") if m_issued else None
        if outcome and fields["permit_type"] == "eia_direction":
            ops.append(claim("$case", "eia_required", outcome, valid_from=decided))
    elif status and "decided" not in status and "closed" not in status:
        recalled = "re-called" in (rows.get("Case overview") or "")
        ops.append(claim("$case", "status", "recalled" if recalled else "appealed",
                         valid_from=received or meta["observed"]))
        if recalled:
            # Ministers took the decision themselves: that is who decides it (D62)
            ops.append(claim("$case", "decision_level", "ministers",
                             valid_from=received or meta["observed"]))
    target = iso_date(rows.get("DPEA target date", ""))
    if target:
        ops.append(claim("$case", "determination_deadline", target,
                         valid_from=meta["observed"]))
    council = re.search(r"\(([^()]+)\)\s*$", rows.get("Authority (and reference)", ""))
    return case_records(data, meta, reference, "DPEA", ops,
                        council.group(1).strip() if council else None)


def case_ops(meta: dict, fields: dict) -> list[dict]:
    site, _ = site_op(meta)
    return [site, {"op": "entity", "as": "$case", "type": "permit", "from": "$event",
                   "fields": fields},
            {"op": "relation", "subject": "$case", "edge": "for", "object": "$site",
             "from": "$event"}]


def case_records(data: Dataset, meta: dict, reference: str, service: str, ops: list[dict],
                 follows: str | None) -> list[Record]:
    _, needs = site_op(meta)
    out = [Record(subject=f"{reference} ({service})", locator="case", quote=data.text,
                  ops=ops, subject_ref="$case", provides=f"case:{reference}",
                  requires_existing=needs)]
    # the council application it follows: a record of its own, so a case whose
    # application is not held yet still lands, and only the link waits
    if follows:
        out.append(Record(
            subject=f"{reference} follows {follows}", locator="case", quote=data.text,
            ops=[{"op": "entity", "as": "$council_permit", "type": "permit",
                  "from": "$event", "fields": {"permit_number": follows}},
                 {"op": "relation", "subject": "$case", "edge": "follows",
                  "object": "$council_permit", "from": "$event"}],
            needs=f"case:{reference}", uses={"$case": f"case:{reference}"},
            subject_ref="$council_permit",
            requires_existing={"$council_permit": "the council application this case "
                                                  "follows is not held: import it first"}))
    return out


def said_date(text: str) -> str | None:
    m = re.search(r"(\d{1,2} [A-Z][a-z]+ \d{4})", text or "")
    return iso_date(m.group(1)) if m else None


def pins(data: Dataset, meta: dict) -> list[Record] | Record:
    """A Planning Inspectorate case: an appeal an inspector decides, one the
    Secretary of State recovered, or an application called in (D64)."""
    rows = dict(data.rows)
    said = [v for k, v in data.rows if k == "Said"]
    reference = rows.get("Reference") or rows.get("Appeal reference")
    if not reference:
        return Record(subject=data.url, locator="case", quote="", ops=[],
                      skip="the page shows no case reference")
    kind_words = " ".join(rows.get(k, "") for k in ("Case Type", "Appeal type", "Jurisdiction",
                                                      "Heading")).casefold()
    kind = ("call_in" if re.search(r"call(ed)?[- ]in", kind_words) else
            "recovered_appeal" if re.search(r"recover|secretary of state", kind_words)
            else "appeal")
    case_type = rows.get("Case Type") or rows.get("Appeal type") or "Appeal"
    fields: dict[str, Any] = {"permit_number": reference, "title": f"{case_type} {reference}",
                              "permit_type": kind, "docket_url": data.url,
                              "authority": "Planning Inspectorate"}
    started = iso_date(rows.get("Start Date", ""))
    if started:
        fields["filed_at"] = started
    outcome = rows.get("Decision and Outcome") or next(
        (s for s in said if re.match(r"(allowed|dismissed|split)", s, re.I)), "")
    decided = iso_date(rows.get("Decision Date", "")) or (said_date(outcome) if outcome else None)
    if decided:
        fields["decided_at"] = decided
    ops = case_ops(meta, fields)
    level = "secretary_of_state" if kind in ("call_in", "recovered_appeal") else "inspector"
    ops.append(claim("$case", "decision_level", level,
                     valid_from=started or meta["observed"]))
    if decided:
        low = outcome.casefold()
        status = ("granted" if low.startswith("allowed") else
                  "denied" if low.startswith("dismissed") else "determined")
        ops.append(claim("$case", "status", status, valid_from=decided))
    else:
        ops.append(claim("$case", "status", "recalled" if kind == "call_in" else "appealed",
                         valid_from=started or meta["observed"]))
    due = iso_date(rows.get("Interested Party Comments due", "")) or next(
        (said_date(s) for s in said if "comment" in s.casefold()), None)
    if due:
        ops.append(claim("$case", "comments_until", due, valid_from=meta["observed"]))
    procedure = (rows.get("Procedure") or rows.get("Appeal procedure") or "").casefold()
    heard = (iso_date(rows.get("Event Date", "")) if procedure in ("inquiry", "hearing")
             else None) or next((said_date(s) for s in said
                                 if re.search(r"inquiry|hearing", s, re.I)), None)
    if heard:
        ops.append(claim("$case", "hearing_at", heard, valid_from=meta["observed"]))
    follows = rows.get("Application number") or rows.get("LPA Reference")
    return case_records(data, meta, reference, "Planning Inspectorate", ops, follows)


def nsip(data: Dataset, meta: dict) -> list[Record] | Record | None:
    """A nationally significant project on the Planning Inspectorate's register:
    its register row, and — a second reading — its page (D64)."""
    rows = dict(data.rows)
    reference = meta["reference"]
    if meta["tab"] == "nsip_page":
        said = [v for k, v in data.rows if k == "Said"]
        due = next((said_date(s) for s in said if "have your say" in s), None)
        if not due:
            return None
        return Record(subject=f"{reference} representations", locator="project page",
                      quote=data.text,
                      ops=[claim("$case", "comments_until", due, valid_from=meta["observed"])],
                      needs=f"case:{reference}", uses={"$case": f"case:{reference}"})
    if not rows.get("Project reference"):
        return Record(subject=reference, locator="register", quote="", ops=[],
                      skip="the register has no project with this reference")
    fields: dict[str, Any] = {"permit_number": reference,
                              "title": rows.get("Project name") or reference,
                              "permit_type": "dco", "docket_url": meta["page"],
                              "authority": "Planning Inspectorate"}
    filed = iso_date(rows.get("Date of application", ""))
    if filed:
        fields["filed_at"] = filed
    decided = iso_date(rows.get("Date of decision", ""))
    if decided:
        fields["decided_at"] = decided
    ops = case_ops(meta, fields)
    stage = NSIP_STAGES.get((rows.get("Stage") or "").casefold())
    if stage:
        ops.append(claim("$case", "nsip_stage", stage, valid_from=meta["observed"]))
        if NSIP_STATUS.get(stage):
            ops.append(claim("$case", "status", NSIP_STATUS[stage], valid_from=meta["observed"]))
    ops.append(claim("$case", "decision_level", "secretary_of_state",
                     valid_from=meta["observed"]))
    east, north = rows.get("Grid reference - Easting"), rows.get("Grid reference - Northing:")
    if east and north:
        ops.append(claim("$case", "grid_reference", f"E {east} N {north}"))
    out = case_records(data, meta, reference, "national infrastructure", ops, None)
    applicant = rows.get("Applicant name")
    if applicant and organisation_only(applicant):
        out.append(Record(
            subject=f"{reference} applicant", locator="register",
            quote=f"Applicant name: {applicant}",
            ops=[{"op": "entity", "as": "$applicant", "type": "organisation",
                  "from": "$event", "fields": {"name": applicant, "type": "company"}},
                 {"op": "relation", "subject": "$case", "edge": "applicant",
                  "object": "$applicant", "from": "$event"}],
            needs=f"case:{reference}", uses={"$case": f"case:{reference}"}))
    return out


def pedw(data: Dataset, meta: dict) -> list[Record] | Record:
    """A PEDW case: an appeal, a call-in, or a Development of National
    Significance, which Welsh Ministers decide (D64)."""
    rows = dict(data.rows)
    reference = rows.get("ticketnumber")
    if not reference:
        return Record(subject=data.url, locator="case", quote="", ops=[],
                      skip="the page shows no case reference")
    case_type = rows.get("pinswg_appealcasetype") or ""
    kind = next((v for k, v in PEDW_TYPES.items() if k in case_type.casefold()), "appeal")
    title = re.sub(rf"^.*?{re.escape(reference)}\s*-\s*", "", rows.get("title") or "") \
        or f"{case_type} {reference}"
    fields: dict[str, Any] = {"permit_number": reference, "title": title,
                              "permit_type": kind, "docket_url": data.url,
                              "authority": "Planning and Environment Decisions Wales"}
    opened = iso_date((rows.get("createdon") or "")[:10])
    if opened:
        fields["filed_at"] = opened
    decided = iso_date(rows.get("pinswg_decisiondate", ""))
    if decided:
        fields["decided_at"] = decided
    ops = case_ops(meta, fields)
    level = "welsh_ministers" if kind in ("dns", "call_in") else "inspector"
    ops.append(claim("$case", "decision_level", level, valid_from=opened or meta["observed"]))
    if decided:
        ops.append(claim("$case", "status", "determined", valid_from=decided))
    else:
        ops.append(claim("$case", "status", "notified" if kind == "dns" else "appealed",
                         valid_from=opened or meta["observed"]))
    east = rows.get("pinswg_anticipatedgridreferenceeastingtext")
    north = rows.get("pinswg_anticipatedgridreferencenorthingtext")
    if east and north:
        ops.append(claim("$case", "grid_reference", f"E {east} N {north}"))
    out = case_records(data, meta, reference, "PEDW", ops, rows.get("pinswg_lpareference"))
    applicant = rows.get("_pinswg_appellant_value")
    if applicant and organisation_only(applicant):
        out.append(Record(
            subject=f"{reference} applicant", locator="case",
            quote=f"_pinswg_appellant_value: {applicant}",
            ops=[{"op": "entity", "as": "$applicant", "type": "organisation",
                  "from": "$event", "fields": {"name": applicant, "type": "company"}},
                 {"op": "relation", "subject": "$case", "edge": "applicant",
                  "object": "$applicant", "from": "$event"}],
            needs=f"case:{reference}", uses={"$case": f"case:{reference}"}))
    return out
