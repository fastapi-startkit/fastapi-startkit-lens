import json
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.storage.request_dashboard import (
    BUCKET_INDEX,
    DashboardRange,
    Window,
    _buckets,
    _ms,
)
from fastapi_startkit_lens.lens import Lens
from fastapi_startkit_lens.timestamps import iso

RECENT_LIMIT = 50

HOST_LIMIT = 24

HOST_HISTORY_LIMIT = 10

HEALTH_SAMPLE = 20

FAILING_SHARE = 0.2

WATCH_SHARE = 0.05

SLOWEST_WINDOW = timedelta(hours=24)

OUTGOING_LITERAL = f"'{EntryType.OUTGOING}'"

HOST_HISTORY = f"call.type = {OUTGOING_LITERAL} and call.content->>'host' = ?"


class CallFilter(StrEnum):
    ALL = "all"
    ERRORS = "errors"
    SLOW = "slow"


CALLS = """
    with calls as (
        select id, created_at,
               cast(content->>'status' as integer) as status,
               cast(content->>'duration_ms' as double precision) as duration_ms,
               content->>'host' as host
        from lens_entries
        where type = ? and created_at > ? and created_at <= ?
    )
"""

STATUS_COUNTS = """
    count(*) filter (where status < 400) as ok,
    count(*) filter (where status >= 400 and status < 500) as client_error,
    count(*) filter (where status >= 500 or status is null) as server_error
"""

TOTALS = f"""
    {CALLS}
    select count(*) as count,
           {STATUS_COUNTS},
           min(duration_ms) as min,
           max(duration_ms) as max,
           avg(duration_ms) as avg,
           percentile_cont(0.95) within group (order by duration_ms) as p95
    from calls
"""

BUCKETS = f"""
    {CALLS}
    select {BUCKET_INDEX} as bucket,
           {STATUS_COUNTS},
           avg(duration_ms) as avg_ms,
           percentile_cont(0.95) within group (order by duration_ms) as p95_ms
    from calls
    group by bucket
"""

HOSTS = f"""
    {CALLS},
    ranked as (
        select *, row_number() over (partition by host order by created_at desc, id desc) as recency
        from calls
    )
    select host,
           count(*) as count,
           count(*) filter (where status >= 500 or status is null) as failed,
           percentile_cont(0.95) within group (order by duration_ms) as p95_ms,
           avg(case when status >= 500 or status is null then 1.0 else 0.0 end)
               filter (where recency <= {HEALTH_SAMPLE}) as recent_failure_share
    from ranked
    group by host
    order by count desc, host
    limit {HOST_LIMIT}
"""

TRIGGERED_CALLS = """
    select call.uuid, call.created_at, call.batch_id, call.content as content,
           parent.type as parent_type, parent.uuid as parent_uuid, parent.content as parent_content
    from lens_entries call
    left join lateral (
        select type, uuid, content
        from lens_entries candidate
        where candidate.batch_id = call.batch_id and candidate.type in (?, ?)
        order by candidate.id
        limit 1
    ) parent on true
    where call.type = ? and {narrowing}
    order by call.created_at desc, call.id desc
    limit {limit}
"""

FILTERS = {
    CallFilter.ALL: "true",
    CallFilter.ERRORS: "(call.content->>'status' is null or cast(call.content->>'status' as integer) >= 400)",
    CallFilter.SLOW: "cast(call.content->>'duration_ms' as double precision) >= ?",
}

SLOWEST = f"""
    select max(cast(content->>'duration_ms' as double precision)) as slowest, count(*) as count
    from lens_entries
    where type = {OUTGOING_LITERAL} and content->>'host' = ? and created_at > ?
"""


async def summarize(
    window: DashboardRange, call_filter: CallFilter = CallFilter.ALL, now: datetime | None = None
) -> dict:
    bounds = Window.ending(window, now)
    scope = [EntryType.OUTGOING, bounds.start, bounds.end]

    with Lens.without_recording():
        connection = Model.db_manager.connection(None)
        totals = await connection.select_one(TOTALS, scope)
        buckets = await connection.select(BUCKETS, [*scope, *bounds.bucket_scope])
        hosts = await connection.select(HOSTS, scope)
        recent = await _recent(connection, bounds, call_filter)

    return {
        "range": {"start": bounds.start.isoformat(), "end": bounds.end.isoformat()},
        "totals": {"count": totals["count"], **_status_counts(totals)},
        "duration": {key: _ms(totals[key]) for key in ("min", "max", "avg", "p95")},
        "buckets": _buckets(buckets, bounds),
        "hosts": [_host(row) for row in hosts],
        "slow_ms": Lens.config.slow_outgoing_ms,
        "recent": [_call(row) for row in recent],
    }


async def show(uuid: str, now: datetime | None = None) -> dict | None:
    with Lens.without_recording():
        connection = Model.db_manager.connection(None)
        rows = await _triggered(connection, "call.uuid = ?", [uuid], 1)

        if not rows:
            return None

        row = rows[0]
        content = _decoded(row["content"])
        host = content.get("host")
        history = await _triggered(connection, HOST_HISTORY, [host], HOST_HISTORY_LIMIT)
        since = (now or datetime.now(UTC)) - SLOWEST_WINDOW
        slowest = await connection.select_one(SLOWEST, [host, since])

    return {
        "uuid": str(row["uuid"]),
        "created_at": iso(row["created_at"]),
        "content": content,
        "trigger": _trigger(row, content),
        "slowest_today": _is_slowest(content, slowest),
        "slow_ms": Lens.config.slow_outgoing_ms,
        "recent": [_call(item) | {"current": str(item["uuid"]) == uuid} for item in history],
    }


async def _recent(connection, bounds: Window, call_filter: CallFilter) -> list[dict]:
    narrowing = f"call.created_at > ? and call.created_at <= ? and {FILTERS[call_filter]}"
    bindings = [bounds.start, bounds.end]

    if call_filter is CallFilter.SLOW:
        bindings.append(Lens.config.slow_outgoing_ms)

    return await _triggered(connection, narrowing, bindings, RECENT_LIMIT)


async def _triggered(connection, narrowing: str, bindings: list, limit: int) -> list[dict]:
    return await connection.select(
        TRIGGERED_CALLS.format(narrowing=narrowing, limit=int(limit)),
        [EntryType.REQUEST, EntryType.JOB, EntryType.OUTGOING, *bindings],
    )


def _call(row: dict) -> dict:
    content = _decoded(row["content"])
    error = content.get("error") or {}

    return {
        "uuid": str(row["uuid"]),
        "created_at": iso(row["created_at"]),
        "method": content.get("method"),
        "host": content.get("host"),
        "url": content.get("url"),
        "url_template": content.get("url_template") or content.get("path"),
        "status": content.get("status"),
        "error": error.get("class"),
        "duration_ms": content.get("duration_ms"),
        "trigger": _trigger(row, content),
    }


def _trigger(row: dict, content: dict) -> dict | None:
    if row.get("parent_uuid") is None:
        return None

    parent = _decoded(row["parent_content"])

    if row["parent_type"] == EntryType.JOB:
        return {
            "type": "schedule" if content.get("source") == "schedule" else "job",
            "uuid": str(row["parent_uuid"]),
            "name": parent.get("name"),
            "attempt": parent.get("attempt"),
            "max_attempts": parent.get("max_attempts"),
        }

    return {
        "type": "request",
        "uuid": str(row["parent_uuid"]),
        "name": f"{parent.get('method', '')} {parent.get('route') or parent.get('path') or ''}".strip(),
        "attempt": None,
        "max_attempts": None,
    }


def _host(row: dict) -> dict:
    return {
        "host": row["host"],
        "count": row["count"],
        "failed": row["failed"],
        "p95_ms": _ms(row["p95_ms"]),
        "health": health(row["recent_failure_share"]),
    }


def health(failure_share) -> str:
    share = float(failure_share or 0)

    if share >= FAILING_SHARE:
        return "failing"

    return "watch" if share >= WATCH_SHARE else "healthy"


def _is_slowest(content: dict, slowest: dict | None) -> bool:
    if not slowest or slowest["count"] < 2 or slowest["slowest"] is None:
        return False

    return float(content.get("duration_ms") or 0) >= float(slowest["slowest"])


def _status_counts(row: dict) -> dict:
    return {key: row[key] for key in ("ok", "client_error", "server_error")}


def _decoded(raw) -> dict:
    value = json.loads(raw) if isinstance(raw, str) else raw

    return value if isinstance(value, dict) else {}
