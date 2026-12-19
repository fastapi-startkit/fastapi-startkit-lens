from fastapi_startkit_lens import redaction
from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.timestamps import iso
from fastapi_startkit_lens.storage.entry_model import EntryModel
from fastapi_startkit_lens.lens import Lens


REDACTED_FIELDS = {EntryType.JOB: "error", EntryType.EXCEPTION: "message"}


def entry(model: EntryModel, full: bool = False) -> dict:
    content = _visible(model.type, model.payload())

    return {
        "id": model.id,
        "uuid": str(model.uuid),
        "batch_id": model.batch_id,
        "family_hash": model.family_hash,
        "type": model.type,
        "tags": model.tag_list(),
        "created_at": iso(model.created_at),
        "summary": summary(model.type, content),
        "content": content if full else None,
    }


def request_entry(model: EntryModel) -> dict:
    content = model.payload()

    return {
        **entry(model),
        "method": content.get("method"),
        "path": content.get("path"),
        "route": content.get("route"),
        "status_code": content.get("status_code"),
        "duration_ms": content.get("duration_ms"),
        "user_id": content.get("user_id"),
    }


def job_run(model: EntryModel) -> dict:
    content = model.payload()

    return {
        **entry(model),
        "name": content.get("name"),
        "status": content.get("status"),
        "duration_ms": content.get("duration_ms"),
        "attempt": content.get("attempt", 1),
        "max_attempts": content.get("max_attempts", 1),
        "queue": content.get("queue"),
        "exception_class": content.get("exception_class"),
        "error": _redacted(content.get("error")) if content.get("status") != "processed" else None,
        "arguments": content.get("summary"),
    }


def _visible(entry_type: str, payload: dict) -> dict:
    content = {key: value for key, value in payload.items() if key != "retry_payload"}
    field = REDACTED_FIELDS.get(entry_type)

    if field in content:
        content[field] = _redacted(content[field])

    return content


def _redacted(message: str | None) -> str | None:
    return None if message is None else redaction.message(message, Lens.config.redact_keys)


def log_entry(model: EntryModel) -> dict:
    content = model.payload()

    return {
        "id": model.id,
        "uuid": str(model.uuid),
        "batch_id": model.batch_id,
        "created_at": iso(model.created_at, timespec="microseconds"),
        **{
            key: content.get(key)
            for key in ("level", "logger", "message", "context", "source", "file", "line", "function")
        },
    }


def summary(entry_type: str, content: dict) -> str:
    if entry_type == EntryType.REQUEST:
        return f"{content.get('method')} {content.get('path')} -> {content.get('status_code')}"

    if entry_type == EntryType.EXCEPTION:
        return f"{content.get('class')}: {content.get('message')}"

    if entry_type == EntryType.QUERY:
        return f"{content.get('duration_ms')}ms [{content.get('connection')}] {str(content.get('sql', ''))[:120]}"

    if entry_type == EntryType.JOB:
        return f"{content.get('name')} -> {content.get('status')} ({content.get('duration_ms')}ms)"

    if entry_type == EntryType.LOG:
        return f"{content.get('level')} {content.get('logger')}: {str(content.get('message', ''))[:120]}"

    if entry_type == EntryType.OUTGOING:
        return f"{content.get('method')} {content.get('url')} -> {content.get('status') or _error_class(content)}"

    return ""


def _error_class(content: dict) -> str | None:
    return (content.get("error") or {}).get("class")
