# Architecture Decision Records

One file per decision. The IDs (D6a, D18c, …) are stable: code comments, tests
and commit messages cite them.

**The rules:**

- An accepted ADR's decision is never rewritten. To change it, write a new ADR
  and mark the old one `Superseded by` or `Amended by`; an amended passage may be
  struck through with a pointer, never deleted. The history stays visible.
- A slice's decisions are written as ADRs in the same commit as the code.
- A large change starts as a PR adding an ADR with `Status: Proposed`, stating
  the alternatives it rejects and its open questions. It is accepted, whole or
  in parts, by the slice that builds it (D47 is the example). See
  [`../../AGENTS.md`](../../AGENTS.md).
- For what is true *now*, read [the design](../reference/design.md); it links here.
- New ADRs start from [`TEMPLATE.md`](TEMPLATE.md). Regenerate this index with
  `uv run python scripts/adr_index.py`.

## Foundations

| ID | Decision | Status |
| --- | --- | --- |
| [D1](D01-skill-md-the-three-packs-are-the-whole-spec.md) | `SKILL.md` + the three packs are the whole spec | Accepted |
| [D2](D02-local-first-single-user-storage-behind-a-repository-interfac.md) | Local-first, single user, storage behind a repository interface | Accepted — amended by D51 (the claude.ai path it deferred arrives as a hosted peer over HTTP) |
| [D3](D03-python-with-uv.md) | Python with uv | Accepted |
| [D27](D27-sqlite-not-a-graph-database.md) | SQLite, not a graph database | Accepted |
| [D27b](D27b-multi-hop-paths-kg-path-a-b-are-out-of-scope.md) | ~~Multi-hop paths (`kg path A B`) are out of scope~~ | Superseded by D40 (`kg path` was built in slice 13) |
| [D47](D47-the-dataset-is-a-log-of-signed-bundles.md) | The dataset is a log of signed bundles; SQLite is its index | Accepted — in parts: D47b (slice 21), D47c–f (slice 22), D47g–k (slice 23: contributors, signing, verify, pull, review by contributor), D47l–p (slice 24: shared scopes, the sweep log, local leases, what a writer had not seen, `kg log`), D49e (slice 26: `kg revert`) and D51–D51d (slice 28: the hosted peer); amends D2; amended by D57 (a dataset that publishes states its licence: CC-BY-4.0 by default) |
| [D47c](D47c-a-changeset-is-written-out-as-a-bundle.md) | A changeset is written out as a bundle, and a graph is rebuilt from bundles | Accepted — implements D47 (part 2); scopes and the sweep log travel from slice 24 (D47l, D47m) |
| [D47g](D47g-contributors-are-listed-and-bundles-are-signed.md) | Contributors are listed in the dataset, and bundles are signed | Accepted — implements D47 (part 3); verifies D44's declared actor for signed bundles; a listed peer signs for the people it authenticated (D51d) |
| [D47l](D47l-a-scope-is-shared-as-a-dataset-file.md) | A scope is shared by choice, as a file in the dataset | Accepted — implements D47 (part 4); amends D45 (a shared scope's definition is the dataset's) |
| [D47m](D47m-the-sweep-log-travels-with-the-sweep.md) | Where someone looked travels with their work | Accepted — implements D47 (part 4); amends D45c (sweeps, candidates and dispositions belong to a changeset) |

## Writes

| ID | Decision | Status |
| --- | --- | --- |
| [D4](D04-staged-rows-carry-a-status-with-automatic-changesets.md) | Staged rows carry a status, with automatic changesets | Accepted — amended by D47b (a changeset per owner, closed when decided) |
| [D4b](D04b-reference-placeholders-are-identifiers.md) | Reference placeholders are identifiers | Accepted — amended by D31b (a reference is only read in a reference position) |
| [D5](D05-write-policy-confirm-by-default-one-global-switch-first-per.md) | Write policy: `confirm` by default; one global switch first, per-operation rules later | Accepted — completed by D33 (per-operation rules and escalations) |
| [D24](D24-pack-versions-additive-changes-are-free-breaking-changes-nee.md) | Pack versions: additive changes are free; breaking changes need a read-time migration | Accepted |
| [D31](D31-an-ops-batch-is-one-unit-of-work.md) | An ops batch is one unit of work: all of it lands, or none of it does | Accepted |
| [D31b](D31b-a-reference-is-only-read-where-a-reference-belongs.md) | A reference is only read where a reference belongs | Accepted — amends D4b |
| [D31d](D31d-the-same-claim-from-the-same-event-is-stored-once.md) | The same claim from the same event is stored once | Accepted |
| [D33](D33-the-write-policy-as-built.md) | The write policy as built: a verdict per row, and escalations that only tighten | Accepted — completes D5; amended by D33g (`--all` is never combined with `--changeset` or `--from`) |
| [D33d](D33d-a-claim-moves-with-the-entity-it-describes.md) | A claim moves with the entity it describes | Accepted |
| [D33g](D33g-merge-all-is-the-whole-graph-and-never-narrowed.md) | `kg merge --all` is the whole graph and is never narrowed | Accepted — amends D33 |
| [D44](D44-every-merge-and-rejection-is-logged.md) | Every merge and rejection is logged, and the actor is declared | Accepted — amended by D47b (a decision also names who made it); the actor on a signed bundle is verified by D47g |
| [D46c](D46c-a-sweep-result-carries-documents.md) | A sweep result carries documents, and they go through `check` | Accepted — amended by D55 (a document may come without text, fetched under `fetch: record`; a result also carries outcomes, leads, lessons and the report) |
| [D47b](D47b-every-changeset-has-an-owner.md) | Every changeset has an owner, and is one owner's session of work | Accepted — implements D47 (part 1); amends D4 (one changeset per owner, not one global one) and D44 (a decision names who, not only the role) |
| [D47h](D47h-only-maintainers-decide.md) | Only maintainers decide | Accepted — implements D47's review model |
| [D47j](D47j-pull-loads-into-the-working-graph.md) | `kg pull` loads the dataset into the working graph, and keeps what is local | Accepted — implements D47 (part 3); completes D47c's open question on reconciling local work |
| [D47k](D47k-review-scales-with-the-contributor.md) | Review scales with who sent the work, and agents serve probation | Accepted — extends D33 (the write policy); tightens only, like its escalations |
| [D48c](D48c-a-dismissal-lasts-until-the-entity-changes.md) | A dismissed gap stays dismissed until the entity changes | Accepted — its rows travel like the sweep log (D47m) |
| [D49e](D49e-merged-work-is-undone-by-a-revert-decision.md) | Merged work is undone by a revert decision that waits for a person | Accepted |
| [D51c](D51c-the-peer-holds-the-leases.md) | The peer holds the leases, for everyone | Accepted — completes D47n |
| [D51d](D51d-a-peer-signs-for-the-people-it-authenticated.md) | A peer signs bundles for the people it authenticated, and holds no role | Accepted — extends D47g |

## Scoring

| ID | Decision | Status |
| --- | --- | --- |
| [D6](D06-confidence-is-computed-on-read-never-stored.md) | Confidence is computed on read, never stored | Accepted |
| [D6a](D06a-recency-must-earn-its-place.md) | Recency must earn its place | Accepted — amended by D6e (the fading rule is retired) |
| [D6b](D06b-an-unverified-update-is-a-contested-value-not-a-separate-thi.md) | An unverified update is a contested value, not a separate thing | Accepted |
| [D6c](D06c-a-value-never-silently-disappears.md) | A value never silently disappears | Accepted |
| [D6d](D06d-current-is-ranked-by-record-time-not-valid-time.md) | `current` is ranked by RECORD time, not valid time | Accepted — amends D6a (ranking uses record time) |
| [D6e](D06e-age-is-staleness-not-disbelief-reverses-the-fading-part-of-d.md) | Age is staleness, not disbelief. (Reverses the fading part of D6a.) | Accepted — amends D6a |
| [D6f](D06f-rumoured-evidence-never-helps-a-value-qualify.md) | Rumoured evidence never helps a value qualify | Accepted |
| [D6g](D06g-the-same-value-in-two-periods-is-two-facts.md) | The same value in two periods is two facts | Accepted |
| [D7](D07-four-claim-kinds-stated-default-projection-derived-rumoured.md) | Four claim kinds: `stated` (default), `projection`, `derived`, `rumoured` | Accepted — amended by D7b (inputs are claims), D7c (no inputs) and D7d (a derivation from its own source) |
| [D7b](D07b-a-derived-claim-cites-one-event-and-names-its-inputs-separat.md) | A derived claim cites one event and names its inputs separately | Accepted — amends D7 |
| [D7c](D07c-a-derived-claim-with-no-inputs-stands-on-its-own-source.md) | A derived claim with no inputs stands on its own source | Accepted — amends D7 |
| [D7d](D07d-a-derivation-is-not-charged-for-its-own-source-twice.md) | A derivation is not charged for its own source twice | Accepted — amends D7 |
| [D8](D08-multi-true-properties-hold-sets-and-are-never-contested.md) | `multi: true` properties hold sets and are never contested | Accepted — amended by D8b (sets drop ended members) |
| [D8b](D08b-sets-drop-members-whose-validity-has-ended.md) | Sets drop members whose validity has ended | Accepted — amends D8 |
| [D19](D19-values-units-normalised-on-write-money-never-converted.md) | Values: units normalised on write, money never converted | Accepted |
| [D19b](D19b-sources-may-be-quoted-as-they-write.md) | Sources may be quoted as they write | Accepted |
| [D47e](D47e-computed-settings-belong-to-the-dataset.md) | The settings that change a computed value belong to the dataset | Accepted — implements D47 (part 2); refines where D6's source weights live; amended by D60 (whether each run must say what it used is a dataset key) |

## Time

| ID | Decision | Status |
| --- | --- | --- |
| [D18b](D18b-an-undated-claim-says-nothing-about-the-past.md) | An undated claim says nothing about the past | Accepted — amended by D18c (static facts are excluded) |
| [D18c](D18c-static-facts-are-timeless.md) | Static facts are timeless | Accepted — amends D18b |
| [D18d](D18d-staleness-counts-from-when-we-learned-a-fact-not-when-it-bec.md) | Staleness counts from when we learned a fact, not when it became true | Accepted — clarified by D33f (how it is worded) — clarifies D18 |
| [D18e](D18e-events-happen-on-a-date.md) | Events happen on a date: `temporal: event` | Accepted — extends D18 |
| [D31e](D31e-a-record-dated-after-publication-is-a-projection.md) | A dated record from after its source was published is a projection | Accepted — amended by D32b (so is a status read off one) |
| [D31f](D31f-an-observation-holds-until-the-next-one-replaces-it.md) | An observation holds until the next observation of the same thing | Accepted |
| [D32](D32-a-value-dated-forward-is-not-current.md) | A value whose validity has not begun is not current | Accepted |
| [D34d](D34d-a-dated-mention-is-checked-against-its-own-date.md) | A dated mention is checked against its own date | Accepted |
| [D49d](D49d-a-status-is-a-dated-milestone.md) | A status is a dated milestone | Accepted — extends D13e and D48 |
| [D52](D52-time-you-can-resume-from.md) | Dates compare by the span they name, a source recounting a stage is not disputing it, and a value can end | Accepted — amends D13d and D18 |

## Schema

| ID | Decision | Status |
| --- | --- | --- |
| [D9](D09-edges-are-stored-once-in-a-canonical-direction-the-mirror-na.md) | Edges are stored once, in a canonical direction; the mirror name is an alias declared with `inverse_of` | Accepted |
| [D9b](D09b-an-edge-is-a-claim-whose-value-is-an-entity.md) | An edge is a claim whose value is an entity | Accepted |
| [D9c](D09c-incoming-relations-group-by-the-other-entity.md) | Incoming relations group by the other entity | Accepted |
| [D9d](D09d-incoming-edges-are-always-a-set.md) | Incoming edges are always a set | Accepted |
| [D10](D10-creation-rules-are-structured-identity-create-requires-cover.md) | Creation rules are structured (`identity.create_requires`), covering both properties and edges | Accepted — softened by D13b; creation check as built in D13g; the promised name derivation delivered by D35 (for comparison only) |
| [D10b](D10b-external-ids-are-implicit-properties.md) | External ids are implicit properties | Accepted |
| [D11](D11-resolver-four-layers.md) | Resolver: four layers | Accepted — amended by D11b |
| [D12](D12-fixtures-are-partial-records-not-name-strings.md) | Fixtures are partial records, not name strings | Accepted — amended by D12d |
| [D12b](D12b-entities-are-named-by-their-pack-s-name-fields.md) | Entities are named by their pack's `name_fields` | Accepted |
| [D12c](D12c-labels-are-looked-up-when-read-from-the-first-name-field.md) | Labels are looked up when read, from the first name field | Accepted |
| [D12d](D12d-fixtures-execute-and-pass-for-their-stated-reason.md) | Fixtures execute, and must pass for the reason they give | Accepted — amends D12 |
| [D13](D13-illegal-status-transitions-are-flagged-never-rejected.md) | Illegal status transitions are flagged, never rejected | Accepted — amended by D13b, D13d and D13e |
| [D13b](D13b-the-engine-has-six-hard-rules-everything-else-in-a-pack-is-a.md) | The engine has six hard rules; everything else in a pack is an optional hint that warns rather than refuses | Accepted — amended by D33b (completeness hints are read at review) — amends D10 and D13; rule 5 amended by D13g |
| [D13c](D13c-status-dwell-may-name-its-own-property.md) | `status_dwell` may name its own property | Accepted |
| [D13d](D13d-a-transition-is-not-a-dispute.md) | A transition is not a dispute | Accepted — amended by D52 (dates compare by their span; an undated stage a source recounts is history) — amends D13 |
| [D13e](D13e-timelines-take-a-step-only-from-firm-evidence.md) | Timelines take a step only from firm evidence | Accepted — amends D13; extended by D49d (status as dated milestones) |
| [D13f](D13f-staleness-rules-as-built.md) | Staleness rules as built | Accepted — implements D13; extended by D48 (expectations, and freshness by status) |
| [D18](D18-two-timelines.md) | Two timelines | Accepted — clarified by D18d (staleness counts from the source date) — amended by D52 (a partial date compares as the span it names; a value can end) |
| [D31i](D31i-a-name-is-only-split-where-the-source-says-how.md) | A name is only split where the source's own convention says how | Accepted — extended by D35 (storing a split is not comparing with one) |
| [D33b](D33b-pack-completeness-is-checked-at-review.md) | Pack completeness is checked at review, over the whole changeset | Accepted — amends D13b |
| [D46](D46-a-channels-playbook-belongs-to-the-pack.md) | A channel's playbook belongs to the pack, and may apply only somewhere | Accepted — amended by D55 (what runs learn about a channel is kept with it, after the pack's playbook) |
| [D48](D48-a-pack-says-what-every-entity-should-have.md) | A pack says what every entity of a type should have | Accepted — extends D13f (staleness rules) with expectations; the same selection of built-in rules, not an expression language (D13b); extended by D49d (`status_dated`) |
| [D50b](D50b-a-pack-ships-named-questions.md) | A pack ships named questions; a graph may save its own | Accepted |
| [D68](D68-a-graph-records-its-packs-and-what-it-is-about.md) | A graph records the packs it is built on, and what it is about | Accepted — amends D54 (where the title comes from), D47e (what a dataset pins) and D65 (which packs load); amended by D68b (a dataset is checked with the packs it pins) |
| [D68b](D68b-a-new-pack-starts-from-a-working-one.md) | A new pack starts from a working one, beside the packs kg ships | Accepted — amends D65 (a project's `packs/` adds to the shipped packs); amended by D68d (what `kg schema test` loads) |
| [D68d](D68d-schema-test-checks-a-projects-own-packs.md) | `kg schema test` checks a project's own packs, with what they import | Accepted — amends D68b (what `kg schema test` loads once a project has its own packs) |

## Identity

| ID | Decision | Status |
| --- | --- | --- |
| [D11b](D11b-the-resolver-as-built.md) | The resolver as built | Accepted — amended by D32f (a value most of a type shares is not evidence) and D53 (separators: a different place counts against a match) — amends D11; amended by D56 (an exact name is an alias match even when stripping empties it) |
| [D13g](D13g-hard-rule-5-creation-runs-the-resolver.md) | Hard rule 5, as built: creating an entity runs the resolver | Accepted — amended by D53 (a named rejection is recorded as a not-same) — amends D13b (rule 5) and D10 |
| [D20](D20-merge-entities-a-b-stages-a-same-as-record-always-confirmed.md) | `merge-entities A B` stages a same-as record; always confirmed; undoable | Accepted — amended by D20b and D20c |
| [D20b](D20b-entity-merges-wait-and-reads-follow-them.md) | Entity merges wait for a human; afterwards every read follows them | Accepted — amends D20 |
| [D20c](D20c-a-merged-name-becomes-an-alias.md) | A merged-away entity's name becomes an alias | Accepted — amends D20b |
| [D21](D21-duplicates-are-hunted-not-just-fixed-when-noticed.md) | Duplicates are hunted, not just fixed when noticed | Accepted — implemented by D21b |
| [D21b](D21b-duplicates-as-built.md) | Duplicates as built | Accepted — amended by D53 (a rejection named at creation is kept) — implements D21 |
| [D31g](D31g-an-importer-defers-what-it-cannot-decide.md) | An importer defers what it cannot decide, and a person's answer closes it | Accepted — extends D22 |
| [D31j](D31j-a-name-we-matched-by-is-an-alias-not-a-rival-name.md) | A name an import matched by is an alias, not a rival for the primary name | Accepted |
| [D32f](D32f-a-value-most-of-a-type-shares-is-not-evidence.md) | A value most of a type shares is not evidence that two records match | Accepted — amends D11b |
| [D34b](D34b-a-new-entity-from-a-document-carries-only-its-name.md) | An entity proposed from a document carries only its name | Accepted |
| [D35](D35-a-name-is-split-to-compare-it-never-to-store-it.md) | A name is split to compare it, never to store it | Accepted — completes D10; extends D31i rather than reopening it |
| [D36b](D36b-two-names-numbered-differently-are-two-things.md) | Two names numbered differently are two things | Accepted — extends D11b |
| [D37b](D37b-a-shared-registered-office-is-not-a-relationship.md) | A shared registered office is not a relationship | Accepted — applies D32f to a new field |
| [D53](D53-identity-decisions-are-kept-and-place-counts-against-a-match.md) | A rejection named at creation is kept, a different place counts against a match, and a renamed candidate is pointed out | Accepted — amends D11b, D13g and D21b |
| [D67e](D67e-a-subset-name-is-not-a-proposal-on-its-own.md) | A subset name is not a proposal on its own | Accepted — amends D11b and D53 |

## Evidence

| ID | Decision | Status |
| --- | --- | --- |
| [D15](D15-source-and-event-are-separate.md) | Source and event are separate | Accepted |
| [D15b](D15b-a-source-s-text-snapshot-backfills.md) | A source's text snapshot backfills | Accepted |
| [D25a](D25a-bulk-machine-readable-records-get-one-event-per-batch-not-pe.md) | Bulk machine-readable records get one event per batch, not per row | Accepted — clarified by D31c (a batch is a record: a CSV row, an API object) and by D35c (a member's line in a division list is itself a record) |
| [D31c](D31c-a-machine-readable-source-is-snapshotted-canonically.md) | A machine-readable source is snapshotted canonically, and a record quotes itself | Accepted |
| [D32b](D32b-a-status-read-off-a-forecast-is-a-forecast.md) | A status read off a forecast is itself a forecast | Accepted — amends D31e |
| [D34c](D34c-a-second-page-from-one-publisher-changes-nothing.md) | A second page from one publisher is not a second source | Accepted |
| [D39](D39-fetching-is-off-until-the-user-says-otherwise.md) | Fetching is off until the user says otherwise, and there is one gate | Accepted — amended by D55 (`fetch: record`: fetching only while a research run is recorded) |
| [D39b](D39b-a-fetch-gives-you-a-page-not-an-article.md) | A fetch gives you a page, not an article | Accepted — amended by D58 (a PDF is read for its text layer; a scanned one is refused) |
| [D41](D41-every-reading-of-a-source-is-kept.md) | Every reading of a source is kept, and an event is bound to the one it was checked against | Accepted — completes D15 |
| [D41b](D41b-the-graph-can-be-asked-to-prove-itself.md) | The graph can be asked to prove itself | Accepted |
| [D42](D42-a-quote-has-to-point-at-a-passage.md) | A quote has to point at a passage | Accepted — strengthens hard rule 6 |
| [D44c](D44c-a-value-its-quote-does-not-contain-is-flagged.md) | A value its own quote does not contain is flagged, not refused | Accepted |
| [D45b](D45b-coverage-is-a-cited-count.md) | Coverage: "the set is N" is a cited statement | Accepted |
| [D47d](D47d-page-texts-travel-only-for-official-and-open-sources.md) | Page texts travel only for official and open sources; one not shared is "not held here", not missing | Accepted — implements D47 (its open question on captures) |
| [D47f](D47f-a-row-can-be-kept-local.md) | A row can be kept local, and a private term stops an export | Accepted — extends D45c (local-only channels) to graph rows |
| [D49b](D49b-support-is-sorted-by-rules-then-a-checker.md) | Whether a quote supports its value is sorted by rules, then a checker, and never merges | Accepted — amended by D49g (a value an authority's page shows as it stands is dated by its reading) |
| [D49g](D49g-a-value-an-authoritys-page-shows-as-it-stands-is-dated-by-its-reading.md) | A value an authority's page shows as it stands is dated by its reading | Accepted — amends D49b |

## Reading

| ID | Decision | Status |
| --- | --- | --- |
| [D14](D14-brief-layout.md) | Brief layout | Accepted — amended by D14d, D14e and D14f |
| [D14a](D14a-open-questions-are-first-class.md) | Open questions are first-class | Accepted |
| [D14b](D14b-compiled-truth-is-versioned-staged-like-any-other-write.md) | Compiled truth is versioned, staged like any other write | Accepted |
| [D14c](D14c-deferred-items-have-a-lifecycle.md) | Deferred items have a lifecycle | Accepted |
| [D14d](D14d-entity-pages-render-in-the-pack-s-declared-property-order.md) | Entity pages render in the pack's declared property order | Accepted |
| [D14e](D14e-required-but-missing-means-never-stored.md) | "Required but missing" means never stored | Accepted |
| [D14f](D14f-the-brief-compact-by-default-attention-only.md) | The brief: compact by default, attention only | Accepted — amends D14 |
| [D14g](D14g-notes-are-staged-and-closed-by-new-rows.md) | Notes are staged, and closed by new rows | Accepted — implements D14a, D14b, D14c |
| [D14h](D14h-what-needs-verifying.md) | What needs verifying | Accepted — implements D14 |
| [D23](D23-both-research-modes-are-first-class-deep-one-entity-and-wide.md) | Both research modes are first-class: deep (one entity) and wide (a field or set) | Accepted — implemented by D23b |
| [D23b](D23b-wide-mode-as-built.md) | Wide mode as built | Accepted — amended by D32d (what is true of the set is not a ranking) — implements D23 |
| [D31h](D31h-an-edge-with-nothing-confirmed-still-shows-its-name.md) | An edge with nothing confirmed still shows its name | Accepted |
| [D32c](D32c-thin-sourcing-is-one-fact-about-an-entity.md) | Thin sourcing is one fact about an entity, not one per property | Accepted — amends D14 |
| [D32d](D32d-what-is-true-of-a-whole-set-is-not-a-ranking.md) | What is true of a whole set is not a reason to rank within it | Accepted — amends D23b |
| [D32e](D32e-identical-forecasts-print-once.md) | Identical forecasts print once | Accepted |
| [D33c](D33c-review-groups-by-entity-and-asks-once-per-change.md) | Review groups by entity, counts evidence, and asks once per change | Accepted |
| [D33f](D33f-stale-says-the-source-is-old.md) | "Stale" says the source is old, not that you neglected it | Accepted — clarifies D18d |
| [D35d](D35d-a-value-we-worked-out-says-so-on-the-page.md) | A value we worked out says so on the page | Accepted |
| [D38b](D38b-a-name-is-cut-when-it-labels-somebody-elses-line.md) | A name is cut when it labels somebody else's line | Accepted |
| [D40](D40-a-path-is-as-strong-as-its-weakest-hop.md) | A path is a chain of claims, and it is as strong as its weakest hop | Accepted — supersedes D27b |
| [D40b](D40b-a-path-walks-what-the-graph-currently-believes.md) | A path walks what the graph currently believes | Accepted |
| [D40c](D40c-no-path-is-an-answer.md) | "No path" is an answer, and it says how hard it looked | Accepted |
| [D40d](D40d-a-path-through-a-crowded-node-is-not-a-connection.md) | A path through a crowded node is shared participation, not a connection | Accepted |
| [D44b](D44b-kg-trace-is-the-audit-view.md) | `kg trace` is the audit view | Accepted |
| [D45](D45-a-scope-is-a-population-with-written-rules.md) | A scope is a population with written rules | Accepted — amended by D47l (a shared scope's definition is a dataset file) |
| [D45c](D45c-channels-sweeps-and-candidates.md) | Channels, sweeps and candidates: where we looked, and what it pointed at | Accepted — amended by D47m (the sweep log belongs to a changeset and travels in its bundle) D57 (a scope's own rule selects its channels) and D59 (an outside list is a channel, and how much of it is held is counted), and D64 (a finder may exclude a candidate by a rule the scope declares) |
| [D47o](D47o-a-reader-is-told-what-a-writer-had-not-seen.md) | A reader is told what a writer had not seen | Accepted — implements D47 (part 4); extends D14b (compiled truth) and D47i (staleness) |
| [D48b](D48b-kg-gaps-reports-a-whole-set-by-rule.md) | `kg gaps` reports a whole set by rule, with peers and coverage | Accepted |
| [D50](D50-what-we-believe-is-a-table-read-with-read-only-sql.md) | What we believe is a table, read with read-only SQL | Accepted |
| [D50c](D50c-related-to-x-is-computed-never-stored.md) | "Related to X" is computed from current relations, and never stored | Accepted |
| [D64c](D64c-a-reader-reads-as-a-persons-browser-would-and-no-further.md) | A reader reads as a person's browser would, and no further | Accepted — amends D64b, extends D39 and D55 |

## Surfaces

| ID | Decision | Status |
| --- | --- | --- |
| [D16](D16-kg-check-takes-structured-mentions-from-the-agent-and-is-oth.md) | `kg check` takes structured mentions from the agent, and is otherwise deterministic | Accepted — completed by D34 (the verdicts, and the order they run in); amended by D56 (`--report` checks a research run's report, still without a model) |
| [D17](D17-mcp-mapping.md) | MCP mapping | Accepted |
| [D17b](D17b-the-mcp-sdk-is-a-core-dependency-on-v2.md) | The MCP SDK is a core dependency, on v2 | Accepted |
| [D28](D28-skill-md-is-updated-in-the-slice-that-changes-it-and-documen.md) | `SKILL.md` is updated in the slice that changes it and documents only commands that exist | Accepted — amended by D71 (its options are read from the CLI) |
| [D34](D34-check-as-built.md) | `kg check` as built: seven verdicts, and the quote first | Accepted — completes D16; amended by D56 (`kg check --report`) |
| [D45d](D45d-the-sweep-plan-is-runner-neutral.md) | The sweep plan is data, for whatever does the research | Accepted |
| [D46b](D46b-the-brief-is-the-prompt-generated.md) | The brief is the prompt, generated | Accepted — amended by D55 (without `--channel`, one prompt for a research run over the scope; nothing local in any brief) |
| [D47n](D47n-a-lease-is-local-until-there-is-a-server.md) | A claim on a channel is local until there is a server to hold it | Accepted — implements D47 (part 4); leases across people are held by the hosted peer (D51c) |
| [D47p](D47p-kg-log-says-who-contributed-what.md) | `kg log` says who contributed what, and where | Accepted — implements D47 (part 4) |
| [D49](D49-a-sets-gaps-become-research-tasks.md) | A set's gaps become research tasks, and what comes back is one batch | Accepted — amended by D55 (a research run's searches are logged as a refresh's are; tasks also carry a plain question) and D56 (a confirmed gap is held back too) |
| [D49c](D49c-the-review-queue-decides-one-proposal-at-a-time-or-by-filter.md) | The review queue decides one proposal at a time, or many by filter | Accepted — amended by D49f (the page shows each quote in its capture, both support reasons, a header per entity, and an agent's advice) |
| [D49f](D49f-the-review-page-shows-each-quote-in-its-capture-and-an-agents-advice.md) | The review page shows each quote in its capture, and an agent's advice beside it | Accepted — amends D49c |
| [D51](D51-a-hosted-server-is-a-peer-over-http.md) | A hosted server is a peer, serving the same tools over HTTP | Accepted — implements D47 (part 9); amends D2 |
| [D51b](D51b-github-sign-in-and-the-token-is-the-identity.md) | People sign in with GitHub, and the token is the identity | Accepted — verifies D47b's declared owner on a hosted peer |
| [D51e](D51e-datasette-at-data-behind-the-same-sign-in.md) | A peer shows what it holds in Datasette, at /data, behind the same sign-in | Accepted — amended by D54 (a front page, readable views, ids as links) — extends D51 and D50 |
| [D54](D54-the-data-pages-say-what-they-show.md) | The data pages say what they show: a front page, readable views, ids as links, one page per entity | Accepted — amends D51e and D50 |
| [D55](D55-a-research-run-starts-from-one-prompt-and-leaves-what-it-learnt.md) | A research run starts from one prompt and leaves what it learnt for the next | Accepted — amends D46, D46b, D46c, D49 and D39; amended by D56 (a report is checked before it is recorded, and every URL it cites is accounted for) and D60 (the prompt asks what the run used) |
| [D56](D56-a-report-is-checked-before-it-is-recorded-and-every-url-accounted-for.md) | A report is checked before it is recorded, and every URL it cites is accounted for | Accepted — amends D55, D49, D16, D34 and D11b |
| [D57](D57-scottish-planning-from-the-councils-own-pages-and-a-public-site.md) | Scottish planning is read from the councils' own pages, never who wrote in, and a scope can be published as a public site | Accepted — amends D36c, D47 and D45c; amended by D58 (a page read recently is not read again; PlanIt places each application) and D59 (region is derived from the council by the pack's place list), and D62 (an elected representative is named for what they did in office; the site's titled-person check steps over the office holders it holds), and D64 (one planning importer reads every nation's portals and casework; `scottish-planning` is its old name), and D57b (an application with no known status is open for comment while its deadline lasts) |
| [D57b](D57b-an-application-with-no-known-status-is-open-while-its-deadline-lasts.md) | An application with no known status is open while its deadline lasts | Accepted — amends D57 |
| [D58](D58-read-a-page-once-place-each-site-and-quote-what-the-developer-says.md) | Read a page once, place each site on a map, and quote what the developer says it will build | Accepted — amends D57 and D39b; amended by D63 (one polite reader, `Visit.read`, for every web importer) and D64 (an application's own easting and northing places it too) |
| [D59](D59-an-outside-list-is-a-channel-and-how-much-of-it-we-hold-is-a-count.md) | An outside list is a channel, and how much of it we hold is a count | Accepted — amends D45c and D57; amended by D64 (England's and Wales's councils and postcodes are in the place lists) |
| [D60](D60-a-runs-usage-is-disclosed-by-whoever-ran-it-and-its-footprint-is-a-cited-range.md) | A run's usage is disclosed by whoever ran it, and its footprint is a cited range | Accepted — amends D55 and D47e |
| [D62](D62-an-elected-representative-is-named-for-what-they-did-in-office.md) | An elected representative is named for what they did in office, from the official record; nobody else is | Accepted — amends D57 |
| [D64](D64-one-planning-importer-reads-every-portal-and-casework-service-and-a-search-finds-candidates.md) | One planning importer reads every portal product and casework service, and a search finds applications as candidates | Accepted — amends D57, D58, D59 and D45c |
| [D66](D66-the-data-products-publish-nothing-kept-local-and-a-site-tells-what-its-scope-holds.md) | The data products publish nothing kept local, and a site tells what its scope holds | Accepted |
| [D66e](D66e-a-site-links-a-source-as-written-and-an-application-to-its-site.md) | A site links a source as it was written, and an application to its site | Accepted — extends D66 |
| [D66f](D66f-a-site-is-sectioned-as-its-pack-says-each-section-speaking-of-its-own-government.md) | A site is sectioned as its pack says, each section speaking of its own government | Accepted — extends D64 and D66 |
| [D66g](D66g-a-site-shows-forecasts-who-accepted-each-value-and-where-to-send-a-correction.md) | A site shows forecasts, who accepted each value, and where to send a correction | Accepted — extends D57, D58 and D66 |
| [D66h](D66h-a-value-partly-kept-local-is-shown-as-its-public-claims-say-it.md) | A value partly kept local is shown as its public claims say it | Accepted — extends D66 |
| [D66i](D66i-a-site-no-application-places-is-pinned-by-its-own-status.md) | A site no application places is pinned by its own status | Accepted — amends D58 and D66 |
| [D67](D67-a-brief-names-what-kg-accepts-and-a-property-named-for-a-relation-is-that-relation.md) | A brief names what kg accepts, and a property named for a relation is that relation | Accepted — amends D46b |
| [D67b](D67b-a-later-report-settles-an-open-candidate.md) | A later report settles an open candidate | Accepted — amends D45c and D59 |
| [D67c](D67c-an-outside-list-is-imported-matched-and-compared.md) | An outside list is imported from a file, matched, and compared | Accepted — extends D59 |
| [D67d](D67d-a-channels-brief-carries-only-the-decisions-that-bear-on-it.md) | A channel's brief carries only the decisions that bear on it | Accepted — amends D46b |
| [D68c](D68c-the-front-page-is-the-home-page-and-the-database-page-lists-tables.md) | The front page is `/`, grouped by pack; the database page is its tables | Accepted — amends D54 (where the front page is shown, and how it is laid out) |

## Build

| ID | Decision | Status |
| --- | --- | --- |
| [D22](D22-importers-are-packs-of-code-not-engine-features.md) | Importers are packs of code, not engine features | Accepted — extended by D31g (what an importer defers), D31 (batches are atomic) and D33e (what it reports instead of asking) |
| [D25](D25-the-politician-pack-is-split-in-two.md) | The politician pack is split in two | Superseded in part by D25b (politicians now run through every slice); Popolo stays parked |
| [D25b](D25b-both-packs-run-through-every-slice.md) | Both packs run through every slice | Accepted — supersedes the postponement in D25 |
| [D26](D26-repo-layout-install-and-test-strategy.md) | Repo layout, install and test strategy | Accepted — amended by D26b–D26f; amended by D69 (the config is `~/.analects/analects.yaml`) |
| [D26b](D26b-the-skill-is-guarded-by-a-drift-test.md) | The skill is guarded by a drift test | Accepted |
| [D26c](D26c-a-golden-session-is-not-enough-on-its-own.md) | A golden session is not enough on its own | Accepted |
| [D26d](D26d-a-golden-session-pins-its-own-date.md) | A golden session pins its own date | Accepted — amended by D26f (the clock is pinned too) |
| [D26e](D26e-golden-runners-must-open-their-read-connection-after-the-wri.md) | Golden runners must open their read connection after the writes | Accepted |
| [D26f](D26f-golden-sessions-pin-the-clock-too.md) | Golden sessions pin the clock, not just the read date | Accepted — amends D26d; amended by D26g |
| [D26g](D26g-a-pinned-clock-pins-the-date-too.md) | A pinned clock pins the date too | Accepted — amends D26f |
| [D29](D29-test-data-about-people-uses-fictional-people.md) | ~~Test data about people uses fictional people~~ | Superseded by D29b |
| [D29b](D29b-real-people-only-through-real-sources.md) | Real people, only through real sources | Accepted — supersedes D29 |
| [D30](D30-decisions-are-adrs-design-md-is-the-current-design.md) | Decisions are ADRs; DESIGN.md is the current design | Accepted |
| [D33e](D33e-an-import-merges-itself-and-says-what-it-skipped.md) | An import merges itself, and reports what a stricter policy would have asked | Accepted — extends D22 |
| [D35b](D35b-a-record-may-look-an-entity-up-without-being-allowed-to-cr.md) | A record may look an entity up without being allowed to create it | Accepted — extends D22 |
| [D35c](D35c-an-entity-one-record-created-can-be-used-by-the-next.md) | An entity one record created can be used by the next | Accepted — extends D22; clarifies D25a |
| [D43](D43-a-demo-is-an-investigation-run-through-the-real-cli.md) | A demo is an investigation, run through the real CLI, and tested | Accepted — amended by D65 (the demos are `examples/`, one investigation per data product) |
| [D47i](D47i-verify-is-the-ci-gate.md) | `kg bundle verify` is the gate a contribution passes before a person looks | Accepted — implements D47 (part 3); amended by D65 (CI installs kg from the public code, `KG_SOURCE`) |
| [D63](D63-one-polite-reader-for-every-web-importer-and-current-values-from-the-engine.md) | One polite reader for every web importer, and current values from the engine | Accepted — amends D58 and D61 |
| [D65](D65-kg-is-published-as-an-installable-tool-with-public-docs-and-nothing-private.md) | kg is published as an installable tool with public docs, and nothing private goes with it | Accepted — amends D43 (the demos are examples) and D47i (a dataset's CI installs kg from the public code); amended by D69 (kg is renamed Analects) D70 (it is published to PyPI from a GitHub release) and D71 (the public repository is named) |
| [D69](D69-kg-is-renamed-analects-and-the-old-names-keep-working.md) | kg is renamed Analects, and the old names keep working | Accepted — amends D26 (where the config lives) and D65 (the package, the command and the layout) |
| [D70](D70-a-github-release-publishes-analects-to-pypi-by-trusted-publishing.md) | A GitHub release publishes analects to PyPI by trusted publishing | Accepted — amends D65 (how the tool is installed) |
| [D71](D71-before-the-public-repository-the-agent-surface-is-read-from-the-cli-and-fixtures-keep-only-what-is-read.md) | Before the public repository: the agent surface is read from the CLI, and fixtures keep only what is read | Accepted — amends D28 (what `help --agent` lists) |

## Findings

Decisions forced by one real source rather than by the engine. Each pack's
`FINDINGS.md` summarises the ones about its sources.

| ID | Decision | Status |
| --- | --- | --- |
| [D36](D36-a-register-with-no-category-for-the-thing-you-are-looking.md) | A register with no category for the thing you are looking for is still the best evidence about it | Accepted |
| [D36c](D36c-the-national-planning-dataset-cannot-answer-this-question.md) | The national planning dataset cannot answer this question, so we do not pretend it can | Accepted — replaces the `uk-planning` bullet in the slice-9 plan; amended by D57 (Scottish applications are read from the councils' own portals) |
| [D37](D37-the-company-register-is-what-turns-a-name-into-a-node.md) | The company register is what turns a name into a node | Accepted — amended by D61 (the API now reads who controls each company; individuals are counted, never named) |
| [D38](D38-an-utterance-is-not-always-a-statement.md) | An utterance is not always a statement, and a skip is reported | Accepted — extends D22 |
| [D38c](D38c-two-offices-in-one-department-are-told-apart-by-the-sourc.md) | Two offices in one department are told apart by the source's own id | Accepted — closes a slice-8 gap |
| [D39c](D39c-an-aggregators-citation-is-parked-not-dropped.md) | An aggregator's citation is parked, not dropped | Accepted — closes the slice-5 gap |
| [D40e](D40e-the-register-is-imported-first.md) | The register is imported first | Accepted |
| [D61](D61-who-is-behind-a-company-is-its-chain-of-controlling-companies.md) | Who is behind a company is its chain of controlling companies, from the register; people are counted, never named | Accepted — amends D37; amended by D63 (the company pages read what the graph believes, as of the day the site is built) |
| [D62b](D62b-holyrood-publishes-every-vote-a-council-only-its-minute.md) | Holyrood publishes every member's vote as data; a council publishes its committee's vote only in a minute | Accepted |
| [D64b](D64b-england-and-wales-planning-is-a-handful-of-portal-products-and-three-casework-services.md) | England and Wales publish planning on a handful of portal products, and their casework on three services | Accepted |
| [D66b](D66b-placing-scotland-council-lists-and-the-us-product-what-the-sources-gave.md) | Placing Scotland, the councils' own lists, and the US product: what the sources gave | Accepted |
| [D66c](D66c-an-answer-to-a-screening-or-scoping-request-grants-nothing.md) | An answer to a screening or scoping request grants nothing | Accepted |
| [D66d](D66d-a-council-pages-withdrawals-decision-dates-and-neighbour-consultations.md) | A withdrawn application is withdrawn, a decision is dated by its decided date, and a neighbour's consultation names no authority | Accepted — extends D66c |
