"""A hosted peer: analects' MCP server over HTTP, for people who sign in (D51).

A peer is not the dataset's database of record. It keeps a graph like anyone
else's, pulls the dataset, stages each person's work as them, holds leases so two
people never sweep or refresh the same thing at once, and writes bundles back to
the dataset by pull request, signed with its own key for the people it
authenticated (D47, D51b-d).
"""
