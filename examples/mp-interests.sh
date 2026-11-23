#!/usr/bin/env bash
# One MP, five official sources, and the chain none of them states on its own.
#
# Karl Turner, MP for Kingston upon Hull East. Every fact below comes from a
# captured UK Parliament or Companies House record and every quote is verbatim
# in it. Nothing about him is written by hand (D29b).
source "$(dirname "$0")/_lib.sh"

step "1. Who he is, from the Members API" \
     "The company register goes in first (D40e), so that any company a later" \
     "record names resolves against one that already has its number."
analects import companies-house "$SOURCES/companies-house/basic-subset.csv" --published-at 2026-09-01
analects import parliament-member "$SOURCES/members-api/4030.json" --published-at 2026-09-21
analects brief "Karl Turner"

step "2. His party changed, and the graph kept both" \
     "Labour from 2010, Independent from 31 March 2026. Nothing was overwritten:" \
     "the old value has an end date, and the new one a start."
analects history "Karl Turner" party

step "3. What he has declared, from the Register of Members' Financial Interests" \
     "Five entries. One is a £3,000 donation, and the register names the donor by" \
     "company number — which is what lets the next step work."
analects import parliament-interests "$SOURCES/interests-api/4030-interests.json" --published-at 2026-09-21
analects get "Neil Hudgell Limited - £3,000.00"

step "4. The chain neither register states on its own" \
     "The Register of Interests does not describe the company. Companies House" \
     "does not mention the MP. The graph walks from one to the other in two hops," \
     "and the company's number is now confirmed by two unrelated registers."
analects path "Karl Turner" "NEIL HUDGELL LIMITED"
analects get "NEIL HUDGELL LIMITED"

step "5. On the day the money arrived" \
     "Received 10 January 2026, registered 22 January. Ask the graph what was true" \
     "on the 10th, and it answers from the dates the sources gave — not from" \
     "today's values. He was then a Labour MP, and the register held one older" \
     "declaration: the donation was received that day and declared twelve days" \
     "later, so on the 10th it is not yet there."
analects get "Karl Turner" --as-of 2026-01-10

step "6. What he said, from Hansard" \
     "Six contributions — and every one was made from the Chair. Keeping order is" \
     "not a statement of view, so none of them is stored, and the importer says so" \
     "rather than going quiet (D38)."
analects import hansard "$SOURCES/hansard/4030-spoken.json" --published-at 2026-09-22

step "7. How he voted, from Commons Votes" \
     "Each vote is a dated edge carrying how he voted, not a property that gets" \
     "overwritten by the next division."
analects import parliament-votes "$SOURCES/commonsvotes-api/4030-membervoting.json" --published-at 2026-09-22
analects get "Karl Turner"

step "8. And the whole graph, asked to prove itself"
analects audit

printf '\n%sWhat this showed:%s five official sources, none of which refers to\n' "$BOLD" "$OFF"
printf 'another, assembled into one record with every value traceable to its exact\n'
printf 'words. The donation to company link is a join no single source makes; the\n'
printf 'party change is history rather than an overwrite; and the six Hansard\n'
printf 'entries that are not statements are reported, not silently dropped.\n'
