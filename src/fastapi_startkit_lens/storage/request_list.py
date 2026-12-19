from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.storage.entry_model import EntryModel
from fastapi_startkit_lens.storage.request_dashboard import (
    ROUTE_GROUPS,
    DashboardRange,
    RouteScope,
    route_stats,
)
from fastapi_startkit_lens.lens import Lens

SLOW_MS = 300

MAX_LIMIT = 200

GUEST = "guest"

USER_PREFIX = "user:"

SEARCH = """(
    content->>'path' ilike ? escape '\\'
    or content->>'status_code' = ?
    or content->>'user_id' = ?
    or (? and content->>'user_id' is null)
)"""

MATCHED_ENTRIES = """
    with entries as (
        select cast(content->>'status_code' as integer) as status_code,
               cast(content->>'duration_ms' as double precision) as duration_ms,
               content->>'method' as method,
               content->>'route' as route
        from ({matched}) as matched
    )
"""


class RequestFilter(StrEnum):
    ALL = "all"
    ERRORS = "errors"
    SLOW = "slow"


class StatusClass(StrEnum):
    OK = "ok"
    CLIENT_ERROR = "client_error"
    SERVER_ERROR = "server_error"


STATUS_CLASS_BOUNDS = {
    StatusClass.OK: (0, 400),
    StatusClass.CLIENT_ERROR: (400, 500),
    StatusClass.SERVER_ERROR: (500, 1000),
}


@dataclass(frozen=True)
class RequestListQuery:
    window: DashboardRange | None = None
    filter: RequestFilter = RequestFilter.ALL
    search: str = ""
    batch_id: str | None = None
    route: RouteScope | None = None
    user: str | None = None
    status: StatusClass | None = None
    min_duration_ms: float | None = None
    before_id: int | None = None
    limit: int = 50


async def page(query: RequestListQuery, now: datetime | None = None) -> dict:
    with Lens.without_recording():
        total = None if query.before_id else (await _matching(query, now).count() or 0)
        entries = list(await entries_query(query, now).get())

    return {"total": total, "has_more": len(entries) > query.limit, "entries": entries[: query.limit]}


async def routes(query: RequestListQuery, now: datetime | None = None) -> list[dict]:
    matching = _matching(query, now)
    sql = MATCHED_ENTRIES.format(matched=matching.to_qmark()) + ROUTE_GROUPS

    with Lens.without_recording():
        rows = await Model.db_manager.connection(None).select(sql, list(matching.get_bindings()))

    return [route_stats(row) for row in rows]


def entries_query(query: RequestListQuery, now: datetime | None = None):
    builder = _matching(query, now).order_by("created_at", "desc").order_by("id", "desc").limit(query.limit + 1)

    if query.before_id:
        builder = builder.where_raw(
            "(created_at, id) < (select created_at, id from lens_entries where id = ?)", [query.before_id]
        )

    return builder


def _matching(query: RequestListQuery, now: datetime | None):
    builder = EntryModel.where("type", EntryType.REQUEST)

    if query.window:
        builder = builder.where("created_at", ">", (now or datetime.now(UTC)) - query.window.span)

    if query.batch_id:
        builder = builder.where("batch_id", query.batch_id)

    if query.filter == RequestFilter.ERRORS:
        builder = builder.where_raw("cast(content->>'status_code' as integer) >= ?", [400])

    if query.filter == RequestFilter.SLOW:
        builder = builder.where_raw("cast(content->>'duration_ms' as double precision) >= ?", [SLOW_MS])

    if query.route:
        narrowing, bindings = query.route.narrowing
        builder = builder.where_raw(narrowing, bindings)

    if query.user:
        builder = builder.where_raw("content->>'user_id' = ?", [query.user])

    if query.status:
        builder = builder.where_raw(
            "cast(content->>'status_code' as integer) >= ? and cast(content->>'status_code' as integer) < ?",
            list(STATUS_CLASS_BOUNDS[query.status]),
        )

    if query.min_duration_ms is not None:
        builder = builder.where_raw("cast(content->>'duration_ms' as double precision) >= ?", [query.min_duration_ms])

    if needle := query.search.strip():
        user = needle.removeprefix(USER_PREFIX)
        builder = builder.where_raw(SEARCH, [f"%{_escape_like(needle)}%", needle, user, needle.lower() == GUEST])

    return builder


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
