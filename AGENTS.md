# Working on Analects

For anyone, person or agent, changing this repository. To *use* Analects for
research, read [`skills/analects/SKILL.md`](skills/analects/SKILL.md) instead.

## Read first, in this order

1. [`docs/project/roadmap.md`](docs/project/roadmap.md): where the build stands, the definition of done, the roadmap.
2. [`docs/reference/design.md`](docs/reference/design.md): what is true now.
3. [`docs/decisions/README.md`](docs/decisions/README.md): every decision and what replaced it.
   Code, tests and commits cite ADR ids (D6a, D44c, …), so look one up before
   changing the behaviour it describes.
4. [`docs/project/backlog.md`](docs/project/backlog.md): known gaps. Check it before reporting something as new.

## Commands

```bash
uv sync                                   # install
uv run pytest                             # everything, across all cores: a few minutes (-n0: one process)
uv run pytest tests/unit/test_docs.py     # doc lint only, instant
uv run analects schema test                     # packs load and fixtures are well formed
uv run python scripts/adr_index.py        # regenerate the ADR index after any ADR change
uv run python scripts/cli_reference.py    # regenerate docs/reference/cli.md after any CLI change
uv run analects help --agent                    # the live command surface
uv run --extra docs mkdocs serve          # the docs site, locally
uv run python scripts/release_check.py    # nothing private or personal in the tree
```

`graph.db` is the local graph. It is git-ignored and may hold private work: never
commit it, and back it up before any migration (`graph.db.bak-*` is ignored too).
A dataset (`analects dataset init`) is plain files meant to be shared; a rebuilt graph
is written with `analects rebuild --into <new file>`, never over `graph.db`.

## How a change is made

Work goes in **slices**. Each slice is a vertical cut from the pack YAML, through
the core, out through both the CLI and its MCP op. Each gets its own branch and
a PR against `main`. A slice is done when it meets the definition of done in
`docs/project/roadmap.md`:

- **Both packs.** A golden session per pack (`tests/golden/`), plus an end-to-end
  run through the real CLI and a live MCP server on the data-center pack and the
  politician pack.
- **Read the golden output before approving it.** A golden that changed is a
  claim about behaviour. Check it line by line; never re-approve blindly.
- **`SKILL.md` lists only commands that exist.** A drift test checks it against
  `analects help --agent`.
- **Docs change in the same commit as the code.** Record the decision as an ADR,
  correct `docs/reference/design.md`, and put any gap found and not fixed in `docs/project/backlog.md`.

## Decisions: ADRs, and proposals

- **An accepted ADR is never rewritten.** To change one, write a new ADR and mark
  the old one `Superseded by` / `Amended by`. A retired passage may be struck
  through with a pointer, but never deleted. The only permitted edits to an
  accepted ADR are its status line, its area, repairing text that was lost
  in transcription, marked as such, and redacting proprietary or personal
  material for a public release, marked "[redacted — D65]" (D65).
- **A large change starts as a proposal.** Open a PR adding an ADR with
  `Status: Proposed`. It must say what problem it solves, give the alternatives
  it rejects with the reasons, and list its open questions. It is discussed on
  the PR. The ADR becomes `Accepted` in the slice that builds it, which may
  accept it in parts (D47 → D47b, D47c, …). D47 is the example.
- An ADR about one real source rather than the engine goes under
  `Area: findings`. Summarise it in that pack's `FINDINGS.md`.
- `tests/unit/test_docs.py` fails on:
  - a dead link anywhere in the repository's markdown;
  - a missing status;
  - a status that names an ADR that doesn't exist;
  - a stale index;
  - a decision that starts mid-sentence;
  - a wrong importer count in `docs/reference/design.md`.

## Rules about data

- **Every stored value cites a source:** a locator, a verbatim quote, and a
  capture of the text. The engine's six hard rules are in `docs/reference/design.md` §1. Do not
  weaken one to make a test pass.
- **Real people appear only through captured real sources, quoted verbatim**
  (D29b). Invented scenarios use invented people and invented names.
- **Proprietary material stays local.** A list or document a user says is
  proprietary may be used only as a `--local-only` channel in their own local
  graph. Its rows, names and wording never go into a commit, a PR, an ADR, a
  golden, a test, a pack or a doc. Notes written about it are rows of the graph:
  keep them out of any dataset with `analects keep-local <id> --why`, and list its telltale
  words under `private_terms:` in analects.yaml so an export refuses to carry them (D47f).
- **Fetching is off by default** (D39). A test must never touch the network:
  captured sources live in `tests/golden/sources/`.

## Running as an agent

Name yourself when you write to a graph: `ANALECTS_AS=/<your-name> analects …` (or
`analects --as <handle>/<your-name> …`). Your work then lands in a changeset of its own
that a person can review, merge or reject as one piece (D47b). Tests pin
`ANALECTS_AS=tester`, and goldens use `analyst`, so no output depends on who runs them.

## Contributing to a shared dataset

A dataset with a `contributors.yaml` is shared: sign your bundles (`analects keys init`),
run as your listed agent name with a scope, `analects pull` before you work and export
when a piece of work is done, and open a pull request. CI runs `analects bundle verify`;
fix what it names rather than working around it. Only maintainers decide what the
dataset asserts (D47h). Claim a channel before you sweep it (`analects sweep brief
--claim`) and leave one someone else holds; sweep only scopes the dataset shares
and you are listed for (D47l–n). When the dataset names a hosted peer (`peer:` in
`dataset.yaml`), sign in to it once with `analects peer login`: claims, and refresh
tasks, are then held there for everyone (D51c). Running a peer is
[`docs/guides/host-a-peer.md`](docs/guides/host-a-peer.md).

## Git

- **One branch per slice.** Don't commit to `main`.
- **Stacked PRs:** retarget a PR to `main` before merging the PR beneath it, and
  don't delete a branch that another open PR uses as its base. Deleting a base
  closes the PR on top of it, and GitHub won't let you reopen it.
- **Commit messages** say what the slice makes possible and cite the ADRs it adds.
