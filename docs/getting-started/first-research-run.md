# Your first research run

This walks the loop on captured pages, with no network: the same investigation
the [examples](../../examples/README.md) run end to end.

## 1. A claim, from a developer's own page

A developer's consultation page says what it will build. `analects check` reads the
page's text and the facts you extracted from it, checks every quote is on the
page, and says what is new, what contradicts what you hold, and what cannot be
matched — writing nothing:

```bash
analects check page.txt --source https://example.org/the-project \
   --type management_statement --mentions mentions.json --ops-out ops.json
analects write --ops ops.json        # stage them
analects review                      # what is waiting, and why
analects merge --all                 # under `confirm`, after you have looked
```

A figure that is reported everywhere but is not on this page is refused by name:
the page is the evidence, not the headline.

## 2. Ask the graph

```bash
analects brief "Ravenscraig"           # what we know, what needs attention
analects get "Ravenscraig"             # current values, each with its confidence
analects trace "Ravenscraig"           # every claim, its quote and its capture
analects get "Ravenscraig" --as-of 2026-01-01
```

## 3. Corroborate from a register

```bash
analects import companies-house basic-subset.csv
analects import neso-tec tec.json
analects brief "Ravenscraig"           # the grid queue now corroborates, or contests
```

A second, independent source raises confidence; a different value makes the
property contested, and both stay visible.

## 4. Leave it better

```bash
analects truth "Ravenscraig" --set "Two to six sentences: what it is, what changed, what is unknown."
analects defer "a fact you could not place" --reason no_site
```

Next time anyone — you or an agent — runs `analects brief`, it starts from here.

## Run the full examples

```bash
bash examples/uk-data-centres.sh     # from a clone
bash examples/mp-interests.sh
```

Next: [research with an agent](../guides/research-with-an-agent.md).
