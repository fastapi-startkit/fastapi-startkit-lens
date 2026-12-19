from datetime import datetime

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange, Window
from fastapi_startkit_lens.lens import Lens

LIMIT = 5

SLOWEST_FAMILIES = f"""
    with families as (
        select family_hash,
               count(*) as count,
               avg(cast(content->>'duration_ms' as double precision)) as avg_ms,
               max(cast(content->>'duration_ms' as double precision)) as max_ms,
               max(id) as latest_id
        from lens_entries
        where type = ? and created_at > ? and created_at <= ? and family_hash is not null
        group by family_hash
        order by max_ms desc nulls last, family_hash
        limit {LIMIT}
    )
    select families.family_hash,
           families.count,
           families.avg_ms,
           families.max_ms,
           latest.uuid,
           latest.content->>'sql' as sql
    from families
    join lens_entries latest on latest.id = families.latest_id
    order by families.max_ms desc nulls last, families.family_hash
"""


async def slowest(window: DashboardRange, now: datetime | None = None) -> dict:
    bounds = Window.ending(window, now)

    with Lens.without_recording():
        rows = await Model.db_manager.connection(None).select(
            SLOWEST_FAMILIES, [EntryType.QUERY, bounds.start, bounds.end]
        )

    return {"queries": [_family(row) for row in rows]}


def _family(row: dict) -> dict:
    return {
        "family_hash": row["family_hash"],
        "uuid": str(row["uuid"]),
        "sql": row["sql"],
        "count": row["count"],
        "avg_ms": _ms(row["avg_ms"]),
        "max_ms": _ms(row["max_ms"]),
    }


def _ms(value) -> float | None:
    return None if value is None else round(float(value), 2)
