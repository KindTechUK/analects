"""Datasette, taught to read a graph's ids (D54).

A table of `en_01M…` ids says nothing to a person. This plugin turns them into
links: an entity id opens the entity page — every value it holds, each with the
quote and source behind it — and a row's `claim_ids` opens those claims. It is
registered by `analects serve` (/data) and `analects views browse`; a plain `datasette` over an
export has the metadata without it.
"""

from __future__ import annotations

import json

from datasette import hookimpl
from markupsafe import Markup, escape

ENTITY_COLUMNS = ("id", "entity_id", "object_id")
PREFIX = "en_"


def _keys(row) -> set[str]:
    try:
        return set(row.keys())
    except AttributeError:
        return set()


@hookimpl
def prepare_connection(conn):
    """The graph's clock, so a pack query asking what is open today answers in
    Datasette as it does in `analects sql` (D57)."""
    from ..core.views import clock
    clock(conn)


@hookimpl
def render_cell(row, value, column, table, database, datasette):
    if column in ENTITY_COLUMNS and isinstance(value, str) and value.startswith(PREFIX):
        return _entity_link(row, value, column, database, datasette)
    if column == "claim_ids" and isinstance(value, str) and value.startswith("["):
        try:
            ids = [i for i in json.loads(value) if isinstance(i, str)]
        except ValueError:
            return None
        if not ids:
            return None
        url = datasette.urls.table(database, "claims") + "?id__in=" + ",".join(ids)
        return Markup(f'<a href="{escape(url)}">{len(ids)} claim'
                      f'{"s" if len(ids) != 1 else ""} →</a>')
    return None


def _entity_link(row, value, column, database, datasette):
    url = datasette.urls.query(database, "entity") + "?id=" + value
    keys = _keys(row)
    if column == "object_id" and "object_name" in keys:
        text = "open →"
    elif column != "object_id" and "name" in keys:
        text = "open →"
    else:
        async def named():
            db = datasette.get_database(database)
            found = await db.execute(
                "SELECT name FROM current_values WHERE entity_id=? LIMIT 1", [value])
            rows = list(found.rows)
            label = rows[0][0] if rows and rows[0][0] else value
            return Markup(f'<a href="{escape(url)}" title="{escape(value)}">'
                          f'{escape(label)}</a>')
        return named
    return Markup(f'<a href="{escape(url)}" title="{escape(value)}">{text}</a>')
