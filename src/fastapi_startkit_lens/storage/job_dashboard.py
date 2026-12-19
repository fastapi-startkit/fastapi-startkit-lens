from datetime import datetime

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.storage.request_dashboard import BUCKET_INDEX, DashboardRange, Window
from fastapi_startkit_lens.lens import Lens

PROCESSED = "processed"

FAILED = "failed"

CLASS_LIMIT = 200

ENTRIES = """
    with entries as (
        select created_at,
               content->>'status' as status,
               content->>'name' as name,
               content->>'queue' as queue,
               cast(content->>'duration_ms' as double precision) as duration_ms
        from lens_entries
        where type = ? and created_at > ? and created_at <= ?
    )
"""

STATUS_COUNTS = f"""
    count(*) filter (where status = '{PROCESSED}') as processed,
    count(*) filter (where status = '{FAILED}') as failed
"""

TOTALS = f"""
    {ENTRIES}
    select {STATUS_COUNTS},
           min(duration_ms) as min,
           max(duration_ms) as max,
           avg(duration_ms) as avg,
           percentile_cont(0.95) within group (order by duration_ms) as p95
    from entries
"""

BUCKETS = f"""
    {ENTRIES}
    select {BUCKET_INDEX} as bucket,
           {STATUS_COUNTS},
           avg(duration_ms) as avg_ms,
           percentile_cont(0.95) within group (order by duration_ms) as p95_ms
    from entries
    group by bucket
"""

CLASSES = f"""
    {ENTRIES}
    select name,
           {STATUS_COUNTS},
           avg(duration_ms) as avg_ms,
           percentile_cont(0.95) within group (order by duration_ms) as p95_ms,
           max(created_at) as last_run,
           array_remove(array_agg(distinct queue), null) as queues
    from entries
    group by name
    order by count(*) filter (where status in ('{PROCESSED}', '{FAILED}')) desc, name
    limit {CLASS_LIMIT}
"""

MOST_FAILING = f"""
    {ENTRIES}
    select name, count(*) as count
    from entries
    where status = '{FAILED}'
    group by name
    order by count desc, name
    limit 1
"""


async def summarize(window: DashboardRange, now: datetime | None = None) -> dict:
    bounds = Window.ending(window, now)
    previous = bounds.previous()
    scope = [EntryType.JOB, bounds.start, bounds.end]

    with Lens.without_recording():
        connection = Model.db_manager.connection(None)
        totals = await connection.select_one(TOTALS, scope)
        previous_totals = await connection.select_one(TOTALS, [EntryType.JOB, previous.start, previous.end])
        buckets = await connection.select(BUCKETS, [*scope, *bounds.bucket_scope])
        most_failing = await connection.select_one(MOST_FAILING, scope)

    return {
        "range": {"start": bounds.start.isoformat(), "end": bounds.end.isoformat()},
        "totals": _status_counts(totals),
        "duration": _duration(totals),
        "previous": {"totals": _status_counts(previous_totals)},
        "buckets": _buckets(buckets, bounds),
        "most_failing": _most_failing(most_failing),
    }


async def classes(window: DashboardRange, now: datetime | None = None) -> dict:
    bounds = Window.ending(window, now)

    with Lens.without_recording():
        connection = Model.db_manager.connection(None)
        rows = await connection.select(CLASSES, [EntryType.JOB, bounds.start, bounds.end])

    return {"classes": [_job_class(row) for row in rows]}


def _buckets(rows: list[dict], bounds: Window) -> list[dict]:
    by_index = {row["bucket"]: row for row in rows}

    return [_bucket(by_index.get(index), start) for index, start in enumerate(bounds.bucket_starts())]


def _bucket(row: dict | None, start: datetime) -> dict:
    if row is None:
        return {"start": start.isoformat(), PROCESSED: 0, FAILED: 0, "avg_ms": 0, "p95_ms": None}

    return {
        "start": start.isoformat(),
        **_status_counts(row),
        "avg_ms": _ms(row["avg_ms"]) or 0,
        "p95_ms": _ms(row["p95_ms"]),
    }


def _job_class(row: dict) -> dict:
    return {
        "name": row["name"],
        **_status_counts(row),
        "avg_ms": _ms(row["avg_ms"]),
        "p95_ms": _ms(row["p95_ms"]),
        "last_run": row["last_run"].isoformat(),
        "queues": list(row["queues"] or []),
    }


def _duration(totals: dict) -> dict:
    return {key: _ms(totals[key]) for key in ("min", "max", "avg", "p95")}


def _ms(value) -> float | None:
    return None if value is None else round(float(value), 2)


def _status_counts(row: dict) -> dict:
    return {PROCESSED: row[PROCESSED], FAILED: row[FAILED]}


def _most_failing(row: dict | None) -> dict | None:
    return None if row is None else {"name": row["name"], "count": row["count"]}
