"""Scottish planning is read by the `planning` importer, which reads every
nation's portals and casework services (D64). `analects import scottish-planning` is
that importer under the name it had in slices 32–37 (D57), so the channels and
runs that name it still work.

What the Scottish reader's parts were called is kept here too.
"""

from __future__ import annotations

from .planning import AUTHORITIES, IMPORTER  # noqa: F401
from .planning.cases import DPEA_LABELS, DPEA_TYPES, dpea_fields  # noqa: F401
from .planning.common import (CORRESPONDENCE, DEVELOPER_DOCS, DOCUMENTS, GRANTED,  # noqa: F401
                              LEVELS, NOTHING, ORGANISATION, PERSON, REFUSED, STATUS,
                              TYPE_BY_SUFFIX, decision_level, eia_outcome, iso_date,
                              organisation_only, permit_type, status_of, table_rows,
                              worth_reading)
from .planning.planit import (PLANIT, PLANIT_AREAS, PLANIT_FIELDS, planit_rows,  # noqa: F401
                              planit_url)
from .planning.portals import (DECISION_LEVEL_ROWS, IDOX_COUNTS as COUNTS,  # noqa: F401
                               IDOX_DATES as DATES, application_url, counts, document_rows,
                               publisher)
from .planning.records import MOVING  # noqa: F401
from .planning.records import details as _details  # noqa: F401
