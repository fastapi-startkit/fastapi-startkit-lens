import json
from datetime import timedelta

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.storage import request_comparison
from fastapi_startkit_lens.storage.entry_model import EntryModel
from fastapi_startkit_lens.lens import Lens

NEARBY_SPAN = timedelta(hours=1)

NEARBY_LIMIT_EACH_SIDE = 250

BATCH_QUERY_LIMIT = 500

PREVIOUS = """
    select uuid from lens_entries
    where type = ? and created_at <= ? and (created_at, id) < (?, ?)
    order by created_at desc, id desc
    limit 1
"""

NEXT = """
    select uuid from lens_entries
    where type = ? and created_at >= ? and (created_at, id) > (?, ?)
    order by created_at asc, id asc
    limit 1
"""

BATCH_QUERIES = """
    select uuid, family_hash, content from lens_entries
    where batch_id = ? and type = ?
    order by id
    limit ?
"""

BATCH_EXCEPTIONS = """
    select uuid, content from lens_entries
    where batch_id = ? and type = ?
    order by id
    limit ?
"""

NEAREST_SIBLING = f"""
    with nearby as (
        (
            select id, uuid, batch_id, content, created_at from lens_entries
            where type = ? and created_at >= ? and created_at <= ?
            order by created_at desc, id desc
            limit {NEARBY_LIMIT_EACH_SIDE}
        )
        union all
        (
            select id, uuid, batch_id, content, created_at from lens_entries
            where type = ? and created_at > ? and created_at <= ?
            order by created_at asc, id asc
            limit {NEARBY_LIMIT_EACH_SIDE}
        )
    )
    select uuid, batch_id, content, created_at from nearby
    where id <> ?
      and content->>'method' = cast(? as text)
      and coalesce(content->>'route', content->>'path') = cast(? as text)
      and content->>'user_id' is not distinct from cast(? as text)
    order by abs(extract(epoch from created_at - cast(? as timestamptz))), id desc
    limit 1
"""


async def build(model: EntryModel) -> dict:
    content = model.payload()

    with Lens.without_recording():
        connection = Model.db_manager.connection(None)
        position = [EntryType.REQUEST, model.created_at, model.created_at, model.id]
        previous = await connection.select_one(PREVIOUS, position)
        following = await connection.select_one(NEXT, position)
        queries = await _batch_queries(connection, model.batch_id)
        exceptions = await _batch_exceptions(connection, model.batch_id)
        outgoing = await _batch_outgoing(connection, model.batch_id)
        sibling = await _nearest_sibling(connection, model, content)
        sibling_queries = await _batch_queries(connection, sibling["batch_id"]) if sibling else []

    return {
        "previous": _uuid(previous),
        "next": _uuid(following),
        "queries": queries,
        "exceptions": exceptions,
        "outgoing": outgoing,
        "comparison": request_comparison.compare(model, queries, sibling, sibling_queries) if sibling else None,
    }


async def _nearest_sibling(connection, model: EntryModel, content: dict) -> dict | None:
    row = await connection.select_one(NEAREST_SIBLING, _sibling_scope(model, content))

    return None if row is None else {**row, "content": _decoded(row["content"])}


async def _batch_queries(connection, batch_id: str | None) -> list[dict]:
    if not batch_id:
        return []

    rows = await connection.select(BATCH_QUERIES, [batch_id, EntryType.QUERY, BATCH_QUERY_LIMIT])

    return [_timed_query(row) for row in rows]


async def _batch_exceptions(connection, batch_id: str | None) -> list[dict]:
    if not batch_id:
        return []

    rows = await connection.select(BATCH_EXCEPTIONS, [batch_id, EntryType.EXCEPTION, BATCH_QUERY_LIMIT])

    return [_timed_exception(row) for row in rows]


async def _batch_outgoing(connection, batch_id: str | None) -> list[dict]:
    if not batch_id:
        return []

    rows = await connection.select(BATCH_EXCEPTIONS, [batch_id, EntryType.OUTGOING, BATCH_QUERY_LIMIT])

    return [_timed_outgoing(row) for row in rows]


def _timed_outgoing(row: dict) -> dict:
    content = _decoded(row["content"])

    return {
        "uuid": str(row["uuid"]),
        **{key: content.get(key) for key in ("method", "url", "host", "status", "duration_ms", "offset_ms")},
        "error": (content.get("error") or {}).get("class"),
    }


def _timed_exception(row: dict) -> dict:
    content = _decoded(row["content"])

    return {
        "uuid": str(row["uuid"]),
        "class": content.get("class"),
        "message": content.get("message"),
        "offset_ms": content.get("offset_ms"),
    }


def _timed_query(row: dict) -> dict:
    content = _decoded(row["content"])

    return {
        **content,
        "uuid": str(row["uuid"]),
        "family_hash": row["family_hash"],
        "offset_ms": content.get("offset_ms"),
    }


def _sibling_scope(model: EntryModel, content: dict) -> list:
    moment = model.created_at
    user_id = content.get("user_id")

    return [
        EntryType.REQUEST,
        moment - NEARBY_SPAN,
        moment,
        EntryType.REQUEST,
        moment,
        moment + NEARBY_SPAN,
        model.id,
        content.get("method"),
        content.get("route") or content.get("path"),
        None if user_id is None else str(user_id),
        moment,
    ]


def _decoded(content) -> dict:
    if isinstance(content, str):
        content = json.loads(content)

    return content if isinstance(content, dict) else {}


def _uuid(row: dict | None) -> str | None:
    return None if row is None else str(row["uuid"])
