# Examples

Two investigations, one per data product, run through the real `analects` CLI against
pages captured in `tests/golden/sources/` — no network, a fresh graph each time.
They are tested like the product (`tests/unit/test_demos.py`).

```bash
bash examples/uk-data-centres.sh     # from a clone, after `uv sync`
bash examples/mp-interests.sh
```

- **[`uk-data-centres.sh`](uk-data-centres.sh)** — a £3.9bn, 550 MW AI campus at
  Ravenscraig, as the press reports it, checked against four primary sources that
  do not know each other exist: the developer's page, the company register and the
  grid queue twice. The headline figure is refused because it is not on the page;
  the grid queue corroborates what the page does say; and it ends on the one
  question none of them can answer.
- **[`mp-interests.sh`](mp-interests.sh)** — one MP, five official sources: the
  Members API, the register of interests (with donors resolved by company number),
  Hansard and their voting record.

Set `ANALECTS_DEMO_DIR` to keep the graph an example builds.
