import json

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.storage.entry_model import EntryModel
from fastapi_startkit_lens.lens import Lens

RELATED_LIMIT = 50

RELATED = """
    select uuid, type, content from lens_entries
    where batch_id = ? and type in (?, ?, ?)
    order by id
    limit ?
"""

FIELDS = {
    EntryType.REQUEST: ("method", "path", "route", "status_code", "user_id"),
    EntryType.EXCEPTION: ("class", "message"),
    EntryType.JOB: ("name", "status"),
}


async def find(log: EntryModel) -> dict:
    found: dict[str, dict | None] = dict.fromkeys(FIELDS)

    if log.batch_id:
        with Lens.without_recording():
            rows = await Model.db_manager.connection(None).select(RELATED, [log.batch_id, *FIELDS, RELATED_LIMIT])

        for row in rows:
            found[row["type"]] = found[row["type"]] or _summary(row)

    return found


def _summary(row: dict) -> dict:
    content = row["content"] if isinstance(row["content"], dict) else json.loads(row["content"])

    return {"uuid": str(row["uuid"]), **{key: content.get(key) for key in FIELDS[row["type"]]}}
