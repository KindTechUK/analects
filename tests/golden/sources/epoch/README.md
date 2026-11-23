# Epoch AI — AI Data Centers (subset)

Seven sites and their timelines, taken from Epoch AI's **AI Data Centers**
dataset and stored byte-for-byte so golden sessions replay offline.

| File | From |
| --- | --- |
| `data_centers.csv` | `https://epoch.ai/data/data_centers/data_centers.zip`, retrieved 2026-09-21 |
| `data_center_timelines.csv` | the same archive |

The full dataset holds 86 sites and 498 timeline rows; these seven were chosen
because between them they exercise a forecast row, a `#speculative` tag, an
energy company, a construction company, two sites that the resolver proposes as
each other, an organisation that the resolver proposes against another in the
same row, and two non-US sites — one of which has no address that parses to a
state, so nothing is invented for it.

The columns are Epoch's own; `src/analects/core/importers/epoch.py` documents how each
one is read.

## Licence and citation

Epoch AI's data is free to use, distribute and reproduce with credit, under the
[Creative Commons Attribution licence](https://creativecommons.org/licenses/by/4.0/).

> Epoch AI, 'AI Data Centers'. Published online at epoch.ai. Retrieved from
> <https://epoch.ai/data/ai-data-centers> [online resource].
