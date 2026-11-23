# D66g — A site shows forecasts, who accepted each value, and where to send a correction

- **Status:** Accepted — extends D57, D58 and D66
- **Date:** 2026-11-09
- **Origin:** a site about to be shown to a campaign group and journalists, read as they would read it
- **Area:** surfaces

## Decision

- **A figure only forecast is shown, and marked as a forecast.** The front page's
  site tables, its totals and the downloads read a site's size from its current
  values. Where none is held, they read its forecast (`standing = projection`) and
  label it "forecast", the word a site page already uses. Of several forecasts,
  the latest said (by its sources' dates, not the date it is for) is shown. The totals count the two
  apart ("N MW stated for X of Y sites", "M MW forecast for Z more"). `sites.csv`
  gains a `<property>_forecast` column for each size figure, and each GeoJSON
  feature gains `mw` and `mw_standing`. A forecast whose claim is kept local is
  left out, like any other value (D66).
- **A site says where a reader sends a correction.** `kg views export --site
  --contact <address or page>`, or `contact:` beside `title:` and `licence:` in the
  dataset's settings, puts one line on every page's footer and in the front
  page's lede. It asks the reader to name the page, the value and the source that
  shows it. A mail address is linked with `mailto:` and a web address as a link.
  With no contact the site still builds, and the export warns that a reader has
  nowhere to say a value is wrong.
- **A site says who accepted what.** The methods page becomes "How it was made".
  It opens with how the values were found, then counts the claims the pages quote
  by how each was last accepted, as the review log records it (D44). A value counts
  once it is quoted on a site or application page:
  - by a person;
  - one at a time, by id, by an AI agent;
  - one at a time, by someone kg did not record (a merge with no `--by`), never put
    down to an agent;
  - in a batch, under the write policy;
  - by an importer;
  - or before the log recorded who, or released with its entity.

  The cost of making it (D60) follows, unchanged. The front page links it in one
  line.

- **Two slips found filling the map, fixed with it.**
  - A grid reference is read as the Planning Portal's form writes it ("Easting (x)
    510283 Northing (y) 179469"), as "NGR: 503477, 180470", run together
    ("SP492115"), and with the square's number beside its letters ("TQ (51) 04273
    83251").
  - An application whose `for` this site was later retracted belongs to another
    site, and no longer places this one (D58). One site had its point derived
    again from an application moved to its neighbour.

## Why

A reader comparing data centres compares their size. Most sites in planning have
only the size the developer forecasts, so a front page that showed current values
alone showed 11 of 169 UK sites' megawatts, and hid most of the large ones.

A public page about named companies and councils will be disputed. Every value
already carries its quote and link, but a reader who finds one wrong needs
somewhere to say so.

The same reader will ask how it was made. Most of the work was done by AI agents,
and the review log already records which values a person accepted and which an
agent or a rule let through. Saying so plainly, in counts, is more honest than a
general statement, and it is generic: any scope's site reads it from its own log.

## Alternatives

- **Show forecasts only on site pages.** That was the behaviour before this
  decision. Rejected: the front page and the downloads are where sites are
  compared.
- **A contact in the pack.** Rejected: the contact belongs to whoever publishes
  the site, not to the domain.
