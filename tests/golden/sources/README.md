# Captured sources

Raw responses from public UK Parliament APIs, captured on 2026-09-18 (member 3971 for slice 4) and stored
byte-for-byte so golden sessions replay offline. Every quote in a golden session
must appear verbatim in one of these files: the quote check (hard rule 6) runs
against them exactly as it would against a live page.

Real people appear in test data ONLY through captured real sources like these,
never with invented facts or quotes (D29).

| File | Source URL |
| --- | --- |
| `members-api/1467.json` | https://members-api.parliament.uk/api/Members/1467 |
| `members-api/1467-biography.json` | https://members-api.parliament.uk/api/Members/1467/Biography |
| `members-api/4795.json` | https://members-api.parliament.uk/api/Members/4795 |
| `members-api/4795-biography.json` | https://members-api.parliament.uk/api/Members/4795/Biography |
| `members-api/3971.json` | https://members-api.parliament.uk/api/Members/3971 |
| `members-api/3971-biography.json` | https://members-api.parliament.uk/api/Members/3971/Biography |
| `commonsvotes-api/4795-membervoting.json` | https://commonsvotes-api.parliament.uk/data/divisions.json/membervoting?queryParameters.memberId=4795&queryParameters.take=2 |
| `members-api/4030.json` | https://members-api.parliament.uk/api/Members/4030 |
| `members-api/4030-biography.json` | https://members-api.parliament.uk/api/Members/4030/Biography |
| `interests-api/4030-interests.json` | https://interests-api.parliament.uk/api/v1/Interests?MemberId=4030&Take=20 |
| `commonsvotes-api/4030-membervoting.json` | https://commonsvotes-api.parliament.uk/data/divisions.json/membervoting?queryParameters.memberId=4030&queryParameters.take=4 |
| `commonsvotes-api/division-2417.json` | https://commonsvotes-api.parliament.uk/data/division/2417.json |
| `members-api/4998.json` | https://members-api.parliament.uk/api/Members/4998 |
| `members-api/4998-biography.json` | https://members-api.parliament.uk/api/Members/4998/Biography |
| `interests-api/4998-interests.json` | https://interests-api.parliament.uk/api/v1/Interests?MemberId=4998&Take=20 |
| `hansard/data-centres-spoken.json` | https://hansard-api.parliament.uk/search/contributions/Spoken.json?queryParameters.searchTerm="data centres"&queryParameters.house=Commons&queryParameters.take=20 |
| `hansard/4030-spoken.json` | https://hansard-api.parliament.uk/search/contributions/Spoken.json?queryParameters.memberId=4030&queryParameters.take=6 |

The slice-11 files were captured on 2026-09-22. Michael Shanks (4998) is in the
data-centres search as Minister of State for Energy Security and Net Zero,
answering in a debate about NESO — whose connection queue is in `neso/` — so one
person carries the Members API, the register of interests and Hansard at once.
The member-4030 search is there for the opposite reason: every one of Karl
Turner's six contributions is attributed `(in the Chair)`, so the importer skips
all six and has to say why (D38).

The slice-8 files (member 4030) were captured on 2026-09-21. Karl Turner was
chosen because one real record carries all three things slice 8 had to
demonstrate: a party change with dates on both sides, a register entry whose
donor is a company with a Companies House number, and a voting record. Division
2417 is a real division small enough to read — 1 aye, 79 noes — and is the
per-topic counterpart to the per-member file.

Parliamentary information licensed under the Open Parliament Licence v3.0.

## Slice 9 — UK grid and planning

| File | Source URL |
| --- | --- |
| `neso/tec-apatura.json` | https://api.neso.energy/api/3/action/datastore_search?resource_id=17becbab-e3e8-473f-b303-3806f43a6a10&q=Apatura&limit=30 |
| `neso/tec-newarthill.json` | https://api.neso.energy/api/3/action/datastore_search?resource_id=17becbab-e3e8-473f-b303-3806f43a6a10&q=Newarthill&limit=10 |
| `apatura/ravenscraig-the-project.txt` | https://consult.apatura.energy/ravenscraig/the-project |

Captured 2026-09-22. The NESO responses are the Transmission Entry Capacity
register, published under the Open Government Licence v3.0 and needing no key;
they are stored exactly as the API returned them.

`ravenscraig-the-project.txt` is the **rendered text** of the developer's
consultation page, not its HTML: tags stripped, entities unescaped, runs of
whitespace collapsed. That is what an agent passes to `kg check --text-file`,
and it is what every quote in the slice-9 golden is checked against. The page
itself is the developer's own account of its project, so it is stored as a
`management_statement` rather than an official record.

`companies-house/basic-subset.csv` is 67 rows of Companies House's free bulk
product (`BasicCompanyData-2026-09-01`, parts 1, 2, 5 and 6 of 7), published
under the Open Government Licence v3.0 and needing no API key. The full parts are
~70MB each and are not committed; the subset was cut to hold every company named
Apatura, the two holding grid connections at Newarthill, the donor an MP declared
in the slice-8 register, and **twenty companies that share the Apatura group's
registered office and have nothing to do with it**. Those twenty are the point:
the address is a serviced office used by over nine hundred companies, and a
fixture without them would prove the opposite of what the data shows (D37b).

`companies-house-api/*.json` are **invented** responses in the Companies House
API's own shapes (company profile, persons with significant control, officers,
search): invented companies with invented numbers (SC7000xx, 09999990), a
controller registered in Luxembourg, a look-alike with a different controller,
and invented people whose names all begin "Decoy". The API needs a key, and the
point of these files is that no person on them reaches the graph: every test
and golden that reads them asserts "decoy" appears nowhere (D61).

`holyrood/*.json` are **invented** responses in the Scottish Parliament's open
data shapes (members, parties, seats, a year of divisions, the motions and a year
of questions): invented MSPs, an invented motion with an amendment that replaces
its words, and a question answered by an invented minister. Each member carries a
decoy photograph URL and birth date that must never be read (D62).

`mapit/point-firth.json`, `democracy-club/*.json` and
`minutes/firth-planning-2026-03-04.txt` are **invented** too, in MapIt's,
Democracy Club's and a council minute's shapes: an invented council's wards and
councillors (two of one surname), a losing candidate, a by-election in another
council, and a minute that names officers, an agent and an objector ("Decoy…")
alongside the members' votes. Only the members' votes may reach the graph.

`mortenson/abilene-data-center-development.txt` is the rendered text of
<https://www.mortenson.com/projects/abilene-data-center-development>, captured
2026-09-22 **through the slice-12 fetcher itself** (`kg.core.fetch.to_text`), so
the golden replays exactly what a live `--fetch` produces. Epoch cites this page
for OpenAI Stargate Abilene; it is the builder writing about its own work. The
golden replays it rather than fetching, because a session that made a live
request would not be a golden (D26) — the live path is exercised in the
end-to-end sweep instead.

`epoch/` holds a seven-site subset of Epoch AI's AI Data Centers dataset (CC-BY),
captured on 2026-09-21 — see [epoch/README.md](epoch/README.md) for the files,
why those seven, and the citation.

`england/` and `wales/` (slice 38, D64) are real public records captured on
2026-09-30, reduced to the rows each reader reads, with **invented** decoys
("Decoy…") wherever a real page names a person — agents, case officers, an
applicant who is a person, an objector, an appellant, PlanIt's `other_fields` —
so a test can prove none is ever read:
- `redcar-wilton.html`, `vowh-didcot.html` and `wales/bridgend-waterton.html`:
  Atrium registers in their three skins (the neighbours row and the objection
  document are invented);
- `thurrock-arena-*.html`: an English Idox application, tab by tab (the
  applicant, agent, officer and objector are invented);
- `hillingdon-hayes.html`: Ocella; `slough-53241.json`: Agile's record, only its
  read keys plus invented agent, officer and applicant fields;
- `acp-3366043.html`: the Planning Inspectorate's Appeals Casework Portal;
- `nsip-register.csv` (the register's row for EN0110030) and
  `nsip-EN0110030.html`: the national infrastructure register (Open Government
  Licence);
- `wales/pedw-CAS-05134-C8C9N9.html`: PEDW's case page, its data cut down, with
  an invented appellant name;
- `planit-*.json`: PlanIt's records for five applications, a trimmed list of
  authorities, and two pages of its search for "data centre" — real hits, the
  listing cut to eleven. PlanIt publishes no data licence, so each record keeps
  only the fields its reader reads, beside the invented `other_fields` (D71).

The new appeals service's case page used in `tests/unit/test_planning.py` is
**invented** in the service's shape: no data-centre case was on it.
