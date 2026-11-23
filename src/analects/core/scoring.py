"""Confidence: how much to believe a value (D6, D6a).

Computed on read, never stored. Change the weights in analects.yaml and every answer
changes with them; nothing needs migrating.

    weight   = domain trust, else the source type's weight
             × 0.7 if the quote was never checked against the source text
             × 0.5 if the claim is `rumoured`
             × (lowest input score) if `derived` and its inputs come from
               elsewhere; just the lowest input score if they share its source

    score    = 1 - ∏(1 - weight) over INDEPENDENT sources

Age is NOT disbelief (D6e). An old official record that someone is an MP is as
reliable as the day it was published; it is merely stale, and staleness is
flagged for re-checking rather than subtracted from confidence. (Slice 1 faded
weights with age; politicians showed that turns long-lived facts into 2%
belief, and the supersede rule already lets any well-supported update through.)

Independent means different publisher domains AND quotes that are not
near-duplicates: an AI rewrite of one story is one source, not two.

Recency does not win on its own. A newer value replaces the current one only if
it clears `supersede_threshold` or has two independent sources; otherwise it is
kept as an UNVERIFIED UPDATE and surfaced for checking rather than believed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from rapidfuzz import fuzz

from ..packs.loader import PropertySpec
from .config import Config
from .sources import normalise_text
from .store import Row, Store, clock_date
from .values import date_bounds, end_bound, parse_date, start_bound


@dataclass
class Evidence:
    """One claim with the event and source behind it."""

    claim: Row
    event: Row
    source: Row

    @property
    def domain(self) -> str:
        return self.source.domain

    @property
    def quote(self) -> str:
        return self.event.quote

    @property
    def recorded_at(self) -> str:
        return self.claim.recorded_at


@dataclass
class ScoredValue:
    """One distinct value for a property, with everything supporting it."""

    stored: dict
    evidence: list[Evidence] = field(default_factory=list)
    score: float = 0.0
    independent_sources: int = 0
    firm_score: float = 0.0          # from non-rumoured evidence only
    firm_sources: int = 0

    @property
    def kinds(self) -> set[str]:
        return {e.claim.kind for e in self.evidence}

    @property
    def newest(self) -> str:
        """When this value most recently became true (valid time)."""
        return max(effective_date(e.claim) for e in self.evidence)

    @property
    def newest_dated(self) -> str:
        """The latest date a source gave for this value starting, as a day (D52).

        Only claims that give a date count: an undated restatement of an old
        stage says nothing about when it began, and ranking it by the day it was
        recorded would put it after the stage that replaced it. Falls back to
        record time when no claim gives a date.
        """
        dated = [start_bound(e.claim.get("valid_from") or e.claim.get("period"))
                 for e in self.evidence
                 if e.claim.get("valid_from") or e.claim.get("period")]
        return max(dated) if dated else start_bound(self.newest_recorded)

    @property
    def newest_recorded(self) -> str:
        """When we most recently LEARNED this value (record time).

        This is what ranks candidates for `current`: an 8-K published in March
        describing a handover effective 1 January is better information about
        today than a filing from 10 January, even though its valid_from is
        earlier. Ranking by valid time alone got this backwards.
        """
        return max(e.claim.recorded_at for e in self.evidence)

    @property
    def ended(self) -> tuple[str, str] | None:
        """(date, "on" | "by") when a source said this value stopped (D52).

        The earliest ending wins. An ending is ignored if some claim in the
        group starts after it: the value held again, later.
        """
        ends = sorted((end_bound(e.claim.get("valid_to")), e.claim.get("valid_to"), e.claim.get("ended"))
                      for e in self.evidence if e.claim.get("ended"))
        if not ends:
            return None
        first = ends[0][0]
        if any(start_bound(e.claim.get("valid_from")) > first for e in self.evidence
               if not e.claim.get("ended") and e.claim.get("valid_from")):
            return None
        return ends[0][1], ends[0][2]

    @property
    def newest_start(self) -> str:
        """`newest` as a day, so partial dates compare by what they cover."""
        return max(start_bound(effective_date(e.claim)) for e in self.evidence)

    def expired(self, on: date) -> bool:
        """True when every claim behind this value has stopped applying, or a
        source said it ended before `on`."""
        if self.ended and end_bound(self.ended[0]) < on.isoformat():
            return True
        for ev in self.evidence:
            valid_to = ev.claim.get("valid_to")
            if not valid_to or end_bound(valid_to) >= on.isoformat():
                return False
        return True

    def not_yet(self, on: date) -> bool:
        """True when no claim behind this value has started applying yet.

        The mirror of `expired` (D32). A value dated forward is not current: a
        site whose second building is operational from 2027 is not operational
        today, whatever the claim says.
        """
        for ev in self.evidence:
            valid_from = ev.claim.get("valid_from")
            if not valid_from or start_bound(valid_from) <= on.isoformat():
                return False
        return True

    @property
    def domains(self) -> list[str]:
        return sorted({e.domain for e in self.evidence})

    @property
    def is_rumour_only(self) -> bool:
        return self.kinds == {"rumoured"}


def effective_date(claim: Row) -> str:
    """When the claim's value starts being true, else when it was recorded."""
    return claim.get("valid_from") or claim.get("period") or claim.recorded_at


def load_evidence(store: Store, claim: Row) -> Evidence:
    event = store.get("events", claim.event_id)
    source = store.get("sources", event.source_id)
    return Evidence(claim, event, source)


def weight(ev: Evidence, cfg: Config, prop: PropertySpec | None, today: date,
           inputs: tuple[list[float], bool] | None = None) -> float:
    weights = cfg.get("source_weights", default={})
    domains = cfg.get("domains", default={}) or {}
    w = domains.get(ev.domain, weights.get(ev.source.source_type, 0.3))

    if not ev.event.quote_verified:
        w *= cfg.get("scoring", "unverified_quote_factor", default=0.7)
    if ev.claim.kind == "rumoured":
        w *= cfg.get("scoring", "rumoured_factor", default=0.5)
    if ev.claim.kind == "derived" and inputs and inputs[0]:
        # A derivation is only as good as its weakest input. With no inputs
        # named (an `inferable` edge resolved from a name, say) the claim
        # stands on its own source; the write path already warned about it.
        scores, self_sourced = inputs
        if self_sourced:
            # The derivation cites the same source as the values it was computed
            # from, so that source's weight is already inside those scores.
            # Multiplying by it again charges one source twice, which read as
            # "16% confident" for arithmetic on a figure we were 40% confident
            # in (D7d).
            w = min(scores)
        else:
            w *= min(scores)
    return w


def fade(ev: Evidence, cfg: Config, prop: PropertySpec | None, today: date) -> float:
    """Retired from scoring (D6e); kept for callers that want a decay curve."""
    if prop is None or not prop.max_age:
        return 1.0
    try:
        value, precision = parse_date(ev.recorded_at[:10])
        recorded = date_bounds(value, precision)[0]
    except ValueError:
        return 1.0
    age = (today - recorded).days
    if age <= prop.max_age:
        return 1.0
    halflife = prop.max_age * cfg.get("scoring", "fade_halflife_multiple", default=1.0)
    return 0.5 ** ((age - prop.max_age) / halflife) if halflife else 1.0


def independent(evidence: list[Evidence], cfg: Config) -> list[list[Evidence]]:
    """Group evidence that is not independent: same domain, or echoed wording."""
    threshold = cfg.get("scoring", "echo_similarity", default=0.9) * 100
    groups: list[list[Evidence]] = []
    for ev in evidence:
        for group in groups:
            if any(_same_source_or_echo(ev, other, threshold) for other in group):
                group.append(ev)
                break
        else:
            groups.append([ev])
    return groups


def _same_source_or_echo(a: Evidence, b: Evidence, threshold: float) -> bool:
    if a.domain == b.domain:
        return True
    return fuzz.ratio(normalise_text(a.quote), normalise_text(b.quote)) >= threshold


def combine(evidence: list[Evidence], cfg: Config, prop: PropertySpec | None,
            today: date,
            input_scores: dict[str, tuple[list[float], bool]] | None = None
            ) -> tuple[float, int]:
    """Noisy-OR over independent groups; the best weight within each group."""
    groups = independent(evidence, cfg)
    product = 1.0
    for group in groups:
        best = max(weight(ev, cfg, prop, today,
                          (input_scores or {}).get(ev.claim.id)) for ev in group)
        product *= (1 - min(max(best, 0.0), 0.99))
    return 1 - product, len(groups)


def qualifies(value: ScoredValue, cfg: Config) -> bool:
    """May this value become current on its own? (D6a)

    A rumour never qualifies, however often it is repeated.
    """
    if value.is_rumour_only:
        return False
    # Rumoured evidence never helps a value qualify: a weak report plus an
    # anonymous echo of it is not "two independent sources" (D6f).
    threshold = cfg.get("scoring", "supersede_threshold", default=0.6)
    return value.firm_score >= threshold or value.firm_sources >= 2


def overlaps(a: Row, b: Row) -> bool:
    """Do two claims' validity intervals overlap? Undated claims always do."""
    a_from, a_to = start_bound(a.get("valid_from")), end_bound(a.get("valid_to"))
    b_from, b_to = start_bound(b.get("valid_from")), end_bound(b.get("valid_to"))
    if a_to and b_from and b_from > a_to:
        return False
    if b_to and a_from and a_from > b_to:
        return False
    return True


def as_of_filter(claim: Row, as_of: str | None) -> bool:
    """Was this claim's value true on `as_of`?

    An UNDATED claim counts as valid from the date it was recorded onwards
    (D18): a January 2026 filing saying "Crusoe operates the site" is not
    evidence about June 2025, and answering an as-of question with it would put
    words in the source's mouth. Asking about a date before we knew anything
    returns nothing, which is the honest answer.
    """
    if not as_of:
        return True
    if claim.get("ended"):
        # An ending is read at every date: before its bound it tells a reader the
        # value may have stopped, after it that the value had (D52). On its own
        # it asserts nothing; `property_state` drops a group made only of endings.
        return True
    start = start_bound(claim.get("valid_from") or claim.get("period") or claim.recorded_at)
    end = end_bound(claim.get("valid_to"))
    on = start_bound(as_of)
    if start and on < start:
        return False
    if end and on > end:
        return False
    return True


def known_at_filter(claim: Row, known_at: str | None) -> bool:
    """What we believed on a date: only claims merged by then (D18)."""
    if not known_at:
        return True
    merged = claim.get("merged_at")
    return bool(merged) and merged[:10] <= known_at


def days_old(recorded_at: str, on: date | None = None) -> int:
    on = on or clock_date()
    try:
        value, precision = parse_date(recorded_at[:10])
        return (on - date_bounds(value, precision)[0]).days
    except ValueError:
        return 0


__all__ = ["Evidence", "ScoredValue", "combine", "effective_date", "fade",
           "independent", "known_at_filter", "as_of_filter", "load_evidence",
           "overlaps", "qualifies", "weight", "days_old", "today", "timedelta"]
