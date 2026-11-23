# Setting up a graph

Read this when a person starts a new graph, or wants to track something Analects ships
no pack for. You lead: ask, propose, and run the commands. Set-up runs in a
terminal (the CLI). Each step ends on its **done** line; reach it before moving on.

## 1. Interview

Ask the person, one question at a time, and write down their answers in their
own words:

- **What one thing is**: a data centre, a seabird colony, a council contract.
  Ask what counts as the same one: one campus or each building?
- **What tells two apart**: an official id, or a name plus a place. Ask for a
  real pair that is easy to confuse.
- **Where**: which countries or regions.
- **The stages it goes through**: proposed, approved, built, closed, or their
  own words.
- **Who is behind it**: a developer, an operator, an owner. These become edges.
- **Where new ones show up**: a register, a list, a council portal, a newsroom.

**Done:** you can write the graph's `--about` as one sentence, and name what
identifies one record.

## 2. Match the shipped packs

```
analects schema show              # every pack and its types
analects schema show <type>       # one type: properties, edges, identity
```

A pack fits when one of its types covers what the person described: the same
thing, told apart the same way, with the stages and edges they named.

**Done:** you have chosen the packs to use, or found that none fits.

## 3. A new pack, when none fits

```
analects schema new <pack> --type <type> --about "<one sentence>"
```

This writes a working `packs/<pack>@0.1/pack.yaml` in the project. Fill it in
from the interview, one block at a time, and run `analects schema test` after each.
Every block's comment says what to change:

- the type's `description`;
- `identity`: the id that settles identity, what to compare within
  (`blocking`), what can never differ (`discriminators`), and what a new record
  needs (`create_requires`);
- `properties`, `status_machine` and `edges`, from the stages and the people
  behind it;
- `discovery`: where new ones show up;
- `fixtures`: the person's real easy-to-confuse pair as a `no_match`, and two
  spellings of one thing as a `match`.

The full format is in `docs/guides/write-a-pack.md`, and the shipped packs are
worked examples (`analects schema show <type>`).

**Done:** `analects schema test` passes. (`analects schema show <type>` waits for step 4:
a graph that already records packs loads only those until the new one is
recorded.)

## 4. Record what the graph is

```
analects init --me <handle> --pack <pack>@<version> [--pack …] \
        --title "<what it is called>" --about "<the sentence from step 1>"
```

The graph records its packs, with what they import, plus its title and about
line. It then loads only those packs (D68). Run `analects init` again to change them.
It refuses to drop a pack whose types the graph already holds.

**Done:** `analects whoami` lists the packs, `analects schema show` ends with "the packs
this graph recorded", and `analects schema show <type>` reads back what the person
described.

## 5. The first scope

A scope is the set the person wants kept complete. Every scope says who its
members are, in one of three ways, and `analects scope add` refuses one without:

- `--where "<property>=<value>"`, repeatable: by what they are, such as a place;
- `--anchor "<entity>" --anchor-edges <edges>`: what hangs off one, such as an
  organisation's sites;
- `--ids <id>,<id>`: a fixed list.

Make one from the interview, then plan its first sweep:

```
analects scope add <name> --type <type> --criteria "<who belongs, in words>" \
   --where "country=GB"
analects scope channel from-pack <name>
analects sweep plan <name>
```

`from-pack` adds a channel only where it applies. A channel whose pack entry
has `applies_when` (in the pack's `discovery:`, such as `region=Scotland`) is
added when the scope's `--where` says the same, or a member does. So set
`--where` at the level those channels ask for: `region=Scotland`, not
`country=GB`; `from-pack` names each channel it skipped and why. Then compare
the channels with the sources the person named in step 1, and add any still
missing:

```
analects scope channel add <name> <channel> --kind register|newsroom|… --how "<URL or query>"
```

From here the routine in SKILL.md, "Sweeping a population", applies.

**Done:** `analects sweep plan <name>` lists a channel for every source the person
named in step 1.
