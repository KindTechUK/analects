---
name: analects
description: Persist entity research into the user's Analects research record (formerly kg). Use when setting up a new graph, and at the start and end of any session that researches, tracks, or updates named entities (data centers, companies, politicians, permits, votes). Triggers: "what's the state of X", "track X", "update the graph", "check this against what we know", daily briefs, deep research on a named entity, sweeps across a field or watchlist, spreadsheet work on entities.
---

# Analects — the research memory skill

The graph is the user's persistent memory for entity research. Every session
starts by reading it and ends by leaving it better than it was found. Nothing you
write lands on the main graph directly: all writes are staged into a changeset and
merged under the user's write policy.

Two surfaces, one contract. In Claude Code use the CLI (`analects ...`); in claude.ai
use the four MCP tools `read`, `check`, `write`, `review`, each with an `op`
argument. Commands below are shown as CLI; the MCP equivalent is `tool(op=...)`
with the same arguments. `analects help --agent` prints the live command surface as
JSON — trust it over this file if they ever disagree.

> **Slice status: 40.** Every command below exists. `analects help --agent` is the live
> surface; this file is updated in the slice that adds each command (D28).
> See `docs/project/roadmap.md`.

**Setting up** a new graph, or tracking something no shipped pack covers: read
[`SETUP.md`](SETUP.md) and walk the person through it before anything below.

## The loop (always, in this order)

```
brief/query  →  research with sources in hand  →  find again per mention
  →  diff against stored claims  →  stage events + claims  →  update compiled truth
  →  defer what you cannot place  →  report what you staged
```

### 1. Start: read before anything else

**Deep task (one entity named):**
- `analects brief <entity>` for each entity the task names. Compact by default:
  compiled truth, Verify, contested, stale, rumours, deferred, open questions,
  pending. Add `--full` only when you need every current value and the timeline.

**Wide task (a field, a set, "all the X sites", a daily sweep):**
- `analects query --type <type> --where "region=TX" --where "status in [construction]"`
  or `analects brief --set <watchlist>`, then work down the **worklist** it prints —
  entities are ranked by what needs attention.
- Narrow a sweep to what it is about: `analects brief --set X --props status,it_power_mw`.
- **"Have we got all of them?"** is a different question from "what do we know
  about them". It needs a *scope*, and a sweep — see **Sweeping a population**.

Either way: if the task names something you cannot resolve, `analects find "<text>"
--type <type>`. Never assume an entity is absent because you don't know it. Read
the pack's `resolution_notes` (`analects schema show <type>`) before creating anything.

### 2. Research with the graph's gaps in view

- The brief tells you what is **unverified**, contested, stale, rumoured or
  deferred. Research those first; do not re-verify claims that are current and
  uncontested unless the task asks.
- Keep the source open while you work. You need a locator (page, paragraph,
  timestamp, satellite date) **and** an exact quote for every value you store.
- **Much of the graph arrives from bulk imports**, where every value rests on one
  aggregator and nothing corroborates it. The brief says that once, as
  *"N properties rest on epoch.ai alone"*, rather than once per property — it is
  one fact about the entity. Do not treat it as N tasks, and do not spend a
  session corroborating a site's country. Go after what a second source would
  actually change: capacity, status, owner, dates.
- In a **sweep**, anything listed under *"true of the whole set"* is a property of
  the import, not a reason to look at any one entity. The worklist below it holds
  what actually differs.

### 3. Resolve every mention before writing

- `analects find` returns ranked candidates with the layer that matched
  (`external_id`, `alias`, `fuzzy`, `embedding`).
- External-id or alias match: use it.
- `ambiguous` (several alias matches) or a fuzzy `propose`: put the candidates to
  the user with your reasoning and let them confirm. Never silently pick one.
- No candidate above threshold: you may `add entity`. **Creating an entity runs
  the resolver itself**: if it finds a match or a proposal, the creation is
  refused unless you name that candidate in `--rejected-candidates` — meaning you
  have looked at it and this is a different entity. Near misses need not be named.
  Naming one records the decision (a not-same), so it is not asked again (D53).
- A candidate in another town or county is shown as a near miss, never proposed,
  and says so (`locality differs: …`). Pass `-f locality=` / `-f county=` when the
  source gives them: they are what tells one developer's sites apart.
- A find result may also list a **deferred item** that mentions the name: a fact
  parked earlier because it had no entity. Resolve it into what you create.
- `vetoed` candidates were ruled out by a discriminator (different country,
  different member id, different given name) however alike the names — do not
  override that by creating a merge.
- The pack may warn that a creation is thin (no operator, no external id). Treat
  that warning seriously: if the mention is vague, `analects defer` instead.

### 4. Diff, don't restate

Compare each fact you found with the entity's current claims (`analects get <entity>`):

| Situation | Action |
| --- | --- |
| Same value, same source and locator already stored | nothing — the engine reuses the event |
| Same value, new independent source | `add event` + `add claim` with the same value; this is corroboration and raises confidence |
| Different value (even slightly: 96 vs 100 MW) | `add event` + `add claim`; the property becomes contested. Never edit or delete the old claim |
| Status transition (construction → operational) | `add claim status=<new>` with `--valid-from` and the event that shows it |
| Future value (guidance, projected capacity, expected delivery) | `add claim ... --kind projection` |
| Anonymous sourcing ("people familiar", "reportedly", a leak) | `add claim ... --kind rumoured` — it will never promote to current on its own |
| A value you derived (MW from chiller counts) | `add claim ... --kind derived --method <name> --from <events>` |
| The source withdrew a value, with no replacement | `add claim <prop>=<old value> --retract --from <event>` |
| A value that STOPPED being true (left the project, a permit lapsed) | `add claim <prop>=<value> --ended-on D` or, when the source gives only an upper bound ("months before June"), `--ended-by D`. Same for `add relation`. Not `--retract`: that says the source withdrew it |
| A source recounts an earlier stage ("announced last July, now under construction") | give the earlier stage its date (`--valid-from 2025-07`) when the source does; undated, it is read as history, not as the current stage |
| A value that turned out to be the wrong entity's | flag it for the user; entity merges and splits are theirs to confirm |

A newer value does **not** automatically become current. It must clear the
confidence threshold or have two independent sources; otherwise it is kept as an
**unverified update** and shown in the brief's Verify section. This is deliberate
— much current news is AI-generated. When you see an unverified update, look for
a second, independent source rather than restating the first.

### 5. Evidence rules (non-negotiable)

- Every claim cites an event; every event has
  `--source URL --type <source_type> --locator <where> --quote "<exact words>"`.
- **Pass the page text you read** with `--text` or `--text-file`. The engine
  checks the quote against it and **refuses the event if the quote is not there**.
  Without text, the claim is stored with a reduced score and flagged for
  verification. Only use `--fetch` when the user's policy allows it and you have
  not read the page.
- That means you need the page's **own words**, not a summary of them. A tool that
  answers a question *about* a page gives you its own prose; a quote taken from
  that is your words, not the source's, and is exactly what the check exists to
  catch. Fetch the page itself, save it, and pass the file. If you cannot get the
  text, either store the claim unverified and say so, or `analects defer --reason
  unsourced` — never pass a quote you have not seen in the source.
- "S-1 filing" is not a source. "S-1, p.76, quote" is. A tweet is
  `--type management_statement` if from the company or an executive, otherwise
  `reporting`.
- Aggregators (Epoch, FracTracker, TheyWorkForYou, Wikidata) are stored with
  `--type aggregator`. If they cite a primary document you can fetch, store the
  primary as its own event and cite both.
- If you are confident of a fact but cannot quote it, do not store a claim.
  `analects defer "<fact>" --reason unsourced` and move on.
- **The quote has to point at one passage.** A quote shorter than 25 characters
  that appears more than twice in the source is refused: "the", "MW", "1 GW" and
  "data centre" are in the document, and quoting them proves nothing, because the
  check that passed could have passed against any document. Quote the span that
  actually states the value. A short quote is fine when it is distinctive —
  "421 MW" appearing once is good evidence.
- **Pass the whole text you read, every time — not a trimmed excerpt.** Each text
  you supply for a URL is archived as a *capture* of it, and the event is bound to
  the capture its quote was checked against (D41). Two readings of one page are
  both kept, so a page that changed is visible rather than silently overwritten.
  `analects audit` re-checks every stored quote against the archive and reports any the
  archive can no longer produce.
- Never write your own synthesis as a claim. Synthesis goes in compiled truth.
- Money keeps its currency and is never converted. A cross-currency comparison is
  a `derived` claim with `--method fx_convert` and a dated rate, or a defer.

### 6. Update compiled truth

`analects truth <entity> --set "<2–6 sentences>"`: what the entity is, what changed this
session, what is contested or unknown. Write it as an analyst's current view, not
a restatement of claims. It is labelled inference on read and is never evidence.

### 7. Park what you cannot place

- `analects defer "<text>" --source URL --reason <no_site | unsourced | ambiguous_entity | out_of_scope>`
  for company-level commitments with no site, portfolio figures with no site
  list, names that match two entities, or facts without a quotable source.
- `analects ask <entity> "<question>"` for things that are not facts to store but
  genuinely need answering ("is Phase 2 the same as the Abilene expansion?").
- Both reappear in the next brief. Close them with `analects defer resolve <id> --into
  <claim|entity>` / `analects defer drop <id> --why`, or `analects answer <qid> --from <event>`.

### 7b. Review what you staged, before you report

`analects review` is the last thing between your writes and the graph. It groups rows
under the entity they concern and shows each claim against the value already
held, so you can see what you are about to change rather than what you happened
to type.

Under the default policy, **evidence lands on its own and judgements wait**: an
event records what a document says and asserts nothing, so it merges; a new
entity or a compiled truth waits for the user. A row is also held back when it
would **disagree with a value already held**, rest on a **quote nobody checked**,
create an entity the pack calls **thin**, or add an entity that **looks like one
we have**. A corroboration lands silently. So does a `rumoured` or `projection`
claim, because neither can become current on its own.

A claim cannot land before the entity it describes. Confirming the entity brings
its claims with it, so `analects merge <entity id>` is usually all a new entity needs.

`analects merge --all` applies the policy and tells you how many rows it held.
`analects review --from <handle/agent>` shows one contributor's work; `analects merge --from`
lands it under the same policy, and `analects reject --from … --why` drops all of it —
including anything of another agent's that cannot stand without it, which it
counts separately.
`analects merge --confirm entity` is how you accept a batch of new entities you have
just read, rather than naming each id. Report what is still waiting.

**Say who you are.** Every changeset has an owner: a handle, and the agent acting
for it (D47b). Run as `ANALECTS_AS=/<your-name> analects …` (or `analects --as <handle>/<your-name> …`)
— `/claude`, `/tdlr`, `/press` — so your work lands in a changeset of its own, apart
from the user's and from other agents'. The handle comes from `me:` in analects.yaml.
`analects whoami` shows who you are writing as and what you have open;
`analects changeset start --intent "what this work is for"` labels it. Over MCP you are
agent `mcp` unless the call says `who`.

**Every merge and rejection is logged** — who, through what, how and why (D44).
Say what role you act in: `--by agent` (or set `ANALECTS_ACTOR=agent`); naming an agent
with `--as` implies it. When
you merge or reject a row that waited for the user, because the user told you
to, put their instruction in `--why`, in their words:
`analects merge <id> --by agent --why "user: merge them all"`. A rejection always
takes a `--why` — it is the only record of what was wrong with the row. The
actor is declared, not verified; do not declare `user` for yourself.

`analects trace <entity>` is the audit view: every claim, rejected ones included,
with its source, exact words, the capture they were checked against, and each
decision that merged or rejected it. It also marks a name or reference whose
own quote does not contain it — a quote that locates a passage without stating
the value. When you see that mark on a row you wrote, find the sentence that
does state it and add it as a new claim; the old one stays.

### 8. Report before you stop

End with a one-line summary in the user's output, assembled from what the
commands returned:
`analects: staged 3 events, 5 claims, 1 entity, 2 deferred; 1 fuzzy match awaiting confirmation`.
For a sweep, report per set: `analects: 12 entities touched, 3 status changes, 2 contested`.
Under a `confirm` write policy, list what is still waiting and why, and stop
there — those rows are the user's decision, not yours. Under `auto`, say what
merged.

## Sweeping a population

A brief tells you about the entities you have. It cannot tell you about the ones
you do not. When the task is "all of X's sites", "every member of Y", "keep this
list complete", work from a **scope** (D45):

```
analects scope add kilbrae-sites --type data_center --anchor "Kilbrae Compute" \
   --anchor-edges developer,operator,owner,tenant \
   --criteria "AI data-centre campuses Kilbrae Compute develops, operates, owns or leases" \
   --exclude "orbital: no site or country"
analects scope channel from-pack kilbrae-sites     # the pack's standard places to look
analects sweep plan kilbrae-sites                  # what to do, as text or --json
```

Members are whatever holds a **current** edge of those kinds to the anchor, in
either direction, so a withdrawn developer drops out by itself. An exclusion
written as a clause (`country!=US`) is checked by machine; any other text is a
rule you apply and cite.

**The routine — the same whoever runs it, and no prompt to write:**

1. `analects sweep plan <scope>` — where the sweep stands.
2. `analects sweep brief <scope> --due --claim --out <dir>` — one brief per due channel,
   each channel **claimed** for its researcher first, so no other agent working
   from this graph sweeps it at the same time (D47n). A channel someone else has
   claimed is left out of `--due`; `analects sweep plan` says who holds it and until
   when. Each brief is the researcher's whole prompt: who belongs, the
   exclusions, how that channel works and what goes wrong with it (the pack's
   playbook), the members, what is already decided, the evidence rules, and the
   JSON to hand back.
3. Give one brief to each researcher — in Claude Code, one subagent per brief, in
   parallel. They read; they write nothing to the graph. Each brief's results
   shape already names its researcher after the channel (`"researcher": "tdlr"`):
   keep it, and what that researcher's documents stage becomes its own
   changeset, reviewable and rejectable as one piece (D47b).
4. `analects sweep record <scope> --results results.json` — this also gives the
   researcher's claims back. A claim you will not use: `analects sweep release`. A
   result carries three things:
   - `checked`: the channels covered, and what could not be read. **Only mark a
     channel checked if you actually covered it** — a partial pass recorded as done
     hides the channel until its next cadence;
   - `candidates`: names the channel pointed at, with `member` when the researcher
     knows which member it is, and `same_as` when it is something already recorded
     under another name. A result that says `looks_like` an earlier candidate is
     one to check: record it again with `same_as` if it is the same thing;
   - `documents`: for every primary document read, the saved text and the mentions
     it supports. These go through `analects check` and are staged like any other write,
     so a quote that is not in the text is refused, by name.
5. Resolve every open candidate: `added --entity`, `matched --entity`,
   `excluded --rule "<one of the scope's rules>" --why`, or `unsourced --why "what
   you searched"`. **Never drop one silently.**
6. Stage a coverage statement when a source says how many there are.
7. Review per researcher: `analects review --from /tdlr`, then merge or reject it as a
   unit.
8. Report per scope: `analects sweep kilbrae-sites: 5 channels checked, 31 candidates —
   21 matched, 2 added (waiting for you), 5 excluded, 1 unsourced; 3 documents
   staged; coverage 5 vs 23 members; 0 channels still due`.

What a channel teaches you is kept with the channel, not in a prompt: if you learn
that a register files under shell companies, or that a tracker blocks automated
reads, record it as a `lessons` entry (`{"channel", "kind": "trap" | "playbook",
"text"}`) in the results, and every later brief carries it (D55). A lesson every
scope needs belongs in the pack's `playbook` or `traps`.

A source you may not share goes in as a channel with `--local-only`: its
candidates stay in this graph only (and will be left out of any export), and every member still
needs a public primary document. New members go through the write policy like
anything else — the sweep never merges on its own.

## A research run: one prompt out, one report in

For deep research on a scope — a hosted deep-research agent, a subagent with web
search, a person — the researcher needs no Analects at all. You stand on either side of
the run (D55):

1. `analects sweep brief <scope> --out prompt.md` — one prompt from what the graph holds:
   the topic, what we hold and what is settled, what to find (ranked, with the
   findings behind each gap), what an earlier run found that waits for review,
   each channel's playbook, lessons and what the last run said of it, and what
   was already tried. It asks for an ordinary cited
   report ending in **WHERE I LOOKED**. Nothing kept local is in it; it is
   refused if it mentions one of your `private_terms`.
2. Give it to the researcher, unchanged. Do not add graph contents to it by hand.
3. Check the report: `analects check --report report.md --scope <scope> --out run/`.
   Analects reads every page the report cites and saves it under `run/pages/`, checks
   each of the report's quotes against its page, says which members each page
   names, and writes `run/results.json` with one document per page read. **A
   quote listed as not on its page is unreliable: never record it; quote what
   the page does say, or make it a lead.**
4. Fill in `run/results.json`:
   - `documents`: for each page, mentions quoting **the saved page**, never the
     report, and its `source_type` and `published_at`. Leave `mentions` empty
     for a page with nothing to record. (Without `--out`, leave out the text and
     Analects fetches the page under `fetch: record`. WebFetch returns a summary, not
     the page: never pass its output as text.) A page that cannot be read comes
     as a lead; make it an `unreachable` outcome when you know the entity and
     property;
   - `outcomes`: each gap the report searched and found nothing newer for
     (`nothing_newer`), or could not read (`unreachable`), with where it looked;
   - `checked`: the channels the report covered, with what it read and what it
     could not;
   - `candidates`: new names it found;
   - `leads`: what it saw and did not follow (`{"text", "url", "entity"?}`);
   - `lessons` and `new_channels`: what it learnt about where to look;
   - `skipped`: each cited page you deliberately did not record, with why (a
     tracker that only points, a duplicate, out of scope);
   - `report_file`: the report itself, kept with the sweep (the skeleton fills it).
   - `run.usage`: what the run used (see **Disclosing what a run used**). Fill it
     from the report's WHAT I USED line or the tool's own log; never guess.
5. `analects sweep record <scope> --results run/results.json`, then `analects review`. Every
   URL the report cites must land somewhere; one that lands nowhere is kept as a
   lead, and the record says how many there were — aim for none. A fact the
   report states that no page you could read supports is not recorded: make it
   a lead.

The next `analects sweep brief <scope>` starts from what that left.

## Scottish planning (the `scotland-data-centres` scope)

Scotland's data centre proposals are decided by councils, and their records are
the councils' own planning portals (D57). The loop is the research loop above,
plus one importer:

1. A research run finds the sites and, for each, the URLs of its applications on
   the council's portal (`…/applicationDetails.do?keyVal=…`) and any DPEA case.
   Record the sites first, from sources that place them.
2. List the applications in a YAML file, each entry naming a site **as the graph
   holds it**:
   `- site: Larbert data centre` / `applications: [<portal URL>]` /
   `appeals: [<DPEA URL>]`.
3. `analects import planning <file>` (`scottish-planning` is the same importer) reads each application's summary, dates,
   comments and details tabs, and each DPEA case, under `fetch: record`. Run it
   again to refresh: deadlines are re-dated by the reading, so one that moved
   shows as moved.
4. `analects query run open_for_comment` and `decisions_due` say what can still be
   acted on. The research prompt opens with them.

**Read a page once** (D58). A page read in the last 20 hours is not read again,
a council is asked for at most 60 pages a day, and a council that refused is
left alone until the next day. Do not work around this with `--refresh` or by
hand: three councils blocked this machine after the same pages were read five
times. Retry a refused council once, the next day.

**What the developer says.** The import also places each application at
PlanIt's point, and a site at its earliest application's point. It leaves the
documents worth reading (the planning statement, design and access, the EIA
summary, consultees' responses) as leads on the site. The next research prompt
lists them. To record one:
- quote it as a `management_statement` document;
- use the properties `grid_capacity_mw` or `it_power_mw`, `floorspace_m2`,
  `height_m`, `acreage` ("18.92 hectares" reads as acres), `backup_generators`,
  `backup_fuel`, `water_use`, `heat_reuse`, `grid_connection`, `capex`, and,
  with `kind: projection`, `jobs_operational` and `construction_job_years`;
- a `grid_reference` ("X 285000, Y 683700") places a site that has no point
  yet.

A figure the statement leaves out is not a claim. The site shows it as "not
stated". If it matters (a generator count, say), leave a lead saying where you
looked. A council document opens only after its documents tab: the lead names
the tab, and `analects check --report` opens it first.

**Never record who wrote in.** A council's comments pages list residents' names
and addresses. Record the counts only. Never put a resident's name in a
mention, a lead, a note or a report you record. Public officials and companies
are named only where a source is about them.

## England and Wales (`england-data-centres`, `wales-data-centres`)

The same loop, one scope per nation (D64):

1. Find the applications: an entry `- search: planit` / `terms: [data centre]` /
   `since: 2023-01-01` / `scopes: {England: england-data-centres, Wales:
   wales-data-centres}` in the file reads PlanIt's search and records every hit
   as a candidate of its nation's scope. The scope must declare the rule the
   search excludes by (the import says the exact text to add with
   `analects scope add --exclude`). Then work the open candidates: read each council
   page, record the site with `analects sweep record`, and list its applications.
2. List each site's applications (Idox, Atrium, Agile or Ocella URLs), its
   Planning Inspectorate appeals (`appeals:`), and its national infrastructure
   project or PEDW case (`cases:`), then `analects import planning <file>`.
3. An application on another portal (Arcus, NEC, Tascomi) has no reader: the
   import says so, and you read it by hand. Some Atrium registers show a
   disclaimer first; the reader agrees to it and says which.

Who decides is `inspector`, `secretary_of_state` (a recovered appeal, a call-in,
a national project) or `welsh_ministers`. The day to comment on an appeal, or to
register to have your say on a national project, is `comments_until`, so
`open_for_comment` shows it. Never copy an appellant's name: the new appeals
service's search lists them.

`analects views export <dir> --site --scope scotland-data-centres` writes a public,
read-only site for the scope: what is open for comment, what awaits a decision,
a map, `sites.geojson` and `applications.csv`, and a page per site (leading with
what the developer says) and per application, each value with the line of its
source.
It carries nothing kept local, and refuses a page that mentions a private term.
Read it, and ask the person, before it is published anywhere.

## Checking against an outside list

When someone else keeps a list of the same set (a newsroom's map, a campaign's
tracker), check how much of it the scope holds (D59). Its names become candidates;
its values are never evidence.

1. Record the list. From a file (CSV, or TSV), run
   `analects sweep import-list <scope> --channel <name> --file <file> --name <column>`
   (D67c). Add `--compare Status=status` to keep a disagreement as a lead on
   the matched site. It shows what the resolver proposes for each open name:
   decide each with `analects candidate resolve`. Otherwise, use
   `analects sweep record <scope> --results <file>`:
   - a `new_channels` entry for it (kind `list`);
   - one `candidates` entry per name, with `member` set when it is a site we
     hold. A phase of a campus is that campus. A separately named building
     is its own site.
   - Names only: the list's coordinates and figures are its publisher's.
2. `analects sweep plan <scope>` says how much of each list is held: matched or
   added, out of the names in scope.
3. Research the open names from their own primary pages. Then give each a
   disposition: `added` (with its document), `excluded` with a rule,
   `duplicate`, or `unsourced` when no primary page says it
   (`analects candidate resolve`).

## Who is behind a company

A planning application names a company, often an SPV set up for one site. The
Companies House register says which company controls it (D61):

1. Write a small file:
   `{scope: <scope>, families: ["<NAME PREFIX>"], companies: ["<number>"]}`.
   The scope gives every applicant and developer behind its sites. A family is
   a name the register is searched for. `companies` adds any company by number.
2. `COMPANIES_HOUSE_API_KEY` must be set, in the environment or in `~/.analects/.env`
   (a free key from a **live** application at
   developer.company-information.service.gov.uk; a test application's key only
   reaches the sandbox, and the register answers 401). Never put it in analects.yaml
   or a file you commit.
3. `analects import companies-house-api <file>`. It prints each company's chain, the
   siblings found (confirmed by their own control record, never by the name),
   and the names with no exact register match (kept as leads).
4. `analects path "<site>" "<top company>"` shows the chain, with what control each
   step holds.

**People are never named.** Individuals with significant control and directors
are counted, with the control each holds. Never write a person's name from the
register into the graph; link to the register's page instead.

## How their representatives voted

Name an elected representative for what they did in office, from its official
record, and nobody else (D62):

1. **MSPs.** Write `{motions: [S7M-01177], search: ["data centre"], years: [2026]}`
   and run `analects import holyrood <file>`. It names each MSP with their party and
   seat, records every member's vote in each division on the motions listed
   (amendments included), and keeps the questions and motions that mention data
   centres, with their answers. The files are large: the importer keeps only
   those rows.
2. **Seats.** `analects import areas <file>` with `{scope: <scope>}` places each site
   with a point in its ward, Holyrood constituency and region (MapIt). A site
   with no point is reported: place it first.
3. **Councillors.** `analects import councillors <file>` with `{scope: <scope>}` reads
   who was elected for each of its councils (Democracy Club). A by-election is
   reported, because the record does not say whose seat it filled: check the
   council's own list.
4. **A committee's vote.** Find the meeting from the application's committee
   date and read its minute. Transcribe the decision into a file for
   `analects import committee-votes`: the minute's URL (or `text_file:` if you read
   it yourself), council, committee, date, item, application, the exact
   `quote`, the `motion` and `amendment` words, `for_motion` and
   `for_amendment` as the minute names them, `counts`, and `outcome`. Analects
   checks every word and name against the minute and refuses what it does not
   bear out.
5. `analects query run representatives` lists who represents each site;
   `analects query run division_votes` lists each member's vote.

**Read the words each vote was on.** An amendment agreed before the final
division changes the motion, so "for the motion" at the end may not be what was
lodged. **Name no one else.** Officers, agents, objectors and speakers in a
minute are never named: quote only the decision and the vote.

## Disclosing what a run used

A dataset about data centres is made with data centres, so each research run
says what it used (D60). Analects never runs a model; whoever ran the run discloses
it, one entry per model:
`{provider, model, known, basis, requests, tokens: {input, cached_input,
cache_write, output, reasoning}, tools: {web_searches, page_fetches},
active_seconds}`. Every count may be null.

- **Say how you know.** `measured` (an API's or a CLI's log), `reported` (read
  off a console), `estimated`, or `unknown`.
- **An app that shows no counts** (Claude Desktop, claude.ai, the Gemini app):
  give your model and how many searches and pages you read, with
  `known: "unknown"`. A guess is not a count.
- **From a tool's log:** `analects usage read claude-code | gemini-cli | api <files>
  [--since T --until T]` prints the disclosure. Check it, then put it in
  `run.usage`, or pass `--read` to `analects usage add`.
- **After the run was recorded:** `analects usage add <scope> (--usage F.json |
  --read R --file F) [--sweep sw_… | --changeset cs_…] --label "…"`. Over MCP:
  `write(op="usage_add", scope, usage=[…])`.
- **A session that both ran research and built the tool** cannot be split:
  disclose it with `--part tooling` (`"part": "tooling"`), and it is shown and
  totalled apart from the research runs.
- **`analects footprint <scope>`** estimates energy, CO2e and water as ranges: the
  EcoLogits floor on output, and analects' own cited term for input, shown apart.
  Report its ranges as ranges, and say what it does not count.

## Finding gaps across a set

Before a sweep, or when asked "what are we missing", look at the whole set at
once rather than one brief at a time (D48):

```
analects gaps --scope kilbrae-sites             # counted per rule, then a ranked worklist
analects gaps --type data_center --rule expect  # only what the pack expects of every site
analects gaps --scope S --property county --detail   # every site missing a county, one per line
analects gaps coverage --type data_center --by region --props status,county,it_power_mw
analects gaps --scope S --rule expect --save fix-first   # keep the worklist; `analects brief --set fix-first`
analects gaps rules --type data_center          # what each type expects, and why
```

- Rules have ids: `expect.*` (what the pack expects: a required field, one
  required in the entity's status, someone named as responsible, a value in its
  plausible range, freshness by status), `stale.*`, `verify.*`, `contested`, and
  `completeness` (what most of the set holds and this one lacks). Severity 3
  means the value is probably wrong: look at those first.
- A gap is a reason to research, never to write. Fill it the usual way: a
  source, a quote, a claim.
- `analects gaps dismiss <entity> <rule> [--property P] --why "..."` when a gap does not
  apply ("the county is not public yet"). It is hidden until the entity changes,
  then comes back marked; it travels with your changeset, so nobody is asked
  again. Only dismiss what you have looked at, and say why.

## Refreshing a set

To bring a whole scope up to date rather than one site at a time, send its gaps
out as research tasks and review what comes back as one batch (D49):

```
analects refresh brief --scope S --props status,it_power_mw --split 3 --out briefs/
    # one brief per researcher: each task says what we hold, why it needs work,
    # what to find, and the JSON to return
    # → one subagent per brief; they only read, write nothing, and return the JSON
analects refresh record --results r1.json           # repeat per brief: one changeset each
analects refresh support-brief --changeset <cs>     # proposals the rules could not read
    # → one checker subagent, which judges only whether each quote says its value
analects refresh support-record --results judged.json
analects review --queue --changeset <cs>            # then the person decides
```

- A researcher returns an **outcome for every task**: `updated`, `confirmed`,
  `nothing_newer` (with where it looked) or `unreachable`. Nothing newer is a
  result: the finding is marked "searched" and is not sent out again for 30 days
  (`--retry` to send it anyway).
- A **status task asks for the date the step happened**, as `valid_from`, not the
  article's date. A status with no date is a gap of its own (`expect.status_dated`),
  and the brief shows status as dated milestones.
- **Support** (`supported`, `unclear`, `not_supported`) says whether each quote
  states its value: units, dates, and the pack's words for each stage. It only
  sorts the queue. It never merges, and a `not_supported` proposal is often an
  agent quoting the wrong sentence.
- **The queue is the person's.** An agent lists it (`analects review --queue`) and
  reports it. It decides items only on the person's instruction, with their
  words in `--why`. `-i` goes one key at a time, `--support supported --accept
  --yes` accepts in bulk, and `--html page.html` writes a page whose decisions
  `--apply` reads. Asked to advise, an agent writes its suggestions in the same
  shape, `{"decisions": [{id, action, value?, valid_from?, why?, confidence?}]}`,
  and `--advice advice.json` puts each on its item for the person to take (`t`)
  or overrule. Advice decides nothing (D49f).
- An **edit** is the reviewer's own reading of the same quote: the proposal is
  rejected and the corrected value or date merged in its place.
- **Undo merged work** with `analects revert <changeset> --why "..."`. It waits for a
  person, then rejects everything that changeset merged. It is refused while
  other work rests on it: revert that first.

## Asking questions of the whole graph

When the question is about many entities at once ("which Texas sites are under
construction, and who runs them?", "where is the power?"), ask the table rather
than reading briefs one by one (D50):

```
analects sql --schema                                   # what you can read, and what each is
analects sql "SELECT name, region, status, it_power_mw, operator, claim_ids
        FROM v_data_center WHERE status = 'construction' ORDER BY it_power_mw DESC"
analects sql "SELECT name, property, value, standing FROM current_values
        WHERE standing = 'unverified_update'"     # what waits for a second source
analects query list                                     # the pack's named questions, and yours
analects query run power_by_region                      # one of them
analects query run sites_of --param org="Kilbrae Compute"
analects query --type data_center --where "region=TX" --columns status,it_power_mw --sort it_power_mw --desc
analects related "Kilbrae Compute" --type organisation   # what sits closest, with the route
```

- `v_<type>` is one row per entity, current values only: **what we believe**.
  `current_values` is one row per value, with its `standing` (current, or an
  update waiting, a dispute, a forecast, a rumour). Raw tables (`claims`,
  `events`) hold everything ever staged, merged or rejected; they are not what we
  believe.
- **Every answer cites claims** (`claim_ids`). A SQL answer, and a `related`
  ranking, is a pointer for research, never evidence: to use a value in a truth
  or a report, read it from `analects get` or the brief with its sources.
- SQL is read-only and one statement at a time; a write, ATTACH or setting
  PRAGMA is refused by SQLite. Results stop at 200 rows (`--limit`).
- Save a question you will ask again: `analects query save <name> --sql "…"`. It stays
  in this graph. A question every user of a pack needs belongs in the pack.

## Working through a hosted peer

A dataset may name a hosted peer (`peer:` in `dataset.yaml`): Analects served over HTTP
to people who sign in with GitHub. From claude.ai it is a custom connector, and
you use the same four tools (D51).

- **You are whoever signed in.** `who` may only name your agent (`"/scout"`); with
  none you write as `<handle>/claude`. Naming another person is refused.
- **Pass documents as `text`.** A hosted call may not name a file on the host
  (`text_file`, `db`, `path`).
- **Claim before you work.** `write(op="sweep_claim", …)` for a channel, and
  `write(op="refresh_claim", …)` for refresh tasks. The peer holds the claim for
  everyone, and a task someone else holds is left out of your brief.
- **Record your results as usual.** Recording gives your claims back.
- **What you stage waits for review** like anyone's; maintainers publish it to
  the dataset.

From the command line, `analects peer login` once, then `analects sweep claim`,
`analects sweep brief --claim` and `analects refresh brief --claim` claim through the peer.

## The dataset: sharing a graph

A graph can be written out as a **dataset** — plain files another person rebuilds
from (D47c). Each changeset becomes a **bundle**; decisions made later travel as a
decisions bundle; `analects rebuild` builds a new graph from them that reads exactly the
same.

```
analects dataset init ../analects-data          # once: pins the packs and the computed settings
analects bundle export --dataset ../analects-data
analects bundle list --dataset ../analects-data
analects rebuild ../analects-data --into /tmp/check.db
```

- **Exporting seals a changeset**: it takes no more writes, and your next write
  opens a new one. Export when a piece of work is done, not halfway through.
- **Page texts travel only for official records and open sources** (the
  dataset's `captures:` rule). A press or company page goes as the quote and a
  hash; in a rebuilt graph the audit lists it as NOT HELD HERE, which is not a
  failure — re-check it by passing the page with `--text-file` (D47d).
- **With a dataset, it decides the scoring, source weights, domains and resolver
  thresholds**: your analects.yaml's copies are ignored, and `analects whoami` says so (D47e).
- `analects rebuild` never writes over a graph without `--force`.
- **Anything you may not share stays local.** A note or a row that repeats what a
  proprietary source said must not leave with the dataset: `analects keep-local <id>
  --why "..."` keeps it — and whatever rests on it — in this graph only. List the
  words that must never leave under `private_terms:` in analects.yaml, and an export that
  would carry one refuses and names the row (D47f).

## Contributing to a shared dataset

When several people and their agents share one dataset (a git repository with a
`contributors.yaml`), the loop gains four steps (D47g–k):

```
analects pull                              # take in what others contributed; your local work stays
...research, stage, review as usual...
analects bundle export                     # your changesets, signed with your key (analects keys init)
git -C <dataset> checkout -b <branch> && git add -A && git commit && git push   # open a PR
```

- CI runs `analects bundle verify` on the PR: intact, signed by a listed contributor, an
  agent in its scope and not paused, within the rules, and the dataset still
  rebuilds. Fix what it names; do not work around it.
- **Only maintainers decide.** Your own merges stay in your graph; upstream, your
  rows arrive staged. A maintainer pulls, reviews (`analects review --bundle <id>` or
  `--from <who>`), merges or rejects, and exports the decisions — signed.
- An agent's first rows in a scope wait for a person, one by one, until a
  maintainer has accepted enough of them (`probation_rows`); a paused agent's work
  always waits. Run as your listed agent name (`ANALECTS_AS=/<agent>`) with a scope
  (`analects changeset start --scope`).

**Working a scope together (D47l–p).**

- A scope is shared when someone runs `analects scope share <scope>`: it becomes
  `scopes/<scope>.yaml` in the dataset, and from then on that file is its
  definition. Changing the scope or its channels changes the file too; commit it
  and open a PR. Local-only channels, and what they turn up, never leave.
- Every recorded sweep travels in its researcher's signed bundle: where they
  looked, when, and every candidate. After `analects pull`, `analects sweep plan` says who
  last checked each channel, and a candidate someone already found is "seen
  before", not new. An agent may only sweep scopes it is listed for; CI fails
  one that strays.
- **Claim before you sweep** (`analects sweep brief --claim`, or `analects sweep claim`), and
  never sweep a channel someone holds. A brief names its researcher after the
  channel; in a shared dataset, name an agent the dataset lists for the scope
  (`--researcher press`), or CI refuses the sweep. Claims live in this graph: they keep
  agents fanned out from it apart, not people on other machines.
- A brief whose truth says **"its writer had not seen N claim(s) now held"**
  means those claims reached this graph after the truth was written, whatever
  their dates. Read them before you rewrite the truth.
- `analects review` marks a contribution "staged against an older head" when others'
  work on the same entities landed after it was built and before it was sent.
- `analects log [--scope S] [--by who] [--since D]`: who contributed what — changesets
  and what became of them, decisions, sweeps, candidates, and who is sweeping
  what right now.

## Using `analects check` for documents

When the input is a document (a brief, an article, a filing) rather than a
question:

1. Read the document and extract **mentions** as JSON — one per fact:
   `{entity_text, type, property, value, quote, locator}`.
2. `analects check <file> --source URL --type <source_type> --mentions <json>
   [--ops-out <file>]` returns a verdict per mention and a ready-to-stage `ops`
   list. It verifies every quote against the document and never writes.

   | Verdict | What it means for you |
   | --- | --- |
   | `refused` | the document does not support this — the quote is not there, or the value does not parse. Not staged. Re-read the document |
   | `unmatchable` | which entity this is needs the user; put the candidates to them |
   | `new` | it would create an entity, carrying only the name. Read it before staging |
   | `stale` | it disagrees with a value we hold — the interesting one |
   | `missing` | we hold nothing for this yet |
   | `alongside` | a forecast or rumour; it will not displace what we hold |
   | `corroborates` | a publisher we had not heard this from; staging it raises confidence |
   | `unchanged` | already on record from this publisher. No op, nothing to do |

   Give a mention its `valid_from` when the document dates the fact: `check`
   compares against the graph **as of that date**, so a 2024 fact is not reported
   as missing just because it ended since.
3. Review the ops against the rules above, drop any you cannot stand behind, then
   `analects write --ops <json>` to stage the rest. Ops may reference each other with
   `$ref` placeholders inside one batch.

## Connections

`analects path A B` answers "how are these two connected" over the edges already in the
graph. Read the result as a chain of claims, because that is what it is:

- The confidence printed for a path is its **weakest hop**, named. That is the
  hop to go and corroborate — not a score for the connection as a whole.
- It walks only what the graph currently believes. An edge that has **ended** is
  not a current connection: if you expect a link that is not there, ask again
  with `--as-of <the date it held>`. Rumoured edges need `--include-rumoured`.
- **A crowded node is not a connection.** If the output says *N others reach it
  the same way*, the route is shared participation — two MPs who voted in the
  same division, two sites with the same regulator — and reporting it as a link
  is wrong. `--max-degree 12` excludes them.
- **"No path" is a finding worth reporting.** It says how far it looked. If you
  can see a connection the graph cannot, that is a missing relation: write it
  with `analects add relation`, citing the source that states it.

Never assert a connection from a path alone if the weakest hop is unverified —
follow it to its source first, the same as any other claim.

## Duplicates

- `analects dupes [--type T]` proposes merges for entities that look like the same
  thing. Run it after an import or when a brief looks thin in a suspicious way.
- `analects merge-entities A B --from <event>` stages a merge; the user always confirms.
- `analects not-same A B --why "<reason>"` when a proposal is wrong, so it is never
  proposed again.

**Import the authoritative register first** (D40e). Where several sources name
the same organisations, load Companies House before the connection queue, the
register of interests, or anything that names a company in passing. Every later
name then resolves against a company that already has its number and its previous
names, silently. The other order is equally correct and asks a human about every
close call.

## What not to do

- Do not create an entity for a phase, building, or cluster of an existing
  campus; store it as a period-scoped claim.
- Do not merge two candidates because the names look alike; propose and let the
  human decide.
- Do not overwrite, edit, or delete claims. The graph is append-only;
  supersession is a newer claim, and a withdrawal is a `--retract` claim.
- Do not store numbers you estimated in your head. If you derived them, store the
  method and inputs; if you guessed, defer.
- Do not treat a newer source as automatically right.
- Do not skip the brief because the task seems simple. The brief is what makes
  the next session cheaper.

## Quick reference

### Available now (slice 36)

```
analects init [--me <handle>] [--pack P@V ...] [--title T] [--about A]
                                                create the database and analects.yaml;
                                                record the graph's packs, title
                                                and about (SETUP.md)
analects whoami [--json]                              who you are writing as, this
                                                database's instance id, and
                                                your open changeset
analects --as <handle>[/<agent>] [--mode M] <command> act as someone (or $ANALECTS_AS=/agent);
                                                M: human | assisted | autonomous
analects changeset start --intent "..." [--scope S]   say what your open changeset is for
analects changeset list [--open] [--from <who>]       every changeset: owner, intent, counts
analects dataset init <dir> [--ci]                    make a dataset from the settings in force
analects dataset show [--dataset DIR]                 its packs, settings, bundles, captures
analects bundle export [--changeset ID] [--dataset DIR]
                                                write what the dataset lacks; seals
analects bundle list [--dataset DIR]                  what the dataset holds, and whose
analects bundle show <id> [--dataset DIR]             one bundle: rows, and readings not shared
analects rebuild <dataset> --into <file> [--force]    build a NEW graph from a dataset
analects bundle verify [<id>...] [--since REF]        the CI check: intact, signed, within
                                                the rules, still rebuilds; exit 1 on fail
analects pull [--stage] [--no-git]                    take in the dataset's new bundles;
                                                local work stays, others' arrive staged
analects keys init                                    a signing key for your bundles
analects contributor add <handle> --role R --key K    list a person (maintainer | researcher)
analects contributor agent <handle/agent> --scope S [--pause | --resume]
                                                list an agent, where it may work
analects keep-local <id> ... --why "..."              never export these rows, or what
                                                depends on them (D47f)
analects scope share <scope> [--dataset DIR]          write the scope into the dataset
                                                (scopes/<scope>.yaml); local-only
                                                channels stay here (D47l)
analects gaps [--scope S | --set W | --type T | --ids a,b] [--rule R] [--property P]
        [--include-dismissed] [--detail] [--save NAME] [--json]
                                                every gap across a set, per rule, ranked
analects gaps coverage --by F (--scope S | --set W | --type T) [--props p1,p2] [--json]
                                                a grid of groups against properties
analects gaps dismiss <entity> <rule> [--property P] --why "..."
                                                not applicable here; back when it changes
analects gaps rules [--type T] [--json]               what each type expects
analects refresh brief (--scope S | --set W | --type T | --ids a,b) [--props p1,p2]
        [--rule R] [--limit N] [--split K --out DIR] [--retry] [--researcher R] [--json]
                                                a set's gaps as research tasks, dealt
                                                into K briefs with the JSON to return
analects refresh brief … --claim [--hours H]          lease each task handed out, leaving
                                                out what someone else holds (D51c)
analects refresh record --results <file.json>         stage what a researcher returned as
                                                one changeset; log an outcome per task
analects refresh support-brief [--changeset ID | --from <who>] [--include-not-supported]
                                                proposals the rules could not read,
                                                for a checker agent
analects refresh support-record --results <file.json> record a checker's judgements
analects revert <changeset | bundle> --why "..."      undo merged work; waits for a person
                                                (`analects merge <dc_id>`), then rejects
                                                what the changeset merged
analects log [--scope S] [--by who] [--since D] [--json]
                                                who contributed what, per contributor
                                                and agent; who is sweeping what now
analects schema show [<type>] [--json]                properties, edges, identity rules, notes
analects schema test                                  validate the project's packs (else all) and fixtures
analects schema new <pack> --type <type> [--about A]  start a pack in this project's packs/

analects add event --source URL --type T --locator L --quote "..." --text-file <f>
        [--published-at D] [--publisher P] [--observed-at D]          -> event id
        [--fetch]                               read --source over the network
                                                instead of passing the text.
                                                Needs `fetch: on` in analects.yaml;
                                                off by default (D39)
analects add claim <entity> <prop>=<val> --from <event>
        [--kind stated|projection|derived|rumoured]
        [--method <name> --inputs <claim ids>]     derived: show your working
        [--low X --high Y]                         a range around the value
        [--retract]                                the source withdrew this value
        [--valid-from D] [--valid-to D] [--period P]
        [--on D]                                   an EVENT: when it happened
        [--ended-on D | --ended-by D]              it stopped being true (on D,
                                                   or at the latest by D)
analects add entity <type> -f k=v ... [-e edge=<entity>] --from <event>
        --rejected-candidates a,b|none
analects add relation <subject> <object> --edge <E> --from <event>
        [--attr k=v]                               e.g. --attr decision=aye
        [--kind ...] [--retract] [--valid-from D] [--valid-to D] [--on D]
        [--ended-on D | --ended-by D]
analects truth <entity> --set "<2-6 sentences>"       compiled truth (inference, not evidence)
analects defer "<text>" --reason R [--source URL] [--entity E]
        R: no_site | unsourced | ambiguous_entity | out_of_scope
analects defer resolve <df_id> --into <claim|entity>  |  analects defer drop <df_id> --why "..."
analects ask <entity> "<question>"
analects answer <qn_id> --from <event>  |  analects answer <qn_id> --drop --why "..."

analects find "<text>" --type T [-f k=v ...] [--json]  resolve a mention BEFORE writing
        text may be a name, an alias or an external id; -f adds context
        (country=US, operator="Kilbrae Compute", parliament_member_id=4795)
analects dupes [--type T] [--stage]                   likely duplicates; --stage proposes
                                                each as a merge awaiting confirmation
analects merge-entities <a> <b> (--from <event> | --why "...")
                                                A merged into B; waits for a human
analects unmerge <dc_id> --why "..."                  undo a merge; also waits
analects not-same <a> <b> --why "..."                 never propose this pair again

analects brief <entity> [--full] [--props p1,p2]      START HERE: what needs attention
        [--since D]                             what changed from a date (the timeline)
analects brief --set <watchlist> [--props p1,p2]      a wide sweep, ranked worklist
analects brief --deferred                             parked items attached to nothing
analects query --type T --where "k=v" [--where ...]   filter on current values
        (=, !=, >, >=, <, <=, ~contains, "k in [a, b]")
        [--columns p1,p2] [--sort p [--desc]] [--limit N] [--csv | --json]
                                                rows, with the claims behind them
        [--as-of D] [--known-at D]              as it was, as we knew it
analects query list [--json]                          the packs' named questions, and yours
analects query run <name> [--param k=v] [--limit N] [--json | --csv]
analects query save <name> --sql "SELECT …" [--description "..."]
                                                keep a question in this graph
analects query rm <name>
analects sql "<one SELECT>" [--param k=v] [--limit N] [--json | --csv]
                                                read-only SQL over current_values,
                                                v_<type> views and every table
analects sql --schema [--json]                        what you can read, and what each is
analects read <url> --out <file> [--via <listing>]
                                                a page's text and its links,
                                                read as a browser would: the
                                                listing first with --via; under
                                                fetch: record or on (D64c)
analects related <entity> [--limit N] [--edges e1,e2] [--type T] [--json]
                                                what sits closest over current
                                                relations, each with its route;
                                                computed, not evidence
analects serve [--config analects-serve.yaml]               run a hosted peer: the tools over HTTP,
                                                GitHub sign-in (docs/guides/host-a-peer.md)
analects peer login [--url URL]                       sign in to the peer your dataset names
analects peer status [--url URL]                      who the peer knows you as
analects peer logout [--url URL]                      forget the sign-in; the peer revokes it
analects views export <dir> --site --scope S [--force]
                                                a public read-only site for one scope:
                                                deadlines, decisions, every value quoted
analects views export <file.db> [--force]             what we believe as a standalone file
                                                (+ metadata.json for Datasette);
                                                may hold local-only rows
analects views browse [--port N]                      the same pages as a peer's /data,
                                                on this machine (127.0.0.1)
analects watch add <name> --type T --where ... | --ids a,b [--props p1,p2]
analects watch list | analects watch rm <name>
analects scope add <name> --type T [--anchor E --anchor-edges e1,e2] [--where ...]
        [--ids a,b] [--criteria "..."] [--exclude "country!=US" | "text"]
        [--props p1,p2]                          a population to keep complete
analects scope show <name> | analects scope list | analects scope rm <name>
analects scope channel add <scope> <name> --kind K [--how "..."] [--role discovery|evidence]
        [--cadence DAYS] [--local-only] [--note "..."]
analects scope channel from-pack <scope>              the pack's places to look, filled in
analects scope channel rm <scope> <name>
analects sweep plan <scope> [--json]                  where the sweep stands
analects check --report <file> --scope S [--out DIR] [--json]
                                                a research report: read every page it
                                                cites, check its quotes, and write a
                                                results skeleton to fill in
analects sweep brief <scope> [--limit N] [--out FILE] [--json]
                                                one prompt for a research run over the
                                                scope, answered with a cited report
analects sweep brief <scope> (--channel C | --due)    the researcher's prompt per channel:
        [--claim [--hours H]] [--researcher R] [--out DIR] [--json]
                                                playbook, traps, members, results shape;
                                                --claim holds each channel first
analects sweep claim <scope> <channel> [--hours H] [--researcher R] [--lease ID]
                                                say you are sweeping it (default 4h);
                                                --lease renews your claim
analects sweep release <scope> <channel> [--lease ID] give a claim back
analects sweep import-list <scope> --channel <name> --file <csv|tsv> --name <column>
        [--field COL=prop] [--compare COL=prop] [--url URL] [--how TEXT]
                                                another organisation's list as candidates,
                                                matched, proposals shown, differences
                                                kept as leads (D67c)
analects sweep record <scope> --results <file.json> [--by agent]
        results: {checked:[{channel, note}], candidates:[{name, channel, url,
        fields, member?, same_as?, added_as?}], documents:[{url, source_type, published_at,
        text_file?, mentions:[…]}], outcomes:[{entity, property, outcome, note}],
        leads:[{text, url?, entity?}], lessons:[{channel, kind, text}],
        new_channels:[{name, kind, how}], skipped:[{url, why}], report_file?,
        run?: {usage:[{model, known, tokens, tools, …}]}} —
        documents are checked and staged; one without text is fetched under
        `fetch: record`; every URL the report cites must land somewhere, and one
        that does not is kept as a lead
analects usage read <claude-code|gemini-cli|api> <files...> [--since T] [--until T]
                                                a tool's log as a usage disclosure
analects usage add <scope> (--usage F | --read R --file F) [--sweep ID | --changeset ID]
        [--label "..."] [--part research|tooling] [--since T] [--until T] [--json]
                                                say what a run used, afterwards
analects footprint <scope> [--zone GBR] [--json]      what making it cost: energy, CO2e
                                                and water, as cited ranges
analects candidate list <scope> [--open] [--json]
analects candidate resolve <id> matched|added|excluded|unsourced|duplicate|open
        [--entity E] [--rule "<scope rule>"] [--why "..."] [--by agent]
analects coverage add <scope> <count> --from <event> [--qualifier "..."] [--as-of D]
analects get <entity> [--include-staged] [--json]     current template + confidence
        [--as-of D]                             what was true on that date
        [--known-at D]                          what we believed on that date
analects history <entity> <property>                  every claim, newest first
analects trace <entity> [--property P] [--json]       the audit view: every claim with
                                                its source, words and capture,
                                                and who merged or rejected it,
                                                how and why
analects audit [--source URL] [--json]                re-check every stored quote
                                                against the archive it cites
analects path <from> <to> [--max-hops N] [--limit N]  how two entities are connected
        [--as-of D] [--known-at D]              how they were connected then
        [--include-rumoured]                    walk rumours too, marked
        [--max-degree N]                        refuse to route through a hub
        [--max-visits N] [--json]
analects check <document> --source URL --type T       triage a document against the
        --mentions <file.json> [--ops-out <f>]  graph; writes nothing
analects write --ops <file.json>                      a batch of writes as one unit:
                                                all of it lands, or none of it
analects import [--list]                              what can be imported
analects import <name> <file|dir> [--limit N]         one event per record, resolved
        [--stage] [--dry-run]                   against what we already hold
        [--published-at D] [--new "<subject>"]  --new: a deferred subject you
                                                have checked and confirmed
        epoch-data-centers    <dir|zip>         sites + a dated timeline
        parliament-member     <id>.json         one MP or peer: party, seat,
                                                House, offices, committees
                                                (<id>-biography.json beside it)
        parliament-interests  <interests>.json  one member's register entries
        parliament-votes      <votes>.json      a member's divisions, OR one
                                                division and everyone in it
        neso-tec              <search>.json     GB grid connection queue: who
                                                may connect, how much, and when
        companies-house       <basic>.csv|.zip  UK company register: numbers,
                                                registered offices, former names
        hansard               <search>.json     what was said in Parliament, by
                                                topic or by member
        planning              <apps>.yaml       planning in Scotland, England and
                                                Wales: council portals (Idox,
                                                Atrium, Agile, Ocella), DPEA,
                                                Planning Inspectorate, national
                                                infrastructure, PEDW; PlanIt's
                                                point and search; document leads
                                                (`scottish-planning` still works)
        [--refresh]                             read pages again even if read in
                                                the last refresh_hours (D58)
analects review [--changeset <id> | --from <who> | --bundle <id>] [--json] [-v]
                                                staged work, by changeset then entity:
                                                what each row would change, and
                                                what is waiting for you and why
analects review --diff [--changeset <id>]             what a changeset already changed
analects review --queue [--changeset ID | --from <who>] [--scope S | --set W | --type T]
        [--props p1,p2] [--support supported,unclear,not_supported] [--source URL-part]
        [--change missing,changed,corroborates,alongside,withdrawn] [--group source|entity]
                                                every staged claim: old → new, the
                                                quote, the source, its support
        [-i]                                    decide one key at a time: a r e s u q
        [--accept | --reject] [--yes] [--why "..."] [--by user|agent]
                                                everything the filters select
        [--html FILE]                           a local page that saves decisions
        [--advice FILE]                         an agent's suggestions, on each item
analects review --apply <decisions.json>              apply the page's decisions
analects merge [<id> ... | --all | --changeset <id> | --from <who>]
                                                apply staged work. Naming ids
        [--confirm <op>]                        lands them; --all applies the
                                                write policy; --confirm entity
                                                accepts every new entity you
                                                have just read
        [--by user|agent] [--why "..."]         who is deciding, and the
                                                instruction acted on (logged)
analects reject (<id> | --from <who>) --why "..." [--by user|agent]
                                                drop staged work and its
                                                dependents; the reason is kept
analects help --agent                                 live command surface as JSON
analects mcp                                          run the MCP server on stdio
```

An entity argument is an id, or an exact name while only one entity has it.

Start every session with `analects brief` — per entity for a deep task, `--set` for a
sweep — and `analects find` every name before you write about it.

Events (a vote cast, a statement made, a filing) take `--on DATE`: the date it
HAPPENED. Without it they are dated by their source, which is often later.

An edge may be written from either end: `--edge has_permit` and `--edge for`
store the same relationship, and both entities show it. A relation is a claim,
so it takes valid ranges, kinds, `--retract` and confidence like any other.

Values may be written as a source writes them: `1.2 GW` (normalised to MW),
`~200`, `up to 5 GW`, `at least 96`, `96-100`, `USD 3.4bn`. Money keeps its
currency and is never converted. (A dollar sign followed by a digit is written
out here on purpose: this file is a skill, and `$` + a digit is replaced by the
skill's arguments before you ever read it.)
