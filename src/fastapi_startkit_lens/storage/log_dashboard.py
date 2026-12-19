from datetime import datetime

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.storage.log_levels import LEVELS
from fastapi_startkit_lens.storage.request_dashboard import BUCKET_INDEX, DashboardRange, Window
from fastapi_startkit_lens.lens import Lens

ENTRIES = """
    with entries as (
        select created_at, content->>'level' as level
        from lens_entries
        where type = ? and created_at > ? and created_at <= ?
    )
"""

LEVEL_COUNTS = ",\n".join(f"count(*) filter (where level = '{level}') as {level.lower()}" for level in LEVELS)

TOTALS = f"""
    {ENTRIES}
    select count(*) as total, {LEVEL_COUNTS}
    from entries
"""

BUCKETS = f"""
    {ENTRIES}
    select {BUCKET_INDEX} as bucket, {LEVEL_COUNTS}
    from entries
    group by bucket
"""


async def summarize(window: DashboardRange, now: datetime | None = None) -> dict:
    bounds = Window.ending(window, now)
    scope = [EntryType.LOG, bounds.start, bounds.end]

    with Lens.without_recording():
        connection = Model.db_manager.connection(None)
        totals = await connection.select_one(TOTALS, scope)
        buckets = await connection.select(BUCKETS, [*scope, *bounds.bucket_scope])

    return {
        "range": {"start": bounds.start.isoformat(), "end": bounds.end.isoformat()},
        "totals": {"total": totals["total"], **_counts(totals)},
        "buckets": _buckets(buckets, bounds),
    }


def _buckets(rows: list[dict], bounds: Window) -> list[dict]:
    by_index = {row["bucket"]: row for row in rows}
    empty = {level.lower(): 0 for level in LEVELS}

    return [
        {"start": start.isoformat(), **_counts(by_index.get(index, empty))}
        for index, start in enumerate(bounds.bucket_starts())
    ]


def _counts(row: dict) -> dict:
    return {level.lower(): row[level.lower()] for level in LEVELS}
