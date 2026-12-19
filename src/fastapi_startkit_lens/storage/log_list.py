from dataclasses import dataclass, field
from datetime import UTC, datetime

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.storage.entry_model import EntryModel
from fastapi_startkit_lens.storage.log_levels import LEVELS
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from fastapi_startkit_lens.lens import Lens

MAX_LIMIT = 200

MAX_SEARCH_CHARS = 100

MAX_LOGGERS = 200

LOGGERS = """
    select distinct content->>'logger' as name
    from lens_entries
    where type = ? and created_at > ?
    order by name
    limit ?
"""


@dataclass(frozen=True)
class LogListQuery:
    window: DashboardRange
    levels: tuple[str, ...] = field(default_factory=tuple)
    logger: str = ""
    search: str = ""
    before_at: datetime | None = None
    before_id: int | None = None
    limit: int = 50


async def page(query: LogListQuery, now: datetime | None = None) -> dict:
    with Lens.without_recording():
        entries = list(await entries_query(query, now).get())

    return {"has_more": len(entries) > query.limit, "entries": entries[: query.limit]}


async def loggers(window: DashboardRange, now: datetime | None = None) -> list[str]:
    since = (now or datetime.now(UTC)) - window.span

    with Lens.without_recording():
        rows = await Model.db_manager.connection(None).select(LOGGERS, [EntryType.LOG, since, MAX_LOGGERS])

    return [row["name"] for row in rows if row["name"]]


def entries_query(query: LogListQuery, now: datetime | None = None):
    builder = _matching(query, now).order_by("created_at", "desc").order_by("id", "desc").limit(query.limit + 1)

    if query.before_at is not None and query.before_id is not None:
        builder = builder.where_raw("(created_at, id) < (?, ?)", [query.before_at, query.before_id])

    return builder


def _matching(query: LogListQuery, now: datetime | None):
    builder = EntryModel.where("type", EntryType.LOG).where(
        "created_at", ">", (now or datetime.now(UTC)) - query.window.span
    )

    if levels := [level for level in query.levels if level in LEVELS]:
        placeholders = ", ".join("?" for _ in levels)
        builder = builder.where_raw(f"content->>'level' in ({placeholders})", levels)

    if query.logger:
        builder = builder.where_raw("content->>'logger' = ?", [query.logger])

    if needle := query.search.strip()[:MAX_SEARCH_CHARS]:
        pattern = f"%{escape_like(needle)}%"
        builder = builder.where_raw(
            "(content->>'message' ilike ? escape '\\' or content->>'logger' ilike ? escape '\\'"
            " or batch_id ilike ? escape '\\')",
            [pattern, pattern, pattern],
        )

    return builder


def escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
