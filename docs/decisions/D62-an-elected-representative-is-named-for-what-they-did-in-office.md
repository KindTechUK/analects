# D62 — An elected representative is named for what they did in office, from the official record; nobody else is

- **Status:** Accepted — amends D57
- **Date:** 2026-09-29
- **Origin:** slice 37. Campaigners scrutinising Scotland's data-centre proposals
  said they lacked how their representatives voted: the MSPs on Holyrood's
  moratorium motion (S7M-01177, 16 September 2026), and the councillors on the
  committees that decide each application.
- **Area:** surfaces

## Decision

- **Who is named: an office holder.** A person is named on a public page only if
  all three hold:
  - they are held with a `house` that is an elected office (`scottish_parliament`,
    `council`, `commons`, `lords`);
  - the person came from an official record or a listed register, and holds its id:
    `scottish_parliament_person_id` (data.parliament.scot),
    `democracy_club_person_id` (Democracy Club), or `parliament_member_id`;
  - what is published about them is an act of office, quoted from its record: a vote,
    a question, a motion, an answer.

  Everyone else stays unnamed, as before: residents who wrote in (D57), people with
  significant control (D61), and now council officers, applicants' agents and anyone
  who spoke at a committee.
- **Only what the office needs is read.** An MSP's photograph, birth date and gender,
  a councillor's address and email, and a losing candidate are dropped as each
  response is read. They reach no claim, event, capture or reads-log entry.
- **Each person is held as dated spells:** party, constituency, region or ward, and
  status. Each seat also carries its GSS code (`seat_code`, one per seat held). Names
  differ between sources ("Central Scot and Lothians West" at the Parliament, "Central
  Scotland and Lothians West" at MapIt); the code does not. A site is joined to who
  represents it by code.
- **A role is a seat held, not a `house`.** One person can hold a ward and a Holyrood
  seat at once, so each seat held now is a role, read from its code's prefix: S13 a
  ward (a councillor), S16 a constituency MSP, S17 a regional MSP.
- **A name never joins two registers.** A councillor named like someone already
  held without their Democracy Club id (an MSP who sat on a council, or another
  person of that name) is set aside as a question, with how to join them (add the
  id) or keep them apart (`separate:`, which passes the held person as
  `distinct_from` on the entity op). The first real run joined twelve councillors
  onto MSPs by name, among them one of two councillors, in different councils, who
  share the name of one MSP.
- **A site knows its seats.** `kg import areas` asks MapIt which ward, Holyrood
  constituency and region the site's point lies in. Each is a `derived` claim
  (`area_containing_point`) naming the point it came from.
- **A vote is quoted as it was taken.**
  - A Holyrood division is a `vote`: its reference, the words divided on (the
    motion's or the amendment's own), the Parliament's counts and stated result, and
    one `cast` per member who voted. "Not Voted" stores nothing.
  - A council committee's division is a `vote` `held_by` the committee, between a
    `motion` and an `amendment`. Each member's `cast` is `motion` or `amendment`, and
    the permit it decided is `decided_in` it, with its `decision_level`.
- **A minute is transcribed by a person or an agent, and checked by kg** (D16):
  `kg import committee-votes`.
  - The quote must be in the minute.
  - Every field must be in the quote.
  - Every name must be exactly one councillor of that council already held.
  - A quote naming a titled person who is not voting is refused.
  - The minute itself is read and never kept: only the quote is captured.
- **Who decides** an application is `permit.decision_level`: delegated, committee,
  full council, local review body, reporter or Ministers. It is read from the portal's
  own row, from a minute, or from a DPEA recall. Each reading is dated.
- **An act of office can name someone who holds none.** A motion that agrees with
  a company's founder, named by title, is shown by its reference, date, member and
  link, and its words are withheld on the page.
- **The site's last check still runs.** A titled person ("Mr A Name") refuses a page.
  Before it looks, the names of the office holders held, and the offices that read
  like a title ("Lord Provost"), are stepped over. A titled name of anyone else still
  refuses the page.
- **Where it shows:**
  - `representatives.html`, "How their representatives voted": each division in the
    order taken (Holyrood decides a motion's amendments before the motion, whatever
    agenda ids the data carries), what it was on (a motion after an agreed amendment
    is "as amended", and its lodged words are shown only as lodged), and each
    member's vote; the questions and motions
    that mention data centres, with their answers; each committee vote;
  - on a site page, "Who represents this site": its seats, who sits for them, and
    their votes held;
  - on an application page, who decides it and the committee's vote;
  - `sources.html` carries the Scottish Parliament Copyright Licence's attribution,
    Democracy Club's CC BY 4.0, and MapIt's Ordnance Survey and ONS notice.

## Why

- **A representative's vote is the point of the record.** Naming how a member voted
  is what the Parliament and the council publish their records for. Counting votes
  by party, as D61 counts controllers, would hide the one thing a constituent can act
  on.
- **The line is the office, not the person.** A councillor is named for the vote they
  cast on the committee, and the same minute's objector is not. What decides it is
  whether the words record an act of office.
- **The official record, and nothing else.** A representative reaches these pages
  only through the body's own record or a register compiled from its declarations.
  A news report can point at a vote; only the record names who cast it.
- **The site's backstop stays a backstop.** Removing the titled-person check for
  politics would let a resident named in a minute through. Stepping over only the
  names held as office holders keeps it working for everyone else.

## Alternatives

- **Counts by party on the site, names only in the local graph.** Rejected with the
  person: a campaigner needs to know how their own MSP and councillors voted.
- **Parse the minutes automatically.** Every council lays its minute out
  differently, and kg never reads with a model (D16). A transcription checked
  mechanically against the minute is exact where parsing would guess.
- **TheyWorkForYou for Holyrood votes.** It is an aggregator with a key and a 10-call
  daily limit; the Parliament's own data has every vote, with no key.
- **postcodes.io for the constituency.** It does not carry the 2026 Holyrood
  boundaries; MapIt does.
