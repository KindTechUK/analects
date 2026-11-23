# D51d — A peer signs bundles for the people it authenticated, and holds no role

- **Status:** Accepted — extends D47g
- **Date:** 2026-09-24
- **Origin:** slice 28 build
- **Area:** writes

## Decision

- **`contributors.yaml` lists peers:** `peers: {<name>: {key, url}}`. A peer is
  not a contributor and never a maintainer.
- **The peer exports one person at a time** (`export(owner=…)`):
  - that person's changesets, and the decisions that person made;
  - signed with the peer's key;
  - the manifest records `peer: <name>` and
    `authenticated: {handle, via: github}`.
  A decision someone made on another person's work goes in the decider's own
  decisions bundle, never inside the other person's bundle.
- **Verify accepts a peer-signed bundle** only when:
  - the peer is listed;
  - the signature is the peer's;
  - the person it names is a listed contributor.
  Then everything else is checked as for anyone: the agent and its scope, and
  for a decision bundle, that the person is a maintainer. The role always comes
  from the person, never from the peer.
- **`write(op="publish")`** (maintainers) sends everyone's new work:
  - it pulls the base branch;
  - it makes a branch `peer/<handle>/<time>` and a pull request per person;
  - a second pass sends decisions on others' work after that work;
  - it runs the private-terms check first;
  - it remembers what it sent, so nothing goes twice before it merges.

## Why

D47g made the signer the owner, with the person's own key. People who use kg
only from claude.ai have no key and no git checkout. The peer can say "I
authenticated ann through GitHub" and sign that. Keeping the role with the
person means a compromised or careless peer can at most misattribute work to
someone the dataset already lists, and CI still holds every rule that person is
held to.

## Alternatives

- **The peer holds each person's key.** Private keys on a server break D47g.
- **The peer never signs.** Everyone would need the command line to contribute
  anything.
- **The peer as a maintainer.** The host would then decide what the dataset
  asserts.
