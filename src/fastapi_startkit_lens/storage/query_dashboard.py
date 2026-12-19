import json
from datetime import datetime
from enum import StrEnum

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.sql_fingerprint import normalize, numbered, verb
from fastapi_startkit_lens.storage.json_repair import UNSTORABLE_ESCAPE
from fastapi_startkit_lens.storage.request_dashboard import BUCKET_INDEX, DashboardRange, Window
from fastapi_startkit_lens.lens import Lens
from fastapi_startkit_lens.timestamps import iso

N_PLUS_ONE_MIN_REPEATS = 3

N_PLUS_ONE_LIMIT = 5

SAMPLE_LIMIT = 20

MAX_SHAPES = 500

PARENT_TYPES = (EntryType.REQUEST, EntryType.JOB)

IN_RANGE = "type = ? and created_at > ? and created_at <= ?"

READABLE_OFFSET_MS = f"case when cast(content as text) !~ '{UNSTORABLE_ESCAPE}' then content->>'offset_ms' end"


class ShapeSort(StrEnum):
    TOTAL = "total"
    SLOWEST = "slowest"
    CALLS = "calls"


SHAPE_ORDER = {
    ShapeSort.TOTAL: "total_ms desc",
    ShapeSort.SLOWEST: "max_ms desc nulls last",
    ShapeSort.CALLS: "calls desc",
}

TOTALS = f"""
    select count(*) as count,
           avg(duration_ms) as avg_ms,
           max(duration_ms) as max_ms,
           count(*) filter (where duration_ms >= ?) as slow
    from lens_entries
    where {IN_RANGE}
"""

BUCKETS = f"""
    select {BUCKET_INDEX} as bucket,
           count(*) as count,
           count(*) filter (where duration_ms >= ?) as slow
    from lens_entries
    where {IN_RANGE}
    group by bucket
"""

SHAPES = f"""
    select family_hash,
           count(*) as calls,
           avg(duration_ms) as avg_ms,
           max(duration_ms) as max_ms,
           coalesce(sum(duration_ms), 0) as total_ms,
           count(*) over () as total
    from lens_entries
    where {IN_RANGE} and family_hash is not null
    group by family_hash
    order by {{order}}, family_hash
    limit ?
"""

SHAPE = f"""
    select count(*) as calls,
           avg(duration_ms) as avg_ms,
           max(duration_ms) as max_ms,
           coalesce(sum(duration_ms), 0) as total_ms
    from lens_entries
    where {IN_RANGE} and family_hash = ?
"""

SAMPLES = f"""
    select uuid, created_at, duration_ms, batch_id
    from lens_entries
    where {IN_RANGE} and family_hash = ?
    order by created_at desc, id desc
    limit {SAMPLE_LIMIT}
"""

N_PLUS_ONE = f"""
    with pairs as (
        select batch_id collate "C" as batch_id, family_hash collate "C" as family_hash
        from lens_entries
        where {IN_RANGE} and batch_id is not null and family_hash is not null
    ),
    repeated as (
        select batch_id, family_hash, count(*) as count
        from pairs
        group by batch_id, family_hash
        having count(*) >= {N_PLUS_ONE_MIN_REPEATS}
    ),
    worst as (
        select distinct on (family_hash)
               batch_id collate "default" as batch_id,
               family_hash collate "default" as family_hash,
               count
        from repeated
        order by family_hash, count desc, batch_id
    ),
    ranked as (
        select * from worst order by count desc, family_hash limit {N_PLUS_ONE_LIMIT}
    )
    select ranked.batch_id, ranked.family_hash, ranked.count, span.window_ms
    from ranked
    cross join lateral (
        select max(offset_ms + coalesce(duration_ms, 0)) - min(offset_ms) as window_ms
        from (
            select duration_ms, cast({READABLE_OFFSET_MS} as double precision) as offset_ms
            from lens_entries
            where type = ? and batch_id = ranked.batch_id and family_hash = ranked.family_hash
        ) timed
    ) span
    order by ranked.count desc, ranked.family_hash
"""

LATEST_OF_FAMILY = """
    select families.family_hash, cast(latest.content as text) as content
    from (values {families}) as families(family_hash)
    cross join lateral (
        select content
        from lens_entries
        where type = ? and family_hash = families.family_hash
        order by created_at desc, id desc
        limit 1
    ) latest
"""

PARENTS = """
    select distinct on (batch_id) batch_id, uuid, type, cast(content as text) as content
    from lens_entries
    where batch_id in ({batches}) and type in ({types})
    order by batch_id, id
"""


async def summarize(window: DashboardRange, now: datetime | None = None) -> dict:
    bounds = Window.ending(window, now)
    slow_ms = _slow_ms()
    scope = [EntryType.QUERY, bounds.start, bounds.end]

    with Lens.without_recording():
        connection = _connection()
        totals = await connection.select_one(TOTALS, [slow_ms, *scope])
        buckets = await connection.select(BUCKETS, [*bounds.bucket_scope, slow_ms, *scope])
        repeated = await connection.select(N_PLUS_ONE, [*scope, EntryType.QUERY])
        shapes = await _shapes_of([row["family_hash"] for row in repeated])
        parents = await _parents([row["batch_id"] for row in repeated])

    return {
        "range": {"start": bounds.start.isoformat(), "end": bounds.end.isoformat()},
        "connection": Model.db_manager.get_default_connection_name(None),
        "slow_ms": slow_ms,
        "totals": {
            "count": totals["count"],
            "avg_ms": _ms(totals["avg_ms"]),
            "max_ms": _ms(totals["max_ms"]),
            "slow": totals["slow"],
        },
        "buckets": _buckets(buckets, bounds),
        "n_plus_one": [
            {
                "family_hash": row["family_hash"],
                "sql": shapes.get(row["family_hash"]),
                "count": row["count"],
                "window_ms": _ms(row["window_ms"]),
                "parent": parents.get(row["batch_id"]),
            }
            for row in repeated
        ],
    }


async def shapes(window: DashboardRange, sort: ShapeSort, limit: int, now: datetime | None = None) -> dict:
    bounds = Window.ending(window, now)
    slow_ms = _slow_ms()

    with Lens.without_recording():
        rows = await _connection().select(
            SHAPES.format(order=SHAPE_ORDER[sort]), [EntryType.QUERY, bounds.start, bounds.end, limit]
        )
        sql = await _shapes_of([row["family_hash"] for row in rows])

    return {
        "total": rows[0]["total"] if rows else 0,
        "shapes": [
            {
                "family_hash": row["family_hash"],
                "sql": sql.get(row["family_hash"]),
                "verb": verb(sql.get(row["family_hash"]) or ""),
                **_timings(row),
                "slow": row["max_ms"] is not None and row["max_ms"] >= slow_ms,
            }
            for row in rows
        ],
    }


async def shape(family_hash: str, window: DashboardRange, now: datetime | None = None) -> dict | None:
    bounds = Window.ending(window, now)
    slow_ms = _slow_ms()
    scope = [EntryType.QUERY, bounds.start, bounds.end, family_hash]

    with Lens.without_recording():
        sql = await _shapes_of([family_hash])

        if family_hash not in sql:
            return None

        connection = _connection()
        timings = await connection.select_one(SHAPE, scope)
        samples = await connection.select(SAMPLES, scope)
        parents = await _parents([row["batch_id"] for row in samples])

    return {
        "family_hash": family_hash,
        "sql": sql[family_hash],
        **_timings(timings),
        "samples": [
            {
                "uuid": str(row["uuid"]),
                "created_at": iso(row["created_at"], timespec="microseconds"),
                "duration_ms": _ms(row["duration_ms"]),
                "slow": row["duration_ms"] is not None and row["duration_ms"] >= slow_ms,
                "parent": parents.get(row["batch_id"]),
            }
            for row in samples
        ],
    }


async def _shapes_of(family_hashes: list[str]) -> dict[str, str]:
    if not family_hashes:
        return {}

    unique = list(dict.fromkeys(family_hashes))
    rows = await _connection().select(
        LATEST_OF_FAMILY.format(families=", ".join("(?)" for _ in unique)), [*unique, EntryType.QUERY]
    )

    return {row["family_hash"]: numbered(normalize(str(_decoded(row["content"]).get("sql", "")))) for row in rows}


async def _parents(batch_ids: list[str | None]) -> dict[str, dict]:
    unique = list(dict.fromkeys(batch for batch in batch_ids if batch))

    if not unique:
        return {}

    rows = await _connection().select(
        PARENTS.format(batches=", ".join("?" for _ in unique), types=", ".join("?" for _ in PARENT_TYPES)),
        [*unique, *PARENT_TYPES],
    )

    return {row["batch_id"]: {"type": row["type"], "uuid": str(row["uuid"]), "summary": _summary(row)} for row in rows}


def _summary(row: dict) -> str | None:
    content = _decoded(row["content"])

    if row["type"] == EntryType.JOB:
        return content.get("name")

    return " ".join(str(part) for part in (content.get("method"), content.get("route") or content.get("path")) if part)


def _decoded(content: str | None) -> dict:
    try:
        decoded = json.loads(content or "{}")
    except ValueError:
        return {}

    return decoded if isinstance(decoded, dict) else {}


def _buckets(rows: list[dict], bounds: Window) -> list[dict]:
    by_index = {row["bucket"]: row for row in rows}

    return [
        {
            "start": start.isoformat(),
            "count": by_index[index]["count"] if index in by_index else 0,
            "slow": by_index[index]["slow"] if index in by_index else 0,
        }
        for index, start in enumerate(bounds.bucket_starts())
    ]


def _timings(row: dict) -> dict:
    return {
        "calls": row["calls"],
        "avg_ms": _ms(row["avg_ms"]),
        "max_ms": _ms(row["max_ms"]),
        "total_ms": _ms(row["total_ms"]),
    }


def _slow_ms() -> float:
    return Lens.config.slow_query_ms


def _connection():
    return Model.db_manager.connection(None)


def _ms(value) -> float | None:
    return None if value is None else round(float(value), 2)
