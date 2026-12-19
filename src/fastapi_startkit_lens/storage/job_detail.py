from collections import Counter

from fastapi_startkit_lens import redaction
from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.storage.entry_model import EntryModel
from fastapi_startkit_lens.storage.job_dashboard import FAILED, PROCESSED
from fastapi_startkit_lens.lens import Lens

MAX_ATTEMPTS = 50

MAX_SPANS = 300

RECENT_RUNS = 10

RETRYING = "retrying"

TRUNCATED = "truncated"


async def build(model: EntryModel) -> dict:
    with Lens.without_recording():
        attempts = await _attempts(model)
        final = attempts[-1]
        batches = _own_batches(attempts)
        children = await _children(batches)
        exception = _exception(final, children.get(final.batch_id, {}).get(EntryType.EXCEPTION, []))
        origin = await _dispatch_origin(attempts)
        recent = await _recent_runs(final)

    content = final.payload()
    durations = [attempt.payload().get("duration_ms") or 0 for attempt in attempts]

    return {
        "uuid": str(final.uuid),
        "name": content.get("name"),
        "status": content.get("status"),
        "attempt": len(attempts),
        "max_attempts": max(content.get("max_attempts") or 1, len(attempts)),
        "queue": content.get("queue"),
        "connection": content.get("connection"),
        "timeout": content.get("timeout"),
        "hostname": content.get("hostname"),
        "total_ms": round(sum(durations), 2),
        "failed_attempts": sum(1 for attempt in attempts if attempt.payload().get("status") != PROCESSED),
        "last_attempt_at": content.get("started_at") or str(final.created_at),
        "finished_at": str(final.created_at),
        "exception": exception,
        "dispatched_from": origin,
        "payload": content.get("payload"),
        "retryable": _retryable(content),
        "retried_at": content.get("retried_at"),
        "attempts": [
            _attempt(number, attempt, children.get(attempt.batch_id) if attempt.batch_id in batches else None)
            for number, attempt in enumerate(attempts, start=1)
        ],
        "recent_runs": recent,
    }


async def _attempts(model: EntryModel) -> list[EntryModel]:
    task_id = model.payload().get("task_id")

    if not task_id:
        return [model]

    rows = await (
        EntryModel.where("type", EntryType.JOB)
        .where_raw("content->>'task_id' = ?", [task_id])
        .order_by("id")
        .limit(MAX_ATTEMPTS)
        .get()
    )

    return list(rows) or [model]


def _own_batches(attempts: list[EntryModel]) -> set[str]:
    counts = Counter(attempt.batch_id for attempt in attempts if attempt.batch_id)

    return {batch for batch, count in counts.items() if count == 1}


async def _children(batches: set[str]) -> dict[str, dict[str, list[EntryModel]]]:
    grouped: dict[str, dict[str, list[EntryModel]]] = {}

    for batch in sorted(batches):
        rows = list(
            await (
                EntryModel.where("batch_id", batch)
                .where_in("type", [EntryType.QUERY, EntryType.OUTGOING, EntryType.EXCEPTION])
                .order_by("id")
                .limit(MAX_SPANS + 1)
                .get()
            )
        )
        grouped[batch] = {TRUNCATED: [] if len(rows) <= MAX_SPANS else [rows[-1]]}

        for row in rows[:MAX_SPANS]:
            grouped[batch].setdefault(row.type, []).append(row)

    return grouped


def _attempt(number: int, model: EntryModel, children: dict[str, list[EntryModel]] | None) -> dict:
    content = model.payload()
    duration = content.get("duration_ms") or 0
    children = children or {}
    spans = [
        *(_query_span(row) for row in children.get(EntryType.QUERY, [])),
        *(_outgoing_span(row) for row in children.get(EntryType.OUTGOING, [])),
        *(_exception_span(row, content, duration) for row in children.get(EntryType.EXCEPTION, [])),
    ]
    timed = sorted((span for span in spans if span["start_ms"] is not None), key=lambda span: span["start_ms"])

    raised = children.get(EntryType.EXCEPTION, [])
    failure = _failure(content, raised[-1].payload() if raised else None)

    return {
        "number": number,
        "started_at": content.get("started_at") or str(model.created_at),
        "duration_ms": duration,
        "status": content.get("status") if content.get("status") in (PROCESSED, RETRYING) else FAILED,
        "exception_class": failure["class"],
        "error": failure["message"],
        "spans": timed,
        "spans_truncated": bool(children.get(TRUNCATED)),
    }


def _query_span(row: EntryModel) -> dict:
    content = row.payload()

    return _span(row, "query", " ".join(str(content.get("sql", "")).split()), content)


def _outgoing_span(row: EntryModel) -> dict:
    content = row.payload()

    return _span(row, "outgoing", f"{content.get('method')} {content.get('url')}", content)


def _exception_span(row: EntryModel, job: dict, duration: float) -> dict:
    content = row.payload()
    offset = content.get("offset_ms")
    offset = job.get("error_offset_ms") if offset is None else offset

    return {
        **_span(row, "exception", f"[{content.get('class')}]", {}),
        "start_ms": duration if offset is None else offset,
    }


def _span(row: EntryModel, kind: str, label: str, content: dict) -> dict:
    return {
        "id": str(row.uuid),
        "kind": kind,
        "label": label,
        "parent": None,
        "start_ms": content.get("offset_ms"),
        "duration_ms": content.get("duration_ms") or 0,
        "status": content.get("status"),
    }


def _exception(final: EntryModel, raised: list[EntryModel]) -> dict | None:
    content = final.payload()

    if content.get("status") == PROCESSED:
        return None

    details = raised[-1].payload() if raised else None

    return {
        "uuid": str(raised[-1].uuid) if raised else None,
        **_failure(content, details),
        "origin": _origin(details.get("frames") or []) if details else None,
    }


def _failure(job: dict, raised: dict | None) -> dict:
    if job.get("status") == PROCESSED:
        return {"class": None, "message": None}

    if raised is not None:
        return {"class": raised.get("class"), "message": _redacted(raised.get("message"))}

    return {"class": job.get("exception_class"), "message": _redacted(job.get("error"))}


def _redacted(message: str | None) -> str | None:
    return None if message is None else redaction.message(message, Lens.config.redact_keys)


def _origin(frames: list[dict]) -> str | None:
    own = [frame for frame in frames if not frame.get("is_vendor")]
    frame = (own or frames or [None])[-1]

    if frame is None:
        return None

    return f"{frame.get('file')}:{frame.get('line')} in {frame.get('name')}"


async def _dispatch_origin(attempts: list[EntryModel]) -> dict | None:
    batch = next((a.payload().get("dispatched_batch") for a in attempts if a.payload().get("dispatched_batch")), None)

    if not batch:
        return None

    row = await EntryModel.where("type", EntryType.REQUEST).where("batch_id", batch).first()

    if row is None:
        return None

    content = row.payload()

    return {
        "uuid": str(row.uuid),
        "method": content.get("method"),
        "path": content.get("path"),
        "route": content.get("route"),
    }


async def _recent_runs(final: EntryModel) -> list[dict]:
    content = final.payload()
    rows = list(
        await (
            EntryModel.where("type", EntryType.JOB)
            .where_raw("content->>'name' = ? and content->>'status' <> ?", [content.get("name"), RETRYING])
            .order_by("created_at", "desc")
            .order_by("id", "desc")
            .limit(RECENT_RUNS)
            .get()
        )
    )
    totals = await _totals([row.payload().get("task_id") for row in rows])

    return [
        {
            "uuid": str(row.uuid),
            "created_at": str(row.created_at),
            "status": row.payload().get("status"),
            "attempt": row.payload().get("attempt", 1),
            "max_attempts": row.payload().get("max_attempts", 1),
            "arguments": row.payload().get("summary"),
            "duration_ms": totals.get(row.payload().get("task_id"), row.payload().get("duration_ms")),
            "current": row.id == final.id,
        }
        for row in rows
    ]


async def _totals(task_ids: list[str | None]) -> dict[str, float]:
    ids = sorted({task_id for task_id in task_ids if task_id})

    if not ids:
        return {}

    rows = await (
        EntryModel.where("type", EntryType.JOB)
        .where_raw(f"content->>'task_id' in ({', '.join('?' for _ in ids)})", ids)
        .limit(MAX_ATTEMPTS * len(ids))
        .get()
    )
    totals: Counter[str] = Counter()

    for row in rows:
        totals[row.payload()["task_id"]] += row.payload().get("duration_ms") or 0

    return {task_id: round(total, 2) for task_id, total in totals.items()}


def _retryable(content: dict) -> bool:
    return (
        content.get("status") == FAILED
        and bool(content.get("retry_payload"))
        and not content.get("retried_at")
        and bool(Lens.config.payload_key)
    )
