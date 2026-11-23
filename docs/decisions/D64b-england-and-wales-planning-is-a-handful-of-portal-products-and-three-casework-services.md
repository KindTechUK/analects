# D64b — England and Wales publish planning on a handful of portal products, and their casework on three services

- **Status:** Accepted
- **Date:** 2026-09-30
- **Origin:** slice 38, reading the sources for data centres in England and Wales
- **Area:** findings

## Decision

- **Portal products, by council** (PlanIt's list of authorities, 30 Sep 2026):
  - **England:** Idox 178 (and a few in combination), Atrium 35, bespoke 32,
    Tascomi 19, Arcus 15, Agile 13, NEC 12 (EnterpriseStore and Planning Explorer),
    Ocella 6, Civica's JSON register 4, others 7, none listed 55.
  - **Wales:** Idox 10, Agile 4, Arcus 3, Tascomi 3, Atrium 2, and one each of the
    rest.
- **The applications themselves.**
  - PlanIt's search for "data centre" since 2023 found 818 hits in Great Britain.
  - Of those, 171 are substantive (a proposal, not a condition or an amendment,
    medium or large). By product: 102 on Idox, 15 on Acolnet (Central
    Bedfordshire, nearly all conditions of one outline), 14 on Agile (Slough,
    Old Oak and Park Royal), about 10 on Atrium, 9 on Ocella (Hillingdon,
    Havering), 7 on Arcus, 2 on NEC.
  - Idox, Atrium, Agile and Ocella hold about four in five of them.
- **Idox in England reads as in Scotland**, with its own words:
  - an outline's suffix (OUT, OUTM, OUTEIA…);
  - "Latest Consultation Expiry Date", the last consultation to close;
  - an applicant who is a person, which is not read (Thurrock's).
  - Thurrock's hybrid application for Arena Essex had 969 comments, 967 of them
    objections.
- **Atrium has three skins.**
  - The first writes `div` rows. The second writes a `dl`, and gives the easting and
    northing. The third writes a `dl` whose labels carry small print, puts the
    proposal only in its heading, and opens documents in the browser with no link.
  - Each skin names its fields differently ("Date Received", "Received",
    "Application Received Date").
  - Some registers show a disclaimer first. It is a form posting either to
    `/Disclaimer/Accept?returnUrl=…` or, with an anti-forgery token, to
    `/Disclaimer/AcceptDisclaimer`.
  - A register may not name its council at all (Redcar's says "Redcar and
    Cleveland"), so no council is claimed.
  - Its neighbours tab lists residents' addresses, and is never read.
- **Agile's pages are drawn from one JSON record per application.**
  - The record is `planningapi.agileapplications.co.uk/api/application/<id>`, asked
    with `x-client` (the council), `x-product: CITIZENPORTAL` and `x-service: PA`.
  - The record carries the applicant's, the agent's and the case officer's names,
    emails and telephone numbers; none is read.
  - Its easting and northing are often empty, so PlanIt places the application.
- **Ocella** is one page. Its neighbours row carries the day comments are due
  ("Consultation Started : 31-03-25, Comments Due : 02-05-25").
- **The Planning Inspectorate's appeals are on two services.**
  - A case started before 2026 is on the Appeals Casework Portal, and is not on the
    new service (a case number returns "Page not found").
  - The new service's case page is `/comment-planning-appeal/appeals/<reference>`,
    and its code is public (`Planning-Inspectorate/appeal-planning-decision`). Its
    search by postcode lists each appellant by name, so only the case page is read.
  - The Poyle data centre's appeal (APP/J0350/W/25/3366043) was allowed after an
    inquiry, decided 10 June 2026.
- **The national infrastructure register is one CSV** (`/api/applications-download`,
  Open Government Licence), with every project's stage and dates, easting and
  northing.
  - The first data centre on it is SDC M40 Campus (EN0110030), registered as a
    generating station (EN01) for its gas-fired energy centre. It is at
    pre-application, expected in January 2027.
  - The other two schemes directed into the regime were not on the register on 30
    September 2026.
- **PEDW's portal is drawn in the browser.** Its case page (`/en/achos/<reference>`)
  carries the case's data in the page itself, in English and Welsh.
  - Its records name an appellant by first and last name, which are not read.
  - The Global Centre of Rail Excellence's data centre (Powys, CAS-05134-C8C9N9) is
    registered as a Development of National Significance. The register notes it
    will be submitted as a Significant Infrastructure Project under the
    Infrastructure (Wales) Act 2024, a regime in force from 15 December 2025.
- **PlanIt's search is loose and its kinds are coarse.**
  - "Conditions" includes variations of conditions (s73), which are new permissions.
  - "Amendment" includes both non-material amendments and certificates of
    lawfulness.
  - Its list of authorities gives each council's GSS code (and so its nation) and
    its portal's product.
- **The first real search** (30 Sep 2026, "data centre", "data center" and
  "datacentre" since 2023):
  - 833 hits in all. 708 were in England or Wales and became candidates; the other
    125 were only counted.
  - England: 647, of which 247 were excluded as not a proposal and 400 left open (69
    of them large). Wales: 61, of which 18 were excluded and 43 left open (5 large).
  - By portal, England's are on Idox 290, Ocella 107 (mostly small works on
    Hillingdon's existing data centres), Acolnet 102 (Central Bedfordshire's
    conditions), Arcus 30, Atrium 30, Agile 18 and NEC 14.
  - Among the large open candidates are fourteen reserved matters under one
    housing outline in Central Bedfordshire. "Data centre" is in the outline's own
    words, so a person reads one before excluding them.
