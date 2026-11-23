# D37b — A shared registered office is not a relationship

- **Status:** Accepted — applies D32f to a new field
- **Date:** 2026-09-22
- **Origin:** slice 10 build, checking an assumption before acting on it
- **Area:** identity

## Decision

`organisation.registered_office` is stored, because the register asserts it, and
is **never** a discriminator, never grounds a merge, and never counts as context
agreement in the resolver.

## Why

Special-purpose vehicles are the obstacle to reading the UK data-center pipeline:
one company per project, numbered, with nothing on the face of the record tying
them to a parent. The obvious way to group them is the address they share, and
it is wrong.

Measured on the real download before it was used: the single Altrincham postcode
behind the Apatura companies carries **over nine hundred companies across four of
the seven parts** of the register. It is a serviced office. The subset committed
for the golden makes the point without the full file — sixty-one of its
sixty-seven companies share that postcode, and twenty of them are there precisely
because they are nothing to do with Apatura. The golden prints them: an estate
agent, an O-rings manufacturer and a grid developer, at one address.

Had the slice grouped on the address, it would have produced a confident, wholly
invented corporate structure, and it would have looked like a finding.

This is [D32f](D32f-a-value-most-of-a-type-shares-is-not-evidence.md) again — a
value most of a population shares is not evidence — reached from the opposite
direction. There it was `country=US` in a graph of US sites, discovered because
`kg dupes` became unusable. Here the field was suspect before anything was built
on it, because the rule existed to suspect it with. The resolver's `common_values`
then handles it without special-casing: an address that most organisations share
stops counting as agreement on its own.

What the register does support is in [D37](D37-the-company-register-is-what-turns-a-name-into-a-node.md):
the company number, and the previous names it publishes with dates.
