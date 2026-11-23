# What the UK Parliament sources taught us

Decisions forced by one real source rather than by the engine. The ADRs are filed
under **Findings** in [`docs/decisions/`](../../../../../docs/decisions/README.md).

- **A member in the Chair is not making a statement**
  ([D38](../../../../../docs/decisions/D38-an-utterance-is-not-always-a-statement.md)).
  Hansard attributes procedural words ("Order.") to the member chairing the
  debate, marked `(in the Chair)`. The `hansard` importer skips them and reports
  the skip (`Record.skip`), rather than putting a chair on record as having spoken
  on the debate's topic.
- **Offices are told apart by the Members API's own ids**
  ([D38c](../../../../../docs/decisions/D38c-two-offices-in-one-department-are-told-apart-by-the-sourc.md)).
  "Opposition Whip" and "Opposition Assistant Whip", or two select committees,
  are near-identical names in one body. `parliament_post_id` and
  `parliament_committee_id` are external ids and discriminators, so they stop
  being proposed as duplicates on every import.
- **Holyrood publishes every member's vote as data; a council only in its
  minute**
  ([D62b](../../../../../docs/decisions/D62b-holyrood-publishes-every-vote-a-council-only-its-minute.md)).
  The Scottish Parliament's open data has each MSP's vote per division, with no
  key, a year at a time. The final division on a motion is on its words as
  amended, so each division is kept with the words it was on. A council committee's
  named vote exists only in its minute, and Democracy Club says who was elected, not
  who sits now.
- **A council's own list says who sits now; Democracy Club only who was elected**
  ([D66b](../../../../../docs/decisions/D66b-placing-scotland-council-lists-and-the-us-product-what-the-sources-gave.md)).
  Edinburgh, Aberdeenshire, Scottish Borders, and Argyll and Bute publish
  ModernGov's councillors-by-ward list as open XML. It names councillors in full
  ("Joanna" for "Jo", a married name added), so a name the list writes otherwise
  is not a leaver. Read on 1 October 2026, the lists end 15 spells that
  by-elections had filled.

Real people enter only through captured real sources with verbatim quotes (D29b).
An elected representative is named for what they did in office, from its record,
and nobody else is (D62).
