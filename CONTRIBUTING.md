# Contributing

Thanks for wanting to help. Analects is a research tool with strict rules about
evidence and about people, so a few things matter more here than in most
projects.

## Ways to help

- **Use it and tell us what broke.** An issue with the command you ran, what you
  expected and what happened is the most useful thing there is.
- **Add a source.** Most of analects' value is in its importers and packs: a reader for a
  register, a planning portal, a parliament's open data. See
  [writing a pack](docs/guides/write-a-pack.md) and the importers in
  `src/analects/core/importers/`.
- **Contribute research to a shared dataset.** Datasets are their own repositories;
  see [share a dataset](docs/guides/share-a-dataset.md).
- **Fix a gap** in the [backlog](docs/project/backlog.md). Rows marked with a slice
  are planned; most others wait for a second real case before anything is built.

## Setting up

```bash
git clone <this repository> && cd <it>
uv sync --python 3.13 --extra docs  # the Python version CI runs
uv run pytest                       # the whole suite, across all cores: a few minutes
uv run analects schema test               # the packs load
```

## How changes are made

[`AGENTS.md`](AGENTS.md) is the full set of rules, for people and agents alike. The
ones that most often surprise a first contribution:

- **Every stored value cites a source** — a locator, a verbatim quote and a capture.
  Don't weaken one of the six hard rules to make a test pass.
- **Tests never touch the network.** Captured pages live in `tests/golden/sources/`,
  cut down to what a reader reads.
- **Real people appear only through real sources, quoted verbatim.** Invented test
  scenarios use invented people. Never put a member of the public's name or address
  in a fixture, a test, a doc or a commit.
- **A golden session that changed is a claim about behaviour.** Read every changed
  line before you re-approve it (`UPDATE_GOLDEN=1`).
- **Docs change with the code.** A decision is an ADR in `docs/decisions/`; what is
  true now is `docs/reference/design.md`.

Open a pull request against `main`. CI runs the tests, the docs build and the
release check.

This repository takes pull requests from anyone. A dataset does not: it takes
signed bundles only from the contributors its `contributors.yaml` lists, and only
its maintainers decide what it asserts (D47h). Public contribution to a dataset
is not planned.

## Releasing

Set `version` in `pyproject.toml` and merge it to `main`. Then publish a GitHub
release tagged `v<version>`. The `release` workflow tests, builds and uploads to
PyPI by trusted publishing; there is no token to hold (D70).

## Licence

By contributing you agree that your contribution is licensed under the
[Apache License 2.0](LICENSE). Data you contribute to a dataset is under that
dataset's licence (CC-BY-4.0 unless it says otherwise).
