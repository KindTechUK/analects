# D48c — A dismissed gap stays dismissed until the entity changes

- **Status:** Accepted — its rows travel like the sweep log (D47m)
- **Date:** 2026-09-25
- **Origin:** slice 25 build
- **Area:** writes

## Decision

- **`kg gaps dismiss <entity> <rule> [--property P] --why "…"`** records that a
  finding does not apply, and why.
  - `--why` is required.
  - It is refused unless the entity has that finding now. A dismissal answers a
    finding; it does not pre-empt one.
- **A dismissal hides its finding until the entity changes**: until a claim or
  relation about it (or about an entity merged into it) is merged after the
  dismissal. Then the finding comes back, marked "dismissed by X on D; the
  entity has changed since".
- **Dismissals are part of their writer's changeset.** They travel in its bundle
  and load as they are, like sweeps and candidates (D47m). One whose entity is
  kept local stays local (D47f).

## Why

OpenStreetMap's Osmose works this way: a false positive stays hidden until the
object changes. A permanent dismissal goes stale silently. The county that "is
not public yet" becomes public, and nothing says so. One that returns on every
run is ignored. Tying it to change hides it exactly as long as the reason can
still hold.

It travels because the point is not to ask twice. A dismissal made in one graph
and not shared would be made again by everyone who pulls the dataset.

## Alternatives

- **Dismiss until a date.** Arbitrary, and it returns whether or not anything is
  new.
- **Dismiss for good, and undo by hand** (KeepRight's "false positive"). Nothing
  ever brings it back, and that is the problem this avoids.
- **Local only.** Every contributor dismisses the same false alarms again.
