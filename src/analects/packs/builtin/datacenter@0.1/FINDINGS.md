# What the data-center sources taught us

Decisions forced by one real source rather than by the engine. The engine
decisions are in [`docs/decisions/`](../../../../../docs/decisions/README.md); these ADRs are filed
there under **Findings**, and this page is where to read them before working
with the source.

- **The GB connection queue has no data-center category**
  ([D36](../../../../../docs/decisions/D36-a-register-with-no-category-for-the-thing-you-are-looking.md)).
  NESO's TEC register is a generation taxonomy with one load category, `Demand`,
  and a data center normally shows up as `Demand;Energy Storage System`, named
  after its battery. `neso-tec` stores `Plant Type` as one claim per part, keeps
  the register's five statuses apart, and never writes a `for` edge to a site,
  because the register does not say which site a connection powers.
- **The national planning dataset is a four-authority pilot**
  ([D36c](../../../../../docs/decisions/D36c-the-national-planning-dataset-cannot-answer-this-question.md)).
  `planning.data.gov.uk` looked national, but four LPAs contribute and none of its
  four "data centre" rows is a data-center development. There is no
  `uk-planning` importer; planning documents come in through `analects check`.
- **Epoch cites primary documents; the importer keeps the citations**
  ([D39c](../../../../../docs/decisions/D39c-an-aggregators-citation-is-parked-not-dropped.md)).
  Every Epoch value is an aggregator's reading at 0.40. The `Selected Sources`
  column is parked on each site as an `unread_source` note, so the brief shows
  which primary document would lift a value out of Verify.
- **A site's representatives are found by its point, and joined by code**
  ([D62b](../../../../../docs/decisions/D62b-holyrood-publishes-every-vote-a-council-only-its-minute.md)).
  MapIt places a site's point in its ward and its 2026 Holyrood constituency and
  region, each with a GSS code; the Parliament and MapIt spell a region's name
  differently, and the code is what matches. A site with no point has no
  representatives until it is placed.

- **England and Wales publish planning on a handful of portal products, and their
  casework on three services**
  ([D64b](../../../../../docs/decisions/D64b-england-and-wales-planning-is-a-handful-of-portal-products-and-three-casework-services.md)).
  Idox holds most data-centre applications; Atrium (three skins, some behind a
  disclaimer), Agile (one JSON record per application) and Ocella most of the
  rest. The Planning Inspectorate's cases started before 2026 are only on its old
  portal; the national infrastructure register is one CSV, where the first data
  centre is registered as a generating station; PEDW draws its pages in the
  browser from data carried in the page. PlanIt's "Conditions" includes s73
  variations, which stay open.
- **Placing Scotland, England's other portals, and the US product**
  ([D66b](../../../../../docs/decisions/D66b-placing-scotland-council-lists-and-the-us-product-what-the-sources-gave.md)).
  Highland's portal names its council only in its header; East Lothian's summary
  is empty, and only its heading gives the reference and proposal. No
  data-centre application found in England is on Tascomi; NEC's portals refuse
  a reader that is not a named browser; North Lincolnshire runs its own portal.
  Epoch AI's export, the only source for most US sites, carries an address and
  no coordinates, and its quote is a whole CSV row.
- **An answer to a screening or scoping request grants nothing**
  ([D66c](../../../../../docs/decisions/D66c-an-answer-to-a-screening-or-scoping-request-grants-nothing.md)).
  Durham and Stockport answer a screening request with "EIA Not Required", and
  Greenwich answers a scoping request filed under `/EIA` with "Approve". The
  importer had read each answer as a permission.
- **A council's page: withdrawals, decision dates and neighbours' consultations**
  ([D66d](../../../../../docs/decisions/D66d-a-council-pages-withdrawals-decision-dates-and-neighbour-consultations.md)).
  Havering's Ocella page shows a withdrawn scoping request with a "Decided"
  date. A decision's date is on the page, so a status is dated by it.
  A neighbouring council being consulted is not the council that decides. Its
  record is any of these:
  - a reference ending `/ADJ`, `/ADJLPA` or `/NAC`, or Ealing's `…CONS`;
  - a proposal starting "Consultation on" or "Consultation from";
  - a proposal that says "Out of Borough Consultation" anywhere.
- **A re-read of a council page is dated by the reading**
  ([D49g](../../../../../docs/decisions/D49g-a-value-an-authoritys-page-shows-as-it-stands-is-dated-by-its-reading.md)).
  Comment counts, consultation and determination deadlines, and the decision
  level move, so each reading is dated by the day Analects read the page. No page
  prints that day. A re-read of 62 sites' applications once left 244 of 323
  proposals unclear for that reason alone.

The sweep channels this pack knows about (newsroom, trackers, local press, tax
abatements, TDLR, the grid queue, Epoch), with their playbooks and traps, are in
[`pack.yaml`](pack.yaml) under `discovery:` (D46).
