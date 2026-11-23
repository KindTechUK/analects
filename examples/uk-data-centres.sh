#!/usr/bin/env bash
# The UK data centre investigation, start to finish.
#
# The BBC and the Scottish press report a £3.9bn, 550MW AI data campus at
# Ravenscraig, with a grid agreement already secured. This demo asks four
# primary sources — none of which knows the others exist — what they can
# actually confirm, and ends on the one question none of them can answer.
source "$(dirname "$0")/_lib.sh"

step "1. The claim, from the developer's own consultation page" \
     "Every headline says 550MW and £3.9bn. We read Apatura's page, extract three" \
     "facts with their exact words, and let \`analects check\` verify each quote before" \
     "anything is written. Watch the £3.9bn: it is real, it is reported everywhere," \
     "and it is not on this page — so it is refused (hard rule 6)."
analects check "$SOURCES/apatura/ravenscraig-the-project.txt" \
   --source https://consult.apatura.energy/ravenscraig/the-project \
   --type management_statement --published-at 2026-09-22 \
   --mentions "$DEMOS/data/ravenscraig-mentions.json" --ops-out "$WORK/ops.json"
analects write --ops "$WORK/ops.json"
analects merge --all
analects get Ravenscraig

step "2. A developer's own page is one source. Now the registers." \
     "The company register goes in first (D40e): every name the grid queue uses" \
     "then resolves against a company that already has its number."
analects import companies-house "$SOURCES/companies-house/basic-subset.csv" --published-at 2026-09-01
analects import neso-tec "$SOURCES/neso/tec-apatura.json" --published-at 2026-09-22
analects import neso-tec "$SOURCES/neso/tec-newarthill.json" --published-at 2026-09-22

step "3. What Apatura actually holds in the grid queue" \
     "Eighteen connections — batteries, filed under Energy Storage. None is called" \
     "Ravenscraig, and the queue has no category for a data centre at all (D36)."
analects query --type interconnection_request --where "customer ~ APATURA"
analects get "APATURA BATTERY LTD"

step "4. The page says the campus connects at Newarthill. Who holds Newarthill?" \
     "Two connections, and neither is held by a company called Apatura."
analects query --type interconnection_request --where "connection_site ~ Newarthill"
analects get "SPV GPC 3 LTD"

step "5. The false friend, and the better clue" \
     "SPV GPC 3 shares Apatura's registered office. So do 61 of the 67 companies" \
     "in this extract — which was cut to include unrelated tenants on purpose — and" \
     "over nine hundred in the full register: it is a serviced office. An address" \
     "is not a relationship (D37b). The register's own rename history is better" \
     "evidence: Apatura's companies were renamed out of 'GPC'."
analects_count query --type organisation --where "registered_office ~ WA14 2DT"
analects query --type organisation --where "aliases ~ GPC"

step "6. Ask the graph directly" \
     "Is the campus connected to either Newarthill connection? Is SPV GPC 3 an" \
     "Apatura company? The graph walks every edge it believes and says no — and" \
     "says how hard it looked."
analects path Ravenscraig "SPV GPC 3 LTD"
analects path "SPV GPC 3 LTD" "APATURA BATTERY LTD"

step "7. The answer is 'not proven', with the document that would prove it" \
     "Ownership is not in the free Companies House product. The Persons with" \
     "Significant Control register would settle it. Until someone reads it, the" \
     "question is parked on the campus, where the next session will see it."
analects defer "Which grid connection is Ravenscraig's? Apatura says it secured a NESO agreement in June 2025 and will connect at Wishaw and Newarthill. The TEC register has nothing named Ravenscraig; the two Newarthill connections are held by SPV GPC 3 Ltd and Dalzell (Newarthill) Ltd. SPV GPC 3 carries the GPC prefix Apatura's companies were renamed out of, which suggests but does not prove common ownership. Settle it from the PSC register." \
   --reason missing_entity --entity Ravenscraig \
   --source https://consult.apatura.energy/ravenscraig/the-project
analects truth Ravenscraig --set "Announced 550MW AI data campus at Ravenscraig with a 150MW battery; the only source is the developer's own consultation page. The widely reported £3.9bn is not on that page. Apatura says it holds a NESO grid agreement connecting at Wishaw and Newarthill, but the TEC register shows no connection under that name, and the two Newarthill connections are held by companies the free register cannot tie to Apatura. Not proven either way; the PSC register would settle it."
analects merge --all
analects brief Ravenscraig

step "8. And the whole graph, asked to prove itself" \
     "Every quote still present in the archive, every quote pointing at a passage."
analects audit

printf '\n%sWhat this showed:%s the press story rests on one source, the developer.\n' "$BOLD" "$OFF"
printf 'Three registers confirm the company, its eighteen batteries and two\n'
printf 'Newarthill connections held by other names — and cannot connect any of\n'
printf 'them to the campus. That gap is the story, and the graph says exactly\n'
printf 'which document would close it.\n'
