import json
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.storage.entry_model import EntryModel
from fastapi_startkit_lens.storage.job_dashboard import FAILED, PROCESSED
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from fastapi_startkit_lens.lens import Lens
from fastapi_startkit_lens.watchers import retry_payload

RETRYING = "retrying"

MAX_LIMIT = 200

RETRY_BATCH = 200

LOCK = """
    select id, content from lens_entries
    where type = ? and {where} and content->>'retry_payload' is not null
    order by created_at desc, id desc
    limit ?
    for update skip locked
"""

MARK = """
    update lens_entries
    set content = cast(cast(content as jsonb) || jsonb_build_object('retried_at', cast(? as text)) as json)
    where id = ?
"""

LOCK_ONE = """
    select id, content from lens_entries
    where cast(uuid as text) = ? and type = ? and content->>'status' = ?
      and content->>'retried_at' is null and content->>'retry_payload' is not null
    for update skip locked
"""

COUNT = """
    select count(*) as count from lens_entries
    where type = ? and {where} and content->>'retry_payload' is {presence}
"""


class RetryOutcome(StrEnum):
    RETRIED = "retried"
    UNAVAILABLE = "unavailable"
    UNREPLAYABLE = "unreplayable"


class JobStatus(StrEnum):
    ALL = "all"
    PROCESSED = PROCESSED
    FAILED = FAILED
    RETRYING = RETRYING


@dataclass(frozen=True)
class JobRunsQuery:
    window: DashboardRange
    status: JobStatus = JobStatus.ALL
    search: str = ""
    before_id: int | None = None
    limit: int = 50
    queue: str = ""


async def page(query: JobRunsQuery, now: datetime | None = None) -> dict:
    with Lens.without_recording():
        total = None if query.before_id else (await _matching(query, now).count() or 0)
        entries = list(await entries_query(query, now).get())

    return {"total": total, "has_more": len(entries) > query.limit, "entries": entries[: query.limit]}


def entries_query(query: JobRunsQuery, now: datetime | None = None):
    builder = _matching(query, now).order_by("created_at", "desc").order_by("id", "desc").limit(query.limit + 1)

    if query.before_id:
        builder = builder.where_raw(
            "(created_at, id) < (select created_at, id from lens_entries where id = ?)", [query.before_id]
        )

    return builder


async def retryable_count(query: JobRunsQuery, now: datetime | None = None) -> int:
    with Lens.without_recording():
        where, params = _where(_retryable(query, now))
        row = await Model.db_manager.connection(None).select_one(
            COUNT.format(where=where, presence="not null"), [EntryType.JOB, *params]
        )

    return row["count"]


async def retry_failed(query: JobRunsQuery, enqueue, now: datetime | None = None, connection=None) -> dict:
    retried = 0
    skipped = 0

    with Lens.without_recording():
        connection = connection or Model.db_manager.connection(None)
        where, params = _where(_retryable(query, now))
        stamp = (now or datetime.now(UTC)).isoformat()

        async with connection.transaction():
            locked = await connection.select(LOCK.format(where=where), [EntryType.JOB, *params, RETRY_BATCH])

            for row in locked:
                content = _content(row["content"])
                payload = retry_payload.unseal(Lens.config, content.get("retry_payload"))

                if payload is not None and await enqueue(content["name"], *payload):
                    await connection.update(MARK, [stamp, row["id"]])
                    retried += 1
                else:
                    skipped += 1

        unreplayable = await connection.select_one(
            COUNT.format(where=where, presence="null"), [EntryType.JOB, *params]
        )

    return {
        "retried": retried,
        "skipped": skipped + unreplayable["count"],
        "capped": len(locked) == RETRY_BATCH,
    }


async def retry_one(uuid: str, enqueue, now: datetime | None = None, connection=None) -> RetryOutcome:
    with Lens.without_recording():
        connection = connection or Model.db_manager.connection(None)
        stamp = (now or datetime.now(UTC)).isoformat()

        async with connection.transaction():
            row = await connection.select_one(LOCK_ONE, [uuid, EntryType.JOB, FAILED])

            if row is None:
                return RetryOutcome.UNAVAILABLE

            content = _content(row["content"])
            payload = retry_payload.unseal(Lens.config, content.get("retry_payload"))

            if payload is None or not await enqueue(content["name"], *payload):
                return RetryOutcome.UNREPLAYABLE

            await connection.update(MARK, [stamp, row["id"]])

    return RetryOutcome.RETRIED


def _content(raw) -> dict:
    return json.loads(raw) if isinstance(raw, str) else raw


def _matching(query: JobRunsQuery, now: datetime | None):
    builder = EntryModel.where("type", EntryType.JOB)

    for sql, params in _conditions(query, now):
        builder = builder.where_raw(sql, params)

    return builder


def _conditions(query: JobRunsQuery, now: datetime | None) -> list[tuple[str, list]]:
    conditions = [("created_at > ?", [(now or datetime.now(UTC)) - query.window.span])]

    if query.status == JobStatus.ALL:
        conditions.append(("content->>'status' is distinct from ?", [RETRYING]))
    else:
        conditions.append(("content->>'status' = ?", [str(query.status)]))

    if query.queue:
        conditions.append(("content->>'queue' = ?", [query.queue]))

    if needle := query.search.strip():
        pattern = f"%{_escape_like(needle)}%"
        conditions.append(
            ("(content->>'name' ilike ? escape '\\' or content->>'summary' ilike ? escape '\\')", [pattern, pattern])
        )

    return conditions


def _retryable(query: JobRunsQuery, now: datetime | None) -> list[tuple[str, list]]:
    failed = JobRunsQuery(query.window, JobStatus.FAILED, query.search, queue=query.queue)

    return [*_conditions(failed, now), ("content->>'retried_at' is null", [])]


def _where(conditions: list[tuple[str, list]]) -> tuple[str, list]:
    return " and ".join(sql for sql, _ in conditions), [param for _, params in conditions for param in params]


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
