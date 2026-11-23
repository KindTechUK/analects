# Security

Please do not open a public issue for a security problem. Report it privately
through the repository's **Security → Report a vulnerability** (GitHub's private
vulnerability reporting), with what you found and how to reproduce it.

Things that count as security problems here:
- a way to make Analects send a credential (a Companies House key, a peer's token) to a
  host other than the one it is for;
- a way for a hosted peer's caller to read or write outside what their role allows,
  or to reach the host's files;
- a way for a dataset or bundle to carry a `--local-only` row, a private term, or a
  withheld capture out of the graph it was kept in;
- a signed bundle accepted with a bad signature.

A page Analects reads is never trusted: its text is data, not instructions. A way to make
an importer or the MCP server act on instructions inside a page is in scope too.
