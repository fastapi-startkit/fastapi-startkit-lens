from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.lens import Lens

BUCKET_COUNT = 24

UNMATCHED_METHOD = "ANY"

UNMATCHED_PATH = "Unmatched routes"


class DashboardRange(StrEnum):
    HOUR = "1h"
    DAY = "24h"
    WEEK = "7d"
    FORTNIGHT = "14d"
    MONTH = "30d"

    @property
    def span(self) -> timedelta:
        return RANGE_SPANS[self]


RANGE_SPANS = {
    DashboardRange.HOUR: timedelta(hours=1),
    DashboardRange.DAY: timedelta(hours=24),
    DashboardRange.WEEK: timedelta(days=7),
    DashboardRange.FORTNIGHT: timedelta(days=14),
    DashboardRange.MONTH: timedelta(days=30),
}

BUCKET_INDEX = f"""
    least(
        cast(floor(extract(epoch from created_at - cast(? as timestamptz)) / cast(? as double precision)) as integer),
        {BUCKET_COUNT - 1}
    )
"""


@dataclass(frozen=True)
class RouteScope:
    method: str
    route: str | None

    @classmethod
    def of(cls, method: str, route: str | None) -> "RouteScope":
        return cls(UNMATCHED_METHOD, None) if method == UNMATCHED_METHOD else cls(method, route)

    @property
    def narrowing(self) -> tuple[str, list]:
        if self.route is None:
            return "content->>'route' is null", []

        return "content->>'route' = ? and content->>'method' = ?", [self.route, self.method]


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime

    @classmethod
    def ending(cls, window: DashboardRange, now: datetime | None = None) -> "Window":
        end = (now or datetime.now(UTC)).astimezone(UTC)
        return cls(end - window.span, end)

    @property
    def bucket_width(self) -> timedelta:
        return (self.end - self.start) / BUCKET_COUNT

    @property
    def bucket_scope(self) -> list:
        return [self.start, self.bucket_width.total_seconds()]

    def previous(self) -> "Window":
        return Window(self.start - (self.end - self.start), self.start)

    def bucket_starts(self) -> list[datetime]:
        return [self.start + self.bucket_width * index for index in range(BUCKET_COUNT)]


ENTRIES = """
    with entries as (
        select created_at,
               cast(content->>'status_code' as integer) as status_code,
               cast(content->>'duration_ms' as double precision) as duration_ms,
               content->>'method' as method,
               content->>'route' as route
        from lens_entries
        where type = ? and created_at > ? and created_at <= ? and {narrowing}
    )
"""

STATUS_COUNTS = """
    count(*) filter (where status_code < 400) as ok,
    count(*) filter (where status_code >= 400 and status_code < 500) as client_error,
    count(*) filter (where status_code >= 500) as server_error
"""

NARROWED_TOTALS = f"""
    {ENTRIES}
    select count(*) as count,
           {STATUS_COUNTS},
           min(duration_ms) as min,
           max(duration_ms) as max,
           avg(duration_ms) as avg,
           percentile_cont(0.95) within group (order by duration_ms) as p95
    from entries
"""

NARROWED_BUCKETS = f"""
    {ENTRIES}
    select {BUCKET_INDEX} as bucket,
           {STATUS_COUNTS},
           avg(duration_ms) as avg_ms,
           percentile_cont(0.95) within group (order by duration_ms) as p95_ms
    from entries
    group by bucket
"""

ROUTE_USERS = """
    select distinct content->>'user_id' as user_id
    from lens_entries
    where type = ? and created_at > ? and created_at <= ? and {narrowing} and content->>'user_id' is not null
    order by 1
    limit 50
"""

ROUTE_GROUPS = f"""
    select case when route is null then '{UNMATCHED_METHOD}' else method end as method,
           coalesce(route, '{UNMATCHED_PATH}') as path,
           count(*) as count,
           {STATUS_COUNTS},
           avg(duration_ms) as avg_ms,
           percentile_cont(0.95) within group (order by duration_ms) as p95_ms,
           max(duration_ms) as max_ms
    from entries
    group by 1, 2
    order by count desc, path, method
"""

EVERYWHERE = "true"

TOTALS = NARROWED_TOTALS.format(narrowing=EVERYWHERE)

BUCKETS = NARROWED_BUCKETS.format(narrowing=EVERYWHERE)

ROUTES = ENTRIES.format(narrowing=EVERYWHERE) + ROUTE_GROUPS


async def summarize(window: DashboardRange, now: datetime | None = None) -> dict:
    bounds = Window.ending(window, now)
    previous = bounds.previous()
    scope = [EntryType.REQUEST, bounds.start, bounds.end]

    with Lens.without_recording():
        connection = Model.db_manager.connection(None)
        totals = await connection.select_one(TOTALS, scope)
        previous_totals = await connection.select_one(TOTALS, [EntryType.REQUEST, previous.start, previous.end])
        buckets = await connection.select(BUCKETS, [*scope, *bounds.bucket_scope])
        routes = await connection.select(ROUTES, scope)

    return {
        "range": {"start": bounds.start.isoformat(), "end": bounds.end.isoformat()},
        **_overview(totals),
        "previous": _overview(previous_totals),
        "buckets": _buckets(buckets, bounds),
        "routes": [route_stats(row) for row in routes],
    }


async def summarize_route(
    window: DashboardRange, route: RouteScope, user: str | None = None, now: datetime | None = None
) -> dict:
    bounds = Window.ending(window, now)
    route_sql, route_bindings = route.narrowing
    narrowing, bindings = _for_user(route_sql, route_bindings, user)
    scope = [EntryType.REQUEST, bounds.start, bounds.end]

    with Lens.without_recording():
        connection = Model.db_manager.connection(None)
        totals = await connection.select_one(NARROWED_TOTALS.format(narrowing=narrowing), [*scope, *bindings])
        buckets = await connection.select(
            NARROWED_BUCKETS.format(narrowing=narrowing), [*scope, *bindings, *bounds.bucket_scope]
        )
        users = await connection.select(ROUTE_USERS.format(narrowing=route_sql), [*scope, *route_bindings])

    return {
        "range": {"start": bounds.start.isoformat(), "end": bounds.end.isoformat()},
        **_overview(totals),
        "buckets": _buckets(buckets, bounds),
        "users": [row["user_id"] for row in users],
    }


def _for_user(narrowing: str, bindings: list, user: str | None) -> tuple[str, list]:
    if not user:
        return narrowing, bindings

    return f"{narrowing} and content->>'user_id' = ?", [*bindings, user]


def _overview(totals: dict) -> dict:
    return {
        "totals": {"count": totals["count"], **_status_counts(totals)},
        "duration": {key: _ms(totals[key]) for key in ("min", "max", "avg", "p95")},
    }


def _buckets(rows: list[dict], bounds: Window) -> list[dict]:
    by_index = {row["bucket"]: row for row in rows}

    return [_bucket(by_index.get(index), start) for index, start in enumerate(bounds.bucket_starts())]


def _bucket(row: dict | None, start: datetime) -> dict:
    if row is None:
        return {"start": start.isoformat(), "ok": 0, "client_error": 0, "server_error": 0, "avg_ms": 0, "p95_ms": None}

    return {
        "start": start.isoformat(),
        **_status_counts(row),
        "avg_ms": _ms(row["avg_ms"]) or 0,
        "p95_ms": _ms(row["p95_ms"]),
    }


def route_stats(row: dict) -> dict:
    return {
        "method": row["method"],
        "path": row["path"],
        "route": None if row["method"] == UNMATCHED_METHOD else row["path"],
        "count": row["count"],
        **_status_counts(row),
        "avg_ms": _ms(row["avg_ms"]),
        "p95_ms": _ms(row["p95_ms"]),
        "max_ms": _ms(row["max_ms"]),
    }


def _status_counts(row: dict) -> dict:
    return {key: row[key] for key in ("ok", "client_error", "server_error")}


def _ms(value) -> float | None:
    return None if value is None else round(float(value), 2)
