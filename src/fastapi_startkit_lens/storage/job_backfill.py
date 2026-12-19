from dataclasses import dataclass
from itertools import groupby

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.storage.entry_model import EntryModel
from fastapi_startkit_lens.storage.job_dashboard import FAILED
from fastapi_startkit_lens.storage.json_safe import json_safe_dumps
from fastapi_startkit_lens.lens import Lens

RETRYING = "retrying"

NO_RESULT = "User doesn't want to set result"

CHUNK = 200

LEGACY = "type = ? and content->>'attempt' is null and content->>'task_id' is not null"

PLAN = f"""
    select count(*) as attempts,
           count(distinct content->>'task_id') as runs,
           count(*) filter (where content->>'status' = ? and content->>'error' = ?) as retried
    from lens_entries
    where {LEGACY}
"""

TASK_IDS = f"""
    select distinct content->>'task_id' as task_id
    from lens_entries
    where {LEGACY} and content->>'task_id' > ?
    order by task_id
    limit ?
"""


@dataclass(frozen=True)
class BackfillPlan:
    attempts: int
    runs: int
    retried: int


async def plan() -> BackfillPlan:
    with Lens.without_recording():
        row = await Model.db_manager.connection(None).select_one(PLAN, [FAILED, NO_RESULT, EntryType.JOB])

    return BackfillPlan(attempts=row["attempts"], runs=row["runs"], retried=row["retried"])


async def apply() -> int:
    upgraded = 0
    after = ""

    with Lens.without_recording():
        while task_ids := await _legacy_task_ids(after):
            for group in await _attempts_by_task(task_ids):
                upgraded += await _upgrade(group)

            after = task_ids[-1]

    return upgraded


async def _legacy_task_ids(after: str) -> list[str]:
    rows = await Model.db_manager.connection(None).select(TASK_IDS, [EntryType.JOB, after, CHUNK])

    return [row["task_id"] for row in rows]


async def _attempts_by_task(task_ids: list[str]) -> list[list[EntryModel]]:
    rows = await (
        EntryModel.where("type", EntryType.JOB)
        .where_raw(f"content->>'task_id' in ({', '.join('?' for _ in task_ids)})", task_ids)
        .order_by("id")
        .get()
    )
    ordered = sorted(rows, key=lambda row: (row.payload()["task_id"], row.id))

    return [list(group) for _, group in groupby(ordered, key=lambda row: row.payload()["task_id"])]


async def _upgrade(attempts: list[EntryModel]) -> int:
    upgraded = 0

    for number, model in enumerate(attempts, start=1):
        content = model.payload()

        if content.get("attempt") is not None:
            continue

        await EntryModel.where("id", model.id).update(
            {"content": json_safe_dumps(_upgraded(content, number, len(attempts)))}
        )
        upgraded += 1

    return upgraded


def _upgraded(content: dict, number: int, recorded: int) -> dict:
    upgraded = {**content, "attempt": number, "max_attempts": max(content.get("max_attempts") or 1, recorded)}

    if content.get("status") == FAILED and content.get("error") == NO_RESULT:
        upgraded.update({"status": RETRYING, "error": None, "exception_class": None})

    return upgraded
