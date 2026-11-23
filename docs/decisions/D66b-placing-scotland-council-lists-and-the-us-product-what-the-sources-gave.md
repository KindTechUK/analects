# D66b — Placing Scotland, the councils' own lists, and the US product: what the sources gave

- **Status:** Accepted
- **Date:** 2026-10-01
- **Origin:** slice 40, the real runs behind the three data products
- **Area:** findings

## Decision

- **Scotland's unplaced sites.** Before this slice, 16 of the 42 sites in the
  Scottish scope had a point and 29 a council.
  - 15 of the 26 without a point have an application. Their portals were already
    in PlanIt's list, so PlanIt's 429 partway through slice 38's run was why they
    stayed unplaced. Three councils also serve applications from a second host
    PlanIt's list does not name (`eplanning.dumgal.gov.uk`,
    `publicaccess.eastdunbarton.gov.uk`, `eplanning.north-ayrshire.gov.uk`); they
    are now mapped to the same council.
  - Re-run on 1 October 2026, PlanIt placed 9 of them before answering 429
    again; three of its records publish no location, and the other five wait a
    day. With MapIt's council areas, 25 sites have a point and 35 a council.
  - 11 had no application held: operating sites and proposals known from the
    press. One, West Barns Mains, now has East Lothian's screening request. The
    rest can be placed only by a source that states a point (D58). PeeringDB's
    facility list for Great Britain (read 1 October 2026) has none of them with
    a point: Brightsolid Aberdeen is listed without coordinates, and the others
    are not listed.
- **Highland and East Lothian.**
  - Highland's portal uses Idox's WAM skin, which names its council only in the
    page header ("The Highland Council"), not in the summary table.
  - East Lothian's summary tab says "No details available". The application's
    reference, proposal and address are only in the page heading
    (`addressCrumb`: "25/00008/SCR | Green energy data centre and community
    renewable heat hub | Land South Of The A1 At West Barns Mains Dunbar").
- **The councils' own lists.**
  - Edinburgh, Aberdeenshire, Scottish Borders, and Argyll and Bute publish
    ModernGov's `GetCouncillorsByWard` openly, as XML. Each councillor carries
    their work address, telephone, email and photograph, and some a home address
    field and surgery details. None of it is read.
  - Edinburgh's list writes names in full or as married names: "Margaret Arma
    Graham", "Joanna Mowat", "Adam Nols-McVey". Ward titles are numbered and
    spaced: "Ward 15 - Southside / Newington". Scottish Borders writes
    "Jedburgh & District".
  - Read on 1 October 2026, the lists end 15 councillors' spells. Seven are in
    Edinburgh (including two who became MSPs in 2026 and were replaced at
    by-elections on 3 September), four in Aberdeenshire, three in Argyll and Bute
    and one in the Borders. Twelve are recorded. Argyll and Bute's server timed
    out on the run, so its three wait for a retry. South Kintyre's 2023 by-election winner is no longer
    on Argyll and Bute's list either, with no by-election since. That seat is
    left as it is.
  - No ModernGov list was found for the other eleven councils with by-elections
    since 2022.
- **England's other portals.**
  - None of the 708 PlanIt hits for England and Wales is on Tascomi.
  - NEC's portals (Hounslow, Runnymede, Hammersmith and Fulham) answer any
    reader that is not a named browser with an "unsupported browser" page, so
    they are reported, not read.
  - North Lincolnshire runs its own portal (`apps.northlincs.gov.uk`). It has one
    page per application, with a table of labelled cells, the application's
    grid reference, its documents, and comments that name who wrote in. The
    comments are never read. Its Elsham Wolds data centre park (PA/2025/643, an
    outline for a data centre park) was out for consultation until 6 October
    2026.
- **England's and Wales's sites.**
  - Of the 51 proposed groupings of PlanIt's large open candidates, 37 sites
    (32 in England, 5 in Wales) are recorded from their council's own page. Each
    is named by the researcher, with an `official_record` event quoting the page's
    address and the words that propose a data centre. They wait for review.
  - Six are within larger schemes and are recorded because their own words
    propose data-centre floorspace: Newham's Thameside West (a 64,203 sqm data
    centre building), Rufford Colliery (with up to 400 homes), Aston Martin F1's
    facility, Frieze Farm (34,000 sqm), Heyford Park (7,500 sqm among 9,000 homes)
    and Rover Way (an energy park and a data centre).
  - Swindon's and Rushmoor's outlines only permit B8 use "including data
    centres", so they stay open.
  - Leeds, Bradford and Selby did not answer, and eight sites are on portals
    with no reader (NEC, Arcus, Acolnet, and Ashfield's and Kettering's own).
    All of them stay open candidates.
  - The readers keep no address for Atrium or Ocella pages, since the importer
    attaches applications to sites already held. Their addresses were read from
    the page once more, by hand.
  - Leeds answered the next day, and a 38th site, Skelton Grange, was recorded.
  - Importing the sites' applications on 2 October 2026 found three more reader
    gaps:
    - Vale of Glamorgan's register is a fourth Atrium layout: a table of
      `label` cells, with the application named only in the page title.
    - West Northamptonshire's and Cherwell's titles repeat "Planning register |"
      before the council's name, so the council is the title's last part. Three
      applications merged the longer name before this was fixed.
    - Ealing writes the kind straight after the number ("253874FUL").
  - PlanIt, asked once every six seconds, answered 429 after 12 lookups with
    `Retry-After: 211`. kg waited the 211 seconds, asked once more, and was
    refused (403); a single request minutes later was answered. It is now asked
    once every 30 seconds.
  - MapIt names England's wards by the kind of council: district (`DIW`),
    London borough (`LBW`), metropolitan (`MTW`) wards, and Northumberland's
    electoral divisions (`UTE`). Only Scotland's unitary wards (`UTW`) were
    read until English sites were placed.
  - One Idox hosting address (46.249.197.178) serves Three Rivers,
    Buckinghamshire, Newham, Cardiff and Newport as well as six Scottish
    councils, so the 60-pages-a-day cap is shared by all of them.
  - Two refusals were overturned on appeal, both decided by Ministers on a
    recovered appeal: Abbots Langley (APP/P1940/W/24/3346061, 12 May 2025) and
    Woodlands Park, Iver (APP/N0410/W/24/3347353, 9 July 2025). Their cases are
    read from the Planning Inspectorate.
- **The US product.**
  - 88 US sites; 60 have a stated power, 15,837 MW in all.
  - Epoch AI's dataset is the only source for most of them. Its quote is the
    site's whole CSV row, so a page shows the part around the value. Each
    "worked out" status is derived from Epoch's dated satellite notes.
  - Epoch's export has an address and no coordinates, so no US site has a point.
  - One address ("5400 Prosperity Dr NW") tripped the titled-person check.
  - No kept-local value or private term reached any of the 94 pages.

## Why

The data products are launched from these runs. What each source turned out to
be, and what it would not give, is what the next person working on them needs.
