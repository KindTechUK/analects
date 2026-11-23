"""A council committee's decision on an application, and who voted which way,
from the committee's own minute (D62).

Named votes on a planning application exist only in the minute: a PDF on each
council's own committee pages, laid out differently by each. analects never reads a
document with a model (D16), so a person or an agent transcribes the decision —
and analects checks the transcription against the minute:

- the **quote** must be in the minute's text, and every field — the motion, the
  amendment, each member's name — must be in the quote;
- each name must be **one councillor of that council** the graph already holds
  (`analects import councillors`); a name that is not, or that is two, refuses the
  record. Nothing is guessed;
- only the quote is kept, never the minute: a minute also names officers,
  applicants' agents and people who spoke, and none of them is stored. A quote
  that names a titled person who is not voting is refused.

    - minute: https://…/minutes.pdf         # the source; read with fetch
      text_file: minute.txt                 # or its text, read by you
      council: The City of Edinburgh Council
      committee: Development Management Sub-Committee
      date: 2026-02-04
      item: "5.1"
      application: 25/04239/PPP             # the permit it decided, if held
      quote: "<the passage with the decision and the vote>"
      motion: "<the motion's words, inside the quote>"   # or a list of passages
      amendment: "<the amendment's words, inside the quote>"
      for_motion: [Griffiths, Mitchell]     # as the minute writes them
      for_amendment: [Booth]
      counts: {motion: 6, amendment: 4}     # where the minute states them
      outcome: motion_carried               # | amendment_carried | agreed
      full_names: {Mitchell: Adam Mitchell} # when a council has two of a surname
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterator

from . import Dataset, ImportFailed, Record
from .planning.common import PERSON
from .web import WebImporter

OUTCOMES = ("motion_carried", "amendment_carried", "agreed")
LEVELS = ("committee", "full_council", "local_review_body")


def squash(text: str) -> str:
    """Whitespace as one space, and typographic quotes as plain ones: a PDF's
    line breaks and a transcriber's keyboard are not differences of wording."""
    text = (text.replace("‘", "'").replace("’", "'")
            .replace("“", '"').replace("”", '"').replace("–", "-")
            .replace("—", "-"))
    return " ".join(text.split())


def words(value) -> list[str]:
    """A motion or an amendment as quoted: one passage, or several where the
    minute breaks it (a page footer between two points), joined with an ellipsis."""
    if not value:
        return []
    return [squash(str(v)) for v in (value if isinstance(value, list) else [value])]


def titled_strangers(quote: str, voters: list[str]) -> list[str]:
    """Titled names in the quote that are not a member voting ("Mr A Smith,
    the applicant's agent"): a minute names people who hold no office."""
    out = []
    for m in PERSON.finditer(quote):
        after = quote[m.end() - 1:m.end() + 40]
        if not any(re.match(rf"(?:[A-Z]\.?\s+)*{re.escape(v)}\b", after) for v in voters):
            out.append(quote[m.start():m.end() + 20].strip())
    return out


class CommitteeVotes(WebImporter):
    name = "committee-votes"
    description = ("A council committee's decision on an application and its named "
                   "vote, transcribed from the minute and checked against it (D62)")
    reading = "a minute"

    def load(self, path: str | None, *, store=None, refresh: bool = False
             ) -> list[Dataset]:
        from ..fetch import RECORD, fetch_allowed
        if store is None:
            raise ImportFailed("a committee's vote is recorded against councillors the "
                               "graph holds")
        entries = self.begin(path, store, refresh, shape=list, fetching=False,
                             what="a YAML list of transcribed minutes")
        base = Path(path).parent
        from ..config import graph_schema
        self.schema = graph_schema(store.path)

        def minute_text(entry: dict) -> str:
            if entry.get("text_file"):
                file = Path(entry["text_file"])
                file = file if file.is_absolute() else base / file
                if not file.exists():
                    raise ImportFailed(f"{file} does not exist")
                return file.read_text(encoding="utf-8")
            if not fetch_allowed(self.cfg, RECORD):
                raise ImportFailed("reading a minute needs `fetch: record` (or `on`) in "
                                   "analects.yaml, or its text as `text_file:`")
            # the minute is read, never kept: it names people who hold no office
            got = self.visit.read(str(entry["minute"]), lambda text: [text], keep=None,
                                  raw=False)
            if got is None:
                raise _Unread(self.visit.unread.pop().split(": ", 1)[-1])
            return got[0][0]

        datasets: list[Dataset] = []
        for n, entry in enumerate(entries, 1):
            where = f"entry {n}"
            try:
                data = self._entry(store, entry, where, minute_text)
            except _Unread as exc:
                self.report.setdefault("unread", []).append(f"{where}: {exc}")
                continue
            except _Refused as exc:
                self.report.setdefault("refused", []).append(f"{where}: {exc}")
                continue
            datasets.append(data)
        self.end()
        if not datasets:
            raise ImportFailed("no decision recorded: " + ("; ".join(
                self.report.get("refused", []) + self.report.get("unread", []))
                or "the file lists none"))
        return datasets

    def _entry(self, store, entry: Any, where: str, minute_text) -> Dataset:
        if not isinstance(entry, dict):
            raise _Refused("each entry is a mapping")
        for key in ("minute", "council", "committee", "date", "quote", "outcome"):
            if not entry.get(key):
                raise _Refused(f"`{key}:` is required")
        if entry["outcome"] not in OUTCOMES:
            raise _Refused(f"`outcome:` is one of {', '.join(OUTCOMES)}")
        level = entry.get("decision_level") or "committee"
        if level not in LEVELS:
            raise _Refused(f"`decision_level:` is one of {', '.join(LEVELS)}")
        minute = squash(minute_text(entry))
        quote = squash(str(entry["quote"]))
        if quote not in minute:
            raise _Refused("the quote is not in the minute: copy the passage exactly")
        for key in ("motion", "amendment"):
            if any(part not in quote for part in words(entry.get(key))):
                raise _Refused(f"the {key} is not in the quote")
        voters = {"motion": [str(v) for v in entry.get("for_motion") or []],
                  "amendment": [str(v) for v in entry.get("for_amendment") or []]}
        named = voters["motion"] + voters["amendment"]
        both = sorted(set(voters["motion"]) & set(voters["amendment"]))
        if both or len(set(named)) != len(named):
            raise _Refused(f"{(both or named)[0]} is listed twice: a member votes once")
        for name in named:
            if not re.search(rf"\b{re.escape(name)}\b", quote):
                raise _Refused(f"{name} is not in the quote")
        strangers = titled_strangers(quote, named)
        if strangers:
            raise _Refused(f"the quote names someone who is not voting ({strangers[0]}…): "
                           "quote only the decision and the vote")
        counts = entry.get("counts") or {}
        for side, n in counts.items():
            if side not in voters or isinstance(n, bool) or not str(n).isdigit():
                raise _Refused(f"the count for the {side} must be a whole number ({n!r})")
            # a count the minute states, and, where the names are listed, their number:
            # "item 5" in the quote does not make a count of 5 true
            if voters[side] and int(n) != len(voters[side]):
                raise _Refused(f"the count for the {side} ({n}) is not how many are "
                               f"named for it ({len(voters[side])})")
            if not re.search(rf"\b{int(n)}\b", quote):
                raise _Refused(f"the count for the {side} ({n}) is not in the quote")
        full = {str(k): str(v) for k, v in (entry.get("full_names") or {}).items()}
        council = str(entry["council"])
        people: dict[str, str] = {}
        for name in named:
            people[name] = _councillor(store, self.schema, council, name, full.get(name))
        permit = _permit(store, self.schema, entry.get("application"), council)
        if entry.get("application") and not permit:
            self.report.setdefault("unheld", []).append(
                f"{entry['application']} ({council}) is not held: the vote is recorded, "
                "and not yet linked to it")
        return Dataset(text=quote, url=str(entry["minute"]), source_type="official_record",
                       publisher=council, published_at=str(entry["date"]),
                       meta={"entry": entry, "people": people, "permit": permit,
                             "voters": voters, "level": level})

    def records(self, data: Dataset, limit: int | None = None) -> Iterator[Record]:
        entry, meta = data.meta["entry"], data.meta
        when, committee = str(entry["date"]), str(entry["committee"])
        council = str(entry["council"])
        subject = str(entry.get("application") or entry.get("item") or "")
        fields: dict[str, Any] = {
            "title": f"{committee}, {when}" + (f": {subject}" if subject else ""),
            "date": when, "house": "council"}
        if entry.get("item"):
            fields["item"] = str(entry["item"])
        ops: list[dict] = [
            {"op": "entity", "as": "$vote", "type": "vote", "from": "$event",
             "fields": fields},
            {"op": "entity", "as": "$committee", "type": "organisation", "from": "$event",
             "fields": {"name": f"{committee}, {council}", "type": "committee",
                        "country": "GB"}},
            {"op": "relation", "subject": "$vote", "edge": "held_by",
             "object": "$committee", "from": "$event"},
            {"op": "claim", "entity": "$vote", "property": "result",
             "value": entry["outcome"], "from": "$event"}]
        for key in ("motion", "amendment"):
            if entry.get(key):
                ops.append({"op": "claim", "entity": "$vote", "property": key,
                            "value": " … ".join(words(entry[key])), "from": "$event"})
        for side, n in (entry.get("counts") or {}).items():
            ops.append({"op": "claim", "entity": "$vote", "property": f"for_{side}",
                        "value": str(int(n)), "from": "$event"})
        for side, names in meta["voters"].items():
            for name in names:
                ops.append({"op": "relation", "subject": meta["people"][name],
                            "edge": "cast", "object": "$vote", "from": "$event",
                            "on": when, "attributes": {"decision": side}})
        permit = meta["permit"]
        if permit:
            ops += [{"op": "claim", "entity": permit, "property": "decision_level",
                     "value": meta["level"], "from": "$event",
                     "valid_from": when},
                    {"op": "relation", "subject": permit, "edge": "decided_in",
                     "object": "$vote", "from": "$event"}]
        yield Record(subject=fields["title"], locator=f"{committee}, {when}"
                     + (f", item {entry['item']}" if entry.get("item") else ""),
                     quote=data.text, ops=ops, subject_ref="$vote")

    def finish(self, store, schema, changeset_id: str) -> list[dict]:
        out = [{key: why} for key in ("refused", "unheld")
               for why in self.report.get(key, [])]
        return out + self.unread_report()


IMPORTER = CommitteeVotes()


class _Refused(Exception):
    pass


class _Unread(Exception):
    pass


# ------------------------------------------------------------------ helpers


def _held(store, schema, entity: str, prop: str) -> list[str]:
    """What the graph holds of a person or permit now, the engine's way (D63)."""
    from ..read import held_values
    return [str(v) for v, _ in held_values(store, schema, entity, prop)]


def _councillor(store, schema, council: str, name: str, full: str | None) -> str:
    """The one councillor of this council the minute's name is."""
    from ..identity import canonical
    ids = {canonical(store, r.entity_id) for r in store.query(
        "SELECT c.entity_id FROM claims c JOIN entities e ON e.id = c.entity_id "
        "WHERE e.type='person' AND e.status!='rejected' AND c.property='council' "
        "AND lower(json_extract(c.value, '$.value'))=? AND c.status!='rejected' "
        "AND c.retracted=0", (council.casefold(),))}
    want = (full or name).casefold()
    hits = []
    for pid in sorted(ids):
        # a claim once named this council; the council they sit on now decides it
        if council.casefold() not in (c.casefold() for c in _held(store, schema, pid, "council")):
            continue
        names = [n.casefold() for n in _held(store, schema, pid, "name") + _held(store, schema, pid, "aliases")]
        surnames = [s.casefold() for s in _held(store, schema, pid, "surname")]
        if full and want in names:
            hits.append(pid)
        elif not full and (want in surnames or any(n.split()[-1:] == [want] for n in names)):
            hits.append(pid)
    if not hits:
        raise _Refused(f"no councillor of {council} called {full or name} is held: import "
                       "the council's councillors first (`analects import councillors`)")
    if len(hits) > 1:
        raise _Refused(f"{council} has {len(hits)} councillors called {name}: say which "
                       f"under `full_names: {{{name}: <their full name>}}`")
    return hits[0]


def _permit(store, schema, reference: Any, council: str) -> str | None:
    if not reference:
        return None
    from ..identity import canonical
    rows = store.query(
        "SELECT c.entity_id FROM claims c JOIN entities e ON e.id = c.entity_id "
        "WHERE e.type='permit' AND e.status!='rejected' AND c.property='permit_number' "
        "AND json_extract(c.value, '$.value')=? AND c.status!='rejected'", (str(reference),))
    ids = {canonical(store, r.entity_id) for r in rows}
    if len(ids) > 1:
        ids = {i for i in ids if council.casefold() in
               " ".join(_held(store, schema, i, "authority")).casefold()} or ids
    return sorted(ids)[0] if len(ids) == 1 else None
