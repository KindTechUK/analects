# What the shared sources taught us

The `organisation` type is shared by every pack. These findings are about the
sources that give an organisation its identity; the ADRs are filed under
**Findings** in [`docs/decisions/`](../../../../../docs/decisions/README.md).

- **Companies House turns a name into a node**
  ([D37](../../../../../docs/decisions/D37-the-company-register-is-what-turns-a-name-into-a-node.md)).
  Every other source names companies in prose. The free `BasicCompanyData`
  product gives each one a `companies_house_id`, and former names become aliases,
  so a donor in the register of interests and a holder in the grid queue can be
  known to be the same company.
- **Import the register first**
  ([D40e](../../../../../docs/decisions/D40e-the-register-is-imported-first.md)).
  Any order gives a correct graph, but with the register first later names
  resolve silently; with it last, each fuller register name is a question for a
  person.
- **The register's control record says who is behind a company**
  ([D61](../../../../../docs/decisions/D61-who-is-behind-a-company-is-its-chain-of-controlling-companies.md)).
  The API's persons with significant control give each company's controlling
  company, dated and with the nature of control, so an SPV's chain is followed
  to the top, and a family of look-alike names is confirmed company by company.
  Individuals on the same record are counted, never named.

A shared registered office is stored and never used as evidence of a
relationship (D37b); that one is an engine rule, filed under Identity.
