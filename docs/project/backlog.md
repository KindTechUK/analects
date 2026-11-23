# Backlog

Open gaps found while building, grouped by the part of the system they belong to.
Each keeps the words it was found with and the slice that found it. Resolved rows
are not kept here: the full table as it stood at slice 19, struck-through rows
included, is at the end of [`docs/project/history.md`](history.md).

A gap is closed by the slice that fixes it, which strikes it here and says how.
Most rows wait for **evidence**, a second real case, before anything is built.
The work on contributors (the declared actor, export, hosting) is not listed here;
it is the roadmap in [`docs/project/roadmap.md`](roadmap.md).

## Engine: claims, time and scoring

| Found in | Gap | Next |
| --- | --- | --- |
| us-scope | ~~`quote_locates` returns `(True, 0)` for a quote that is not in the text at all, because it judges distinctiveness and leaves presence to `verify_quote`. An agent pre-checking with it alone passed "purchasing 10 modular units" against a release that says "ten", and only the write caught it~~ | closed by slice 39: an absent quote locates nothing (`(False, 0)`) |
| slice 15 | The rule cannot tell whether a quote SUPPORTS the value, only that it locates a passage. "in coordination with AEP" cited for `it_power_mw` passes, and no substring check can catch it | wants the reviewer, or a model, not the engine |
| slice 15 | `DISTINCTIVE_CHARS` and `DISTINCTIVE_OCCURRENCES` are engine constants. A JSON API and a press release are different enough that a pack might reasonably tune them, as `CROWDED` might be (slice 13) | one constant becoming two pack fields wants more than two examples |

## Time and identity

| Found in | Gap | Next |
| --- | --- | --- |
| slice 29 | Only a status with a declared machine can tell an undated stage a source recounts from its present tense. Another property, restated undated by the source that dates its successor ("was commons, now lords from January"), still counts as current evidence | a stage order for other properties, if a second case shows one |
| slice 29 | A separator is read from the query's name only when the query gives none and the graph already holds that place as some entity's value. A new site in a new county, named by its county, still relies on the agent passing `-f county=` | say it in the skill (done); a place list, if agents keep leaving it out |
| slice 29 | An ending closes a value on one source's word, however weak, exactly as a retraction withdraws one (D8): a single local report ending a party membership stated by the party is taken at its word | make endings and retractions qualify like a new value (D6a), shown as unverified until they do, if a wrong one turns up |
| slice 29 | A candidate that `looks_like` an earlier one is pointed out, not refused; a researcher who ignores it records the same thing twice | refuse at `analects sweep record`, if duplicates keep arriving |

## Paths

| Found in | Gap | Next |
| --- | --- | --- |
| slice 13 | An edge that has ENDED is invisible to `analects path` unless you already know roughly when it held: `--as-of` needs a date, and there is no "were these two ever connected" mode. Karl Turner's eight former shadow posts are found only by guessing 2015 | wants a mode that walks expired edges and marks each with the range it held |
| slice 13 | The walk expands every node through `relation_state`, which is correct and not cheap: a hub costs one full relation read per visit. Fine at 170 entities, unmeasured at a hundred thousand. `--max-visits` stops it hanging and says so, which is a guard rather than an answer | wants the `current_edges` projection the plan once named, on evidence of a slow query |
| slice 13 | `CROWDED = 12` is a constant in the code, not a pack declaration. A committee of twelve and an operator with twelve sites are not the same kind of crowd, and the pack knows which is which | — |

## Resolver and identity

| Found in | Gap | Next |
| --- | --- | --- |
| us-scope | A company's link to a site that Epoch states only in the site's NAME ("Crusoe Abilene Expansion") becomes no edge, so `analects brief Crusoe` missed a Crusoe campus until a primary source supplied it. Correct not to infer; worth saying | a `analects find`-style hint ("named after an organisation it has no edge to") would surface it |

## Packs

| Found in | Gap | Next |
| --- | --- | --- |
| slice 5 | Epoch's `Project` column ("Project Rainier", "Microsoft AI WAN") names a programme spanning several sites; the pack has no type for it, so it is dropped | — |
| slice 8 | The Members API's `committeeMemberships` does not say whether a committee is a select committee or a public bill committee, so both land as `organisation type=committee` — an MP's record gains entities named "Pet Abduction Bill" beside "Justice Committee". The source's own name is kept rather than one we invent; telling them apart needs the Committees API | — |
| slice 9 | ~~The pack has nothing for water, though UK coverage of data centres is substantially about water. Not added, because no captured source states a figure and unexercised pack surface is what this build avoids~~ | closed: slice 33 quotes `water_use` from the developers' own documents (D58) |
| us-scope | `it_power_mw` is not period-scoped, so "Phase 1: 8 MW, expandable to 25 MW" can only be a dated projection. A press release's headline "900 MW site" is often the power plant, not the IT load, and nothing in the pack says which property a headline campus figure belongs in | a pack resolution note first, a property change only on more cases |
| slice 18 | A coverage qualifier ("contracted hyperscale campuses") is compared with members by a person, not by the engine: members carry no tag saying which kind they are | wants a pack property, on more than one case |
| slice 40 | ~~`analects schema test` still prints "(resolution assertions run from slice 4)", and its docstring says the same, so the generated `docs/reference/cli.md` does too (`src/analects/cli/main.py`)~~ | closed by D71: it says it checks a fixture's fields, and that the test suite runs the verdicts |

## Importers and sources

| Found in | Gap | Next |
| --- | --- | --- |
| slice 32 | ~~`scottish-planning` reads Idox Public Access portals and the DPEA (D57); a council on another product (a few Scottish councils, and much of England) has no reader, and an application is found by URL, not by searching a council for "data centre"~~ | closed by slice 38: `planning` reads Idox, Atrium, Agile and Ocella, and PlanIt's search finds applications as candidates (D64); what it leaves is below |
| slice 32 | ~~Two Scottish portals do not read like the rest: East Lothian's summary page returns no table, and Highland's portal does not name its council, so a Highland site gets no quoted council and no derived region~~ | closed by slice 40: Highland's WAM skin names its council in its header, and East Lothian's heading gives the reference and proposal; a site with no quoted council gets the one its point lies in (D66) |
| slice 32 | ~~The recorder lists each site's application URLs by hand from the report; there is no Idox search step, though the research run found the portals' simple search scriptable (POST with a token)~~ | closed by slice 38: PlanIt's search, across every product, records applications as candidates (D64) |
| slice 32 | A portal's comments count can understate the objections a council reports, where representations arrived by email (Edinburgh's page counted 3 comments on the South Gyle application, which the council refused) | say so beside the count; a council's committee report states the full figure (slice 33 reads it) (**slice 40**) |
| slice 33 | The site cannot yet set a site's megawatts against Scotland's peak demand: that figure is not held with a source | record the peak (NESO or the Scottish Government) as a cited value, then show the comparison |
| slice 33 | A consultee's response is sometimes a Word document (SEPA's on Larbert), and fetch reads HTML, text and PDF only | read `.docx` text, if the consultees' words are needed |
| slice 33 | A site is placed once and never moved (D58). If an earlier application turns up after the site is placed, the pin stays at the later one's point | show the other points on the site page, if a pin is visibly wrong |
| slice 33 | A council document opens only in the session that listed it. The lead names the tab, and the report check opens it first; a document cited with no lead behind it still returns 404 | cite the documents tab beside the document, or read it by hand |
| slice 33 | PlanIt publishes no data licence. Its points are kept as facts about where an application is, cited to PlanIt, never its text. The test captures keep only the fields the reader reads (D71) | ask PlanIt, before the site is published widely |
| slice 33 | ~~The DPEA's case pages carry no grid reference, so an appeal is placed only through its council application~~ | closed: none needed while every case follows an application (its own Next) |
| slice 33 | A kept-local row still sits in this graph: the email title Fife listed (D58) is held back from every dataset, and remains in the local graph and its read log | a way to redact a row's text in place, with a reason, if a person's name ever needs to leave the graph itself |
| slice 34 | Recall against an outside list counts what we checked and found, not whether the list is right: the BBC's map puts two sites at one point and one site at another's coordinates, and nothing records a list's own errors | a disposition for "the list is wrong here", if lists are compared often enough to want it |
| D57b | `decisions_due` lists only the statuses it names, so an undecided application whose portal status no word maps ("Comments", "Consultation Approved") is not in it, though `open_for_comment` shows it while its deadline lasts | map each word once its meaning is clear from a decided case; or list an unknown status under its own heading |
| slice 38 | Arcus (Salesforce) registers have no reader: 15 English and 3 Welsh councils, among them Wiltshire, Manchester, Salford, Rochdale, Milton Keynes, Epping Forest and Powys. Their pages are drawn in the browser, and the import says so | a reader through the site's public data calls, if they are stable and polite; by hand until then (**slice 40**) |
| slice 38 | ~~Tascomi (19 English councils), NEC (EnterpriseStore and Planning Explorer: Hounslow, Hammersmith and Fulham) and Acolnet (Central Bedfordshire) have no reader either~~ | partly closed by slice 40: no data-centre application PlanIt found is on Tascomi, so no reader was built; North Lincolnshire's own portal is read; NEC refuses any reader that is not a named browser, and Acolnet's hits are conditions of one outline |
| slice 38 | PlanIt's search is read whole and filtered after: a hit whose description does not say "data centre" is dropped, and a search's hits are kinds PlanIt names coarsely ("Conditions" includes s73 variations) | a narrower search by authority and size, if the whole listing grows past a few pages |
| slice 38 | The new appeals service had no data-centre case when its reader was built: the reader follows the service's public code and an invented page in its shape | capture the first real data-centre case on it, and replace the invented test page |
| slice 38 | A section 35 direction (a PDF on GOV.UK) is not read: a data centre in the national regime is found on the register, and its direction is recorded by research | read the directions list, if more than a handful of data centres are directed in |
| slice 38 | Wales's Significant Infrastructure Projects (Infrastructure (Wales) Act 2024, from 15 December 2025) are read only as PEDW shows them; the Global Centre of Rail Excellence is registered as a Development of National Significance that will be submitted as one | read the SIP register when it exists |
| slice 38 | England's and Wales's representatives are not read: MPs (a Westminster seat code), councillors elected in different years across English councils, and the Senedd | slice 39 (**slice 41**) |
| slice 34 | Candidates from one list that are the same thing (a site listed twice under two names) are flagged by `_looks_like` and settled by hand as duplicates | settle them in the recorder's results with `same_as` when the researcher says so |
| slice 10 | ~~Ownership is still not in the graph. The bulk product carries no parent, so "is SPV GPC 3 Ltd an Apatura company" rests on a naming convention and cannot be closed. The PSC snapshot would settle it, at 2.3GB across 32 parts~~ | closed by slice 36: the Companies House API's control records give each company's chain of controlling companies (D61) |
| slice 10 | ~~The register is a monthly snapshot with no way to ask what it said last month, so a company renamed or dissolved between imports reads as current until the next one lands~~ | closed for the scopes: slice 36 reads the live API (D61) |
| slice 11 | Hansard's written statements, written answers and corrections are separate arrays on the same response and are not imported: only spoken contributions are. A written answer is a statement too | — |
| slice 8 | A division's `NoVoteRecorded` list is not stored: the House recording no vote is the absence of a record, not a decision. So "did this MP abstain or were they absent" has no answer, and a pairing arrangement is invisible | wants a source that states the reason |
| slice 12 | ~~The `unread_source` note is one per site, not one per document, so reading one of three cited documents cannot partially close it~~ | closed: per-document notes were judged noise for no gain (its own Next) |
| slice 12 | ~~Many of Epoch's citations cannot be fetched at all: Google Drive PDFs, x.com posts, paywalled WSJ and Bloomberg. `--fetch` helps with the builder pages and the regulator filings and not with the rest~~ | closed: slice 33 reads PDFs (D58); what remains is the slice 31 proxy row |
| us-scope | ~~Trade press that refuses automated reads (DCD: every article came back as a bot wall) cannot be quoted, so one campus's 1.4 GW (trade press) against 1.0 GW (its utility partner) could not be stored as the contest it is~~ | closed: the same as the slice 31 Cloudflare row, kept there |
| slice 18 | Channels are instructions, not code: a sweep of `tdlr` or `tax-abatements` is done by hand or by an agent. The registers with a stable API (ERCOT's queue, TDLR's JSON search) would make good importers | TDLR throttles; import only on evidence of a routine that needs it |
| slice 40 | MapIt has no national-park areas, so a point inside Loch Lomond and The Trossachs or the Cairngorms would be given its council as a derived `planning_authority`, where the park decides | a park's boundary from its own published data, if a site there turns up |
| slice 40 | A council's list ends a predecessor `ended_by` the latest by-election in the ward, which is an upper bound where a ward has had two (Kintyre and the Islands: 2022 and 2024) | a by-election's own notice, which names the vacancy it fills |
| slice 40 | A councillor missing from a council's list with no by-election since (a vacancy, or a resignation not yet filled) stays held as sitting; South Kintyre's 2023 winner is one | read the vacancy from the council's notice of election |
| slice 40 | Only councils on ModernGov have an open list read here. No ModernGov list was found for Fife, North and South Lanarkshire, Falkirk, Highland, West Lothian, East Ayrshire, East Dunbartonshire, North Ayrshire, Inverclyde or Stirling (several are on CMIS), so their by-elections still end no one | find each council's list, and a reader per product, as for planning portals |
| slice 40 | No US site has a point: Epoch's export carries an address and no coordinates, and an address is never turned into a point (D58), so the US map is empty | a permit's own coordinates (TCEQ air permits, county records) |
| slice 40 | A site whose only status is a projection ("expected: construction") shows no status on a page or in `sites.csv` | say the expected status where no current one is held |

## Captures and the archive

| Found in | Gap | Next |
| --- | --- | --- |
| slice 14 | ~~Databases written before slice 14 can hold events whose quote is in no capture, and nothing repairs them: `analects audit` names them and the only fix is to re-capture the source by hand or retract what rests on them~~ | closed: only databases from before slice 14 can hold one; `analects audit` names them |
| slice 14 | A capture is stored whole, so a source read ten times with small edits keeps ten near-identical copies. Compressed and small at this scale; unmeasured on a long-watched page | wants a diff-based capture, on evidence of a large database |

## Sweeps

| Found in | Gap | Next |
| --- | --- | --- |
| slice 19 | A playbook is prose and goes stale; nothing checks that a trap is still true, or that an endpoint still exists | a run now adds what it learns as a lesson on the channel (D55); nothing retires a lesson that stops being true, except editing it by hand |
| slice 19 | `from-pack` adds and replaces templates but never removes a channel a pack has dropped (a renamed `ercot-large-load` lingered until removed by hand) | — |

## Reading and review

| Found in | Gap | Next |
| --- | --- | --- |
| us-scope | `analects review`'s one-line summary of a new entity shows a projected status (`status=energised`, valid from 2028) as if it were the field's value | — |
| slice 11 | A `statement` is named by the words that were said, so every list of statements needs truncating to be readable. A short generated label — speaker, date, debate — would read better than a cut-off sentence, but would be ours rather than the record's | — |
| slice 40 | ~~`analects help --agent` omits options the commands accept: `--report`, `--scope`, `--out` and `--fetch` on `analects check`, and `--site` and `--scope` on `analects views export`. The drift test compares command names, not options, so it does not notice~~ | closed by D71: each command's options are read from the CLI |

## Contributors

| Found in | Gap | Next |
| --- | --- | --- |
| slice 23 | Roles are read from the current `contributors.yaml`, so promoting a researcher makes their past merges count on the next rebuild | deliberate (D47h); revisit if a dataset ever needs roles as of a date |
| slice 24 | A scope file is not signed; like `contributors.yaml`, it relies on the host letting only maintainers merge. A dataset hosted where anyone can merge would need scope changes signed like bundles | revisit with public contribution |
| slice 24 | "Staged against an older head" is shown per changeset in `analects review`, not in the brief's pending line for the entity | add it to the brief if a reviewer misses it there |
| slice 40 | A dataset carries whole changesets, and `analects bundle export` takes all of them: there is no export of one scope. The graph's changesets span products (Epoch's import holds every country's sites; an organisation one product names is created in another's changeset), so a dataset per product needs a scope's changesets and every changeset they depend on. A whole-graph dataset rebuilds to the same entities and claims, less the rows kept local | `analects bundle export --scope`, choosing a scope's changesets and their dependencies, when the products are launched as separate datasets |
| slice 40 | `analects dataset init` writes `dataset:` into the personal analects.yaml (D47k), so a trial dataset made beside the real graph claims it | make a trial with `ANALECTS_CONFIG` pointing elsewhere; or `--no-adopt` |
| slice 40 | ~~`OWNER/analects` is still a placeholder in the install docs, `mkdocs.yml` and `CODE_SOURCE` in `src/analects/core/bundles.py`, so `analects dataset init` writes that URL into a dataset's CI unless `ANALECTS_SOURCE` is set~~ | closed by D71: every one is `KindTechUK/analects` |
| D70 | The install docs and `CODE_SOURCE` install from git, though `analects` is now on PyPI (a 0.0.1 placeholder until the first release) | point them at `uv tool install analects` once a real version is published |

## Research runs

| Found in | Gap | Next |
| --- | --- | --- |
| slice 37 | A committee's membership is not recorded: who sat on the committee and did not vote, or left before the vote, is not in the graph, only who voted | ModernGov's `GetMeeting` lists attendees for some councils; a minute's "Present:" line for the rest |
| slice 37 | ~~Democracy Club says who was elected, not who sits now. A by-election does not say whose seat it filled, so the councillor it replaced is still held as elected in 2022; the importer reports each by-election for a person to check~~ | closed by slice 40: a ModernGov council's list ends the predecessor's spell where a by-election has filled the ward (D66); open for Edinburgh, Aberdeenshire, Scottish Borders and Argyll and Bute, not for Dumfries and Galloway's lookalike host |
| slice 37 | A minute is transcribed by a person or an agent; Analects checks it, but finding the meeting and the minute is by hand, and some `*.moderngov.co.uk` hosts refuse scripted readers (a minute is then passed as `text_file`) | ModernGov's `GetMeetings` and `GetMeeting` give a committee's meetings and papers where it is open |
| slice 37 | Holyrood's Official Report (what each MSP said in a debate) is not read: only votes, questions and motions | `orsplenarymeeting?year=` has every speech, 77 MB a year; read it for a debate when a vote needs its reasons |
| slice 37 | A site with no point has no ward, constituency or region, so nobody is shown as representing it: 26 of the Scottish sites had none at the first run | place them first (their applications' PlanIt points, or a grid reference in their documents) (**slice 40**) |
| slice 37 | ~~A councillor's surname is not stored, so every councillor is flagged "required property not stored: surname": Democracy Club gives a display name, and Analects splits a name only where the source says how (D31i). `committee-votes` matches a minute's surname against the last word of the held name~~ | closed by slice 40: a surname is expected of an MP, a peer or an MSP, not of a councillor (D66) |
| slice 38 | ~~A councillor who is also an MSP shows `house` as contested: `person.house` holds one value, and they hold seats in both (15 such people after the councillor questions were settled)~~ | closed by slice 40: `house` is a set, dated to each seat spell (D66) |
| slice 37 | ~~MapIt also names each point's Westminster constituency; it is not read, so MPs are not linked to sites~~ | closed by slice 40: `westminster_constituency`; MPs join once their seat codes are held (slice 41) |
| slice 37 | ~~D57's open questions still say "politics is slice 35"; an accepted ADR is not rewritten, and politics was built in slice 37 (D62)~~ | closed: the index and the roadmap say where politics went (its own Next) |
| slice 36 | A chain ends at a controller registered outside the UK (a Luxembourg S.à r.l., a US LLC): the report says where, and nothing reads that register | a reader per foreign register, when a chain needs one |
| slice 36 | A name matches a company only exactly; a portal's spelling that differs ("Ltd" dropped, a typo) is kept as a lead for a person to add by number | a looser match only with a second signal (the registered office never counts, D37b) |
| slice 36 | Directors are counted, not followed: a director's other appointments (`/officers/{id}/appointments`) would show a person's other companies, which is a profile of a person | only for a corporate director, if a chain needs it |
| slice 35 | EcoLogits counts only output tokens, and analects' own input term rests on estimates from price ratios (Couch, Hausfather), not measurements: the range is about ten times wide | retire analects' term when EcoLogits counts input (its issue #183), and offer it the token mix of real agent runs |
| slice 35 | A Claude Code log writes a response's usage before the response finishes, so its output count is a first figure for most responses; the reader estimates those from the text written (4 characters a token) and marks the run `estimated`. Reasoning the log does not keep is not counted | read Claude Code's own usage export or OpenTelemetry metrics, if they give final counts |
| slice 35 | Some tools run a small model over every page they fetch (Claude Code's WebFetch), and its tokens are in no log the reader sees | disclose it when a tool reports it |
| slice 35 | This machine's own computing is not counted: reading council pages, running Analects | CodeCarbon (MIT) could measure an importer that runs for hours, if that ever matters |
| slice 35 | Readers exist for Claude Code, Gemini CLI telemetry and saved API responses; Codex CLI, claude.ai and ChatGPT exports have none, so those runs are disclosed by hand, often as `unknown` | a reader each, when a contributor uses one |
| slice 35 | The Gemini CLI reader is tested against the documented `api_response` attribute names, not a real telemetry file | check it on a real file when a contributor runs Gemini CLI |
| slice 31 | Every URL a report cites is now accounted for (D56), but a fact the report states with no URL cannot be: only the recorder, reading the report, sees it | `analects check --extract`, if unattended runs need it |
| slice 31 | A run that shows a value we hold as unverified is wrong ("Mortenson is the power contractor, not the developer") has no way to say so in its results: the gap comes back every run until a person rejects the claim or dismisses the finding | a `dismiss` key in the results, staged for a person like any decision |
| slice 31 | analects' own fetch cannot read a page behind a Cloudflare check (DCD, Airdrie City View, Globes), which a researcher reads through a text proxy; `check --report` lists such a page as not read, and the recorder must pass the proxy's text as `text_file` | fetching through a configured proxy, if a person decides a proxy's copy is the page (D39b) |
| slice 31 | `looks_like` fires on candidates that share a developer and a naming pattern ("Example Alpha (lease)" and "Example Beta (lease)", invented here) | ignore the words a scope's candidates all share, if it keeps misfiring |
| slice 30 | `unreachable` holds a gap back for `retry_days`, like `nothing_newer`, though only one page was unreadable, not the whole search | hold an unreachable gap back for less, if a second source for it is being missed |
| slice 30 | A task's question is written for a thing ("What is its constituency?"), which reads oddly for a person | word it by type, when a pack of people is swept this way often |

## Gaps

| Found in | Gap | Next |
| --- | --- | --- |
| slice 25 | No trend: a report is a snapshot, so "the county gap grew by six this week" cannot be said | store a count per rule per run when a scope is swept (Deequ keeps metrics over time) |
| slice 25 | Rules are per type, not per scope: a scope that needs a county for every status (one developer's full pipeline) cannot tighten them | per-scope overrides, on evidence that a scope needs one |
| slice 25 | A dismissal lapses on any merged claim about the entity, even one unrelated to the gap (a new locality brings back a dismissed range finding) | lapse on claims about the finding's property, if the returns prove noisy |
| slice 25 | `verify.thin_sourcing` dominates reports over imported sets (94 of 105 sites rest on one aggregator) | it is severity 1 and sorts last; revisit if it hides real findings |

## Refresh and the review queue

| Found in | Gap | Next |
| --- | --- | --- |
| slice 26 | A newer figure from the same publisher, undated, contests the older one instead of replacing it (Cedar 400 MW, then 1.2 GW): neither says when it began, so nothing closes the older value (D13d) | let a publisher's own later statement close its earlier one, on evidence that it is common |
| slice 26 | A revert cannot itself be reverted: to restore reverted work, it is staged again | build it when a revert turns out to be wrong |
| slice 26 | The support rules read English: `value_phrases` and month names. A Welsh or French source is unclear to the rules and goes to the checker | per-language phrases in the pack, when a pack needs them |
| slice 26 | An edit in the queue changes the value or `valid_from`, not the kind or period; a forecast written as a fact is rejected and restated by hand | add them if reviewers reach for them |
| slice 40 | ~~`politics_s28_hosted` has failed since 2026-10-25: `src/analects/core/refresh.py` falls back on `date.today()`, not the session's pinned `ANALECTS_NOW`, so its 30-day `retry_days` hold-back lapsed with the real date. Any golden that crosses a window this way will expire the same way~~ | closed: every fallback reads `clock_date()` (D26g) |

## Asking questions

| Found in | Gap | Next |
| --- | --- | --- |
| slice 27 | The current-values table is rebuilt whole when anything changes (0.3 s for 105 sites) | rebuild only the entities a decision touched, once a graph is large enough to notice |
| slice 27 | The table is "now": `analects sql` cannot ask what was true on a past date. `analects query --as-of` can, live | a dated table, if SQL over history is needed |
| slice 27 | Cluster reports, and storing rankings as labelled inference, are not built (D50c) | build them when a question needs a ranking kept |
| slice 27 | Saved queries do not travel; a shared question has to be put in a pack | share them as dataset files, like scopes (D47l), if people start copying them by hand |

## The hosted peer

| Found in | Gap | Next |
| --- | --- | --- |
| slice 28 | Where to run it is not chosen: no production host, domain, TLS or backups of the peer's graph and sign-in state | choose once it has been used from claude.ai for a while |
| slice 28 | A decision on someone else's work reaches the dataset in a second pull request, which must merge after theirs; nothing enforces the order | have `publish` open it as a draft that names the pull request it follows |
| slice 28 | A lease names the signed-in client, not the conversation: two claude.ai chats of one person share a client | carry the MCP session id, if two chats of one person ever collide |
| slice 28 | The peer polls the dataset every few minutes; a merge is not seen at once | a webhook from the dataset repository |
| slice 28 | No rate limits, and no per-person settings beyond the dataset's | when more than a small trusted team uses it (D47 does not plan public contribution) |

## Extras, as needed

Carried from the old slice 17 stub: the Persons with Significant Control snapshot
(2.3 GB; slice 36 reads the same records through the API instead); embeddings (`sqlite-vec`)
as resolver layer 4; `analects check --extract`; entity split. Each waits for a
session that needs it.
