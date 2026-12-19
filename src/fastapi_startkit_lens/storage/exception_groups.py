import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens import exception_report, redaction
from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.exception_report import fingerprint_from_content
from fastapi_startkit_lens.storage.entry_model import EntryModel
from fastapi_startkit_lens.storage.log_list import escape_like
from fastapi_startkit_lens.storage.request_dashboard import BUCKET_INDEX, DashboardRange, Window
from fastapi_startkit_lens.lens import Lens
from fastapi_startkit_lens.timestamps import iso, to_utc

BUCKET_COUNT = 24

OCCURRENCE_LIMIT = 50

BACKFILL_CHUNK = 500

USER_OPTION_LIMIT = 50

FACTS_WINDOW = timedelta(days=30)

LABELLED = """
    with grouped as (
        select family_hash,
               count(*) as count,
               count(*) filter (where content->>'handled' = 'true') as handled,
               count(distinct content->>'user_id') as users,
               max(created_at) as last_seen,
               (array_agg(id order by created_at desc, id desc))[1] as latest_id
        from lens_entries
        where type = ? and created_at >= ? and created_at <= ? {narrowing}
        group by family_hash, case when family_hash is null then uuid end
    ),
    labelled as (
        select grouped.*,
               coalesce(groups.ignored_at is not null, false) as ignored,
               coalesce(
                   groups.resolved_at is not null and not exists (
                       select 1 from lens_entries as later
                       where later.family_hash = grouped.family_hash
                         and later.type = ?
                         and later.created_at > groups.resolved_at
                   ),
                   false
               ) as resolved
        from grouped
        left join lens_exception_groups as groups on groups.family_hash = grouped.family_hash
    )
"""

GROUP_ROWS = """
    {labelled}
    select * from labelled
    where {status}
    order by last_seen desc, latest_id desc
    limit ?
"""

GROUP_TALLIES = """
    {labelled}
    select count(*) filter (where not ignored and not resolved) as unresolved,
           count(*) filter (where ignored) as ignored,
           count(*) filter (where {status}) as total
    from labelled
"""

SPARKLINES = f"""
    select family_hash, {BUCKET_INDEX} as bucket, count(*) as count
    from lens_entries
    where type = ? and created_at >= ? and created_at <= ? {{narrowing}} and family_hash in ({{hashes}})
    group by 1, 2
"""

VISIBLE = """
    from lens_entries
    where type = ? and created_at >= ? and created_at <= ? {narrowing}
      and not exists (
          select 1 from lens_exception_groups as groups
          where groups.family_hash = lens_entries.family_hash and groups.ignored_at is not null
      )
"""

SUMMARY_BUCKETS = f"""
    select {BUCKET_INDEX} as bucket,
           count(*) filter (where content->>'handled' = 'true') as handled,
           count(*) filter (where content->>'handled' is distinct from 'true') as unhandled
    {{visible}}
    group by 1
"""

SUMMARY_USERS = """
    select count(distinct content->>'user_id') as users
    {visible}
"""

USER_OPTIONS = """
    select content->>'user_id' as id, max(content->'user'->>'name') as name, count(*) as count
    {visible} and content->>'user_id' is not null
    group by 1
    order by count desc, 1
    limit ?
"""

EDGE = """
    select created_at, content->>'source' as source, content->>'method' as method, content->>'path' as path
    from lens_entries
    where type = ? and {scope}
    order by created_at {direction}
    limit 1
"""

FACTS = """
    select distinct facts.kind, facts.value
    from lens_entries,
         lateral (values ('python_versions', content->>'python_version'),
                         ('startkit_versions', content->>'startkit_version'),
                         ('servers', content->>'hostname')) as facts(kind, value)
    where type = ? and {scope} and created_at >= ? and facts.value is not null
"""

IMPACTED_USERS = """
    select count(distinct content->>'user_id') as impacted
    from lens_entries
    where type = ? and {scope} and created_at >= ?
"""

COUNTS = """
    select count(*) as week, count(*) filter (where created_at >= ?) as day
    from lens_entries
    where type = ? and {scope} and created_at >= ?
"""

BUCKETS = f"""
    select {BUCKET_INDEX} as bucket,
           count(*) filter (where content->>'handled' = 'true') as handled,
           count(*) filter (where content->>'handled' is distinct from 'true') as unhandled
    from lens_entries
    where type = ? and {{scope}} and created_at >= ? and created_at <= ?
    group by bucket
"""

RANGE_STATS = """
    select count(*) as total,
           count(*) filter (where content->>'handled' = 'true') as handled,
           count(distinct content->>'user_id') as users
    from lens_entries
    where type = ? and {scope} and created_at >= ? and created_at <= ?
"""

OCCURRENCES = """
    select uuid, batch_id, created_at, content
    from lens_entries
    where type = ? and {scope} and created_at >= ? and created_at <= ?
    order by created_at desc, id desc
    limit ?
"""

REGROUP = """
    update lens_entries as entries
    set family_hash = regrouped.family_hash
    from (values {values}) as regrouped(id, family_hash)
    where entries.id = regrouped.id::bigint
"""

GROUP_STATE = "select resolved_at, ignored_at from lens_exception_groups where family_hash = ?"

RESOLVE = """
    insert into lens_exception_groups (family_hash, resolved_at, resolved_by_user_id, created_at, updated_at)
    values (?, ?, ?, ?, ?)
    on conflict (family_hash) do update
    set resolved_at = excluded.resolved_at,
        resolved_by_user_id = excluded.resolved_by_user_id,
        updated_at = excluded.updated_at
"""

REOPEN = """
    update lens_exception_groups
    set resolved_at = null, resolved_by_user_id = null, updated_at = ?
    where family_hash = ?
"""

IGNORE = """
    insert into lens_exception_groups (family_hash, ignored_at, ignored_by_user_id, created_at, updated_at)
    values (?, ?, ?, ?, ?)
    on conflict (family_hash) do update
    set ignored_at = excluded.ignored_at,
        ignored_by_user_id = excluded.ignored_by_user_id,
        updated_at = excluded.updated_at
"""

UNIGNORE = """
    update lens_exception_groups
    set ignored_at = null, ignored_by_user_id = null, updated_at = ?
    where family_hash = ?
"""


class GroupStatus(StrEnum):
    ALL = "all"
    HANDLED = "handled"
    UNHANDLED = "unhandled"
    RESOLVED = "resolved"
    IGNORED = "ignored"


STATUS_FILTERS = {
    GroupStatus.ALL: "not ignored",
    GroupStatus.HANDLED: "not ignored and handled = count",
    GroupStatus.UNHANDLED: "not ignored and handled < count",
    GroupStatus.RESOLVED: "not ignored and resolved",
    GroupStatus.IGNORED: "ignored",
}


@dataclass(frozen=True)
class GroupFilter:
    user: str | None = None
    search: str | None = None
    status: GroupStatus = GroupStatus.ALL

    @property
    def narrowing(self) -> tuple[str, list]:
        clauses, bindings = [], []

        if self.user:
            clauses.append("and content->>'user_id' = ?")
            bindings.append(str(self.user))

        if self.search and self.search.strip():
            fields = ("class", "source", "route")
            clauses.append("and (" + " or ".join(f"content->>'{field}' ilike ? escape '\\'" for field in fields) + ")")
            bindings.extend([f"%{escape_like(self.search.strip())}%"] * len(fields))

        return " ".join(clauses), bindings


async def groups(
    window: DashboardRange, limit: int, now: datetime | None = None, filters: GroupFilter | None = None
) -> dict:
    filters = filters or GroupFilter()
    span = Window.ending(window, now)
    narrowing, narrowed = filters.narrowing
    labelled = LABELLED.format(narrowing=narrowing)
    bindings = [EntryType.EXCEPTION, span.start, span.end, *narrowed, EntryType.EXCEPTION]
    status = STATUS_FILTERS[filters.status]

    with Lens.without_recording():
        connection = _connection()
        rows = await connection.select(GROUP_ROWS.format(labelled=labelled, status=status), [*bindings, limit])
        tallies = await connection.select_one(GROUP_TALLIES.format(labelled=labelled, status=status), bindings)
        latest = await _entries_by_id([row["latest_id"] for row in rows])
        sparklines = await _sparklines(rows, span, narrowing, narrowed)

    return {
        "groups": [
            _group(row, latest.get(row["latest_id"]), sparklines.get(row["family_hash"]) or _lone_sparkline(row, span))
            for row in rows
        ],
        "total": tallies["total"],
        "unresolved": tallies["unresolved"],
        "ignored": tallies["ignored"],
    }


async def summary(window: DashboardRange, user: str | None, now: datetime | None = None) -> dict:
    span = Window.ending(window, now)
    narrowing, narrowed = GroupFilter(user=user).narrowing
    visible = VISIBLE.format(narrowing=narrowing)
    bindings = [EntryType.EXCEPTION, span.start, span.end, *narrowed]

    with Lens.without_recording():
        connection = _connection()
        buckets = await connection.select(SUMMARY_BUCKETS.format(visible=visible), [*span.bucket_scope, *bindings])
        users = await connection.select_one(SUMMARY_USERS.format(visible=visible), bindings)
        options = await connection.select(
            USER_OPTIONS.format(visible=VISIBLE.format(narrowing="")),
            [EntryType.EXCEPTION, span.start, span.end, USER_OPTION_LIMIT],
        )

    series = _buckets(buckets, span.start, span.bucket_width)
    handled = sum(bucket["handled"] for bucket in series)
    unhandled = sum(bucket["unhandled"] for bucket in series)

    return {
        "range": {"start": iso(span.start), "end": iso(span.end)},
        "totals": {"count": handled + unhandled, "handled": handled, "unhandled": unhandled, "users": users["users"]},
        "buckets": series,
        "users": [{"id": row["id"], "name": row["name"]} for row in options],
    }


async def detail(entry: EntryModel, window: DashboardRange, user: str | None, now: datetime | None = None) -> dict:
    span = Window.ending(window, now)
    scope, scope_bindings = _scope(entry)
    narrowed, narrowed_bindings = _narrowed(scope, scope_bindings, user)

    with Lens.without_recording():
        connection = _connection()
        first = await connection.select_one(
            EDGE.format(scope=scope, direction="asc"), [EntryType.EXCEPTION, *scope_bindings]
        )
        last = await connection.select_one(
            EDGE.format(scope=scope, direction="desc"), [EntryType.EXCEPTION, *scope_bindings]
        )
        facts = await connection.select(
            FACTS.format(scope=scope), [EntryType.EXCEPTION, *scope_bindings, span.end - FACTS_WINDOW]
        )
        impacted = await connection.select_one(
            IMPACTED_USERS.format(scope=scope), [EntryType.EXCEPTION, *scope_bindings, span.end - FACTS_WINDOW]
        )
        counts = await connection.select_one(
            COUNTS.format(scope=narrowed),
            [span.end - timedelta(hours=24), EntryType.EXCEPTION, *narrowed_bindings, span.end - timedelta(days=7)],
        )
        buckets = await connection.select(
            BUCKETS.format(scope=narrowed),
            [*span.bucket_scope, EntryType.EXCEPTION, *narrowed_bindings, span.start, span.end],
        )
        occurrences = await connection.select(
            OCCURRENCES.format(scope=narrowed),
            [EntryType.EXCEPTION, *narrowed_bindings, span.start, span.end, OCCURRENCE_LIMIT],
        )
        requests = await _requests_by_batch([row["batch_id"] for row in occurrences if row["batch_id"]])
        state = await _state(entry.family_hash)

    resolved_at = _resolved_at(state, last)

    return {
        "family_hash": entry.family_hash,
        "first_seen": iso(first["created_at"]) if first else None,
        "last_seen": iso(last["created_at"]) if last else None,
        "first_reported_in": source(first) if first else None,
        "python_versions": _fact(facts, "python_versions"),
        "startkit_versions": _fact(facts, "startkit_versions"),
        "servers": _fact(facts, "servers"),
        "impacted_users": impacted["impacted"],
        "occurrences_7d": counts["week"],
        "occurrences_24h": counts["day"],
        "buckets": _buckets(buckets, span.start, span.bucket_width),
        "occurrences": [_occurrence(row, requests) for row in occurrences],
        "user": entry.payload().get("user"),
        "resolved_at": iso(resolved_at) if resolved_at else None,
    }


async def overview(entry: EntryModel, window: DashboardRange, user: str | None, now: datetime | None = None) -> dict:
    span = Window.ending(window, now)
    scope, scope_bindings = _scope(entry)
    narrowed, narrowed_bindings = _narrowed(scope, scope_bindings, user)

    with Lens.without_recording():
        connection = _connection()
        first = await connection.select_one(
            EDGE.format(scope=scope, direction="asc"), [EntryType.EXCEPTION, *scope_bindings]
        )
        last = await connection.select_one(
            EDGE.format(scope=scope, direction="desc"), [EntryType.EXCEPTION, *scope_bindings]
        )
        stats = await connection.select_one(
            RANGE_STATS.format(scope=narrowed), [EntryType.EXCEPTION, *narrowed_bindings, span.start, span.end]
        )
        newest = await connection.select(
            OCCURRENCES.format(scope=narrowed), [EntryType.EXCEPTION, *narrowed_bindings, span.start, span.end, 1]
        )
        latest = await EntryModel.where("uuid", str(newest[0]["uuid"])).first() if newest else entry
        carrier = await _carrier(latest.batch_id)
        state = await _state(entry.family_hash)

    content = latest.payload()

    return {
        "uuid": str(latest.uuid),
        "family_hash": entry.family_hash,
        "class": content.get("class"),
        "message": _redacted(content.get("message")),
        "location": exception_report.location(content),
        "first_seen": iso(first["created_at"]) if first else None,
        "last_seen": iso(last["created_at"]) if last else None,
        "total": stats["total"],
        "handled": stats["handled"],
        "unhandled": stats["total"] - stats["handled"],
        "users": stats["users"],
        "resolved": _resolved_at(state, last) is not None,
        "ignored": bool(state and state["ignored_at"]),
        "frames": _app_frames_first(exception_report.frames_of(content)),
        "latest": {"uuid": str(latest.uuid), "created_at": iso(latest.created_at), **_carried_by(carrier)},
    }


async def exists(family_hash: str) -> bool:
    with Lens.without_recording():
        return await EntryModel.where("family_hash", family_hash).where("type", EntryType.EXCEPTION).first() is not None


async def resolve(family_hash: str, resolved_by_user_id: int | None, now: datetime | None = None) -> None:
    moment = _now(now)

    with Lens.without_recording():
        await _connection().statement(RESOLVE, [family_hash, moment, resolved_by_user_id, moment, moment])


async def reopen(family_hash: str, now: datetime | None = None) -> None:
    with Lens.without_recording():
        await _connection().statement(REOPEN, [_now(now), family_hash])


async def ignore(family_hash: str, ignored_by_user_id: int | None, now: datetime | None = None) -> None:
    moment = _now(now)

    with Lens.without_recording():
        await _connection().statement(IGNORE, [family_hash, moment, ignored_by_user_id, moment, moment])


async def unignore(family_hash: str, now: datetime | None = None) -> None:
    with Lens.without_recording():
        await _connection().statement(UNIGNORE, [_now(now), family_hash])


async def backfill(everything: bool = False, apply: bool = True) -> int:
    changed = 0
    after = 0

    with Lens.without_recording():
        while chunk := await _backfill_chunk(after, everything):
            regrouped = []

            for model in chunk:
                family_hash = fingerprint_from_content(model.payload())

                if family_hash == model.family_hash:
                    continue

                regrouped.append((model.id, family_hash))

            if apply and regrouped:
                await _regroup(regrouped)

            changed += len(regrouped)
            after = chunk[-1].id

    return changed


def source(content: dict) -> str | None:
    if content.get("source"):
        return content["source"]

    if content.get("method"):
        return f"{content['method']} {content.get('route') or content.get('path')}"

    return None


async def _backfill_chunk(after: int, everything: bool) -> list[EntryModel]:
    query = EntryModel.where("type", EntryType.EXCEPTION).where("id", ">", after)

    if not everything:
        query = query.where_null("family_hash")

    return list(await query.order_by("id").limit(BACKFILL_CHUNK).get())


async def _regroup(rows: list[tuple[int, str]]) -> None:
    values = ", ".join(["(?, ?)"] * len(rows))
    bindings = [value for id, family_hash in rows for value in (str(id), family_hash)]

    await _connection().statement(REGROUP.format(values=values), bindings)


async def _entries_by_id(ids: list[int]) -> dict[int, EntryModel]:
    if not ids:
        return {}

    return {model.id: model for model in await EntryModel.where_in("id", ids).get()}


async def _requests_by_batch(batch_ids: list[str]) -> dict[str, str]:
    if not batch_ids:
        return {}

    models = await EntryModel.where("type", EntryType.REQUEST).where_in("batch_id", list(set(batch_ids))).get()

    return {model.batch_id: str(model.uuid) for model in models}


async def _sparklines(rows: list[dict], span: Window, narrowing: str, narrowed: list) -> dict[str, list[int]]:
    hashes = [row["family_hash"] for row in rows if row["family_hash"]]

    if not hashes:
        return {}

    counts = await _connection().select(
        SPARKLINES.format(narrowing=narrowing, hashes=", ".join("?" * len(hashes))),
        [*span.bucket_scope, EntryType.EXCEPTION, span.start, span.end, *narrowed, *hashes],
    )
    series: dict[str, list[int]] = {}

    for count in counts:
        series.setdefault(count["family_hash"], [0] * BUCKET_COUNT)[count["bucket"]] = count["count"]

    return series


def _lone_sparkline(row: dict, span: Window) -> list[int]:
    series = [0] * BUCKET_COUNT
    offset = int((to_utc(row["last_seen"]) - span.start) / span.bucket_width)
    series[min(max(offset, 0), BUCKET_COUNT - 1)] = row["count"]

    return series


async def _state(family_hash: str | None) -> dict | None:
    if family_hash is None:
        return None

    return await _connection().select_one(GROUP_STATE, [family_hash])


def _resolved_at(state: dict | None, last: dict | None) -> datetime | None:
    if state is None or state["resolved_at"] is None:
        return None

    if last is not None and to_utc(last["created_at"]) > to_utc(state["resolved_at"]):
        return None

    return state["resolved_at"]


async def _carrier(batch_id: str | None) -> EntryModel | None:
    if not batch_id:
        return None

    query = EntryModel.where("batch_id", batch_id).where_in("type", [EntryType.REQUEST, EntryType.JOB])

    return await query.order_by("id", "desc").first()


def _carried_by(carrier: EntryModel | None) -> dict:
    if carrier is None:
        return {"kind": None, "target_uuid": None, "status": None, "duration_ms": None}

    content = carrier.payload()
    is_request = carrier.type == EntryType.REQUEST

    return {
        "kind": "request" if is_request else "job",
        "target_uuid": str(carrier.uuid),
        "status": content.get("status_code") if is_request else content.get("status"),
        "duration_ms": content.get("duration_ms"),
    }


def _app_frames_first(frames: list[dict]) -> list[dict]:
    innermost = [
        {
            "function": frame.get("function") or frame.get("name"),
            "file": frame.get("file"),
            "line": frame.get("line"),
            "is_vendor": bool(frame.get("is_vendor")),
        }
        for frame in reversed(frames)
    ]

    return [frame for frame in innermost if not frame["is_vendor"]] + [
        frame for frame in innermost if frame["is_vendor"]
    ]


def _redacted(message: str | None) -> str | None:
    return None if message is None else redaction.message(message, Lens.config.redact_keys)


def _group(row: dict, latest: EntryModel | None, sparkline: list[int]) -> dict:
    content = latest.payload() if latest else {}

    return {
        "family_hash": row["family_hash"],
        "uuid": str(latest.uuid) if latest else None,
        "class": content.get("class"),
        "message": _redacted(content.get("message")),
        "location": exception_report.location(content),
        "count": row["count"],
        "handled": row["handled"],
        "unhandled": row["count"] - row["handled"],
        "users": row["users"],
        "last_seen": iso(row["last_seen"]),
        "resolved": row["resolved"],
        "ignored": row["ignored"],
        "sparkline": sparkline,
    }


def _occurrence(row: dict, requests: dict[str, str]) -> dict:
    content = _json(row["content"])

    return {
        "uuid": str(row["uuid"]),
        "created_at": iso(row["created_at"]),
        "source": source(content),
        "message": content.get("message"),
        "user": content.get("user"),
        "request_uuid": requests.get(row["batch_id"]),
    }


def _scope(entry: EntryModel) -> tuple[str, list]:
    if entry.family_hash:
        return "family_hash = ?", [entry.family_hash]

    return "uuid = ?", [str(entry.uuid)]


def _narrowed(scope: str, bindings: list, user: str | None) -> tuple[str, list]:
    if not user:
        return scope, bindings

    return f"{scope} and content->>'user_id' = ?", [*bindings, str(user)]


def _fact(rows: list[dict], kind: str) -> list[str]:
    return sorted(row["value"] for row in rows if row["kind"] == kind)


def _buckets(rows: list[dict], start: datetime, width: timedelta) -> list[dict]:
    by_index = {row["bucket"]: row for row in rows}

    return [
        {
            "start": (start + width * index).isoformat(),
            "handled": by_index[index]["handled"] if index in by_index else 0,
            "unhandled": by_index[index]["unhandled"] if index in by_index else 0,
        }
        for index in range(BUCKET_COUNT)
    ]


def _json(value) -> dict:
    if isinstance(value, str):
        value = json.loads(value)

    return value if isinstance(value, dict) else {}


def _connection():
    return Model.db_manager.connection(None)


def _now(now: datetime | None) -> datetime:
    return (now or datetime.now(UTC)).astimezone(UTC)
