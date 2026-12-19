import json

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.storage.database_entries_repository import duration_ms
from fastapi_startkit_lens.lens import Lens

CHUNK = 1000

PENDING = """
    select id, cast(content as text) as content
    from lens_entries
    where duration_ms is null and id > ?
    order by id
    limit ?
"""

FILL = """
    update lens_entries as entries
    set duration_ms = filled.duration_ms
    from (values {values}) as filled(id, duration_ms)
    where entries.id = filled.id
"""


async def backfill(apply: bool = False) -> int:
    filled = 0
    after = 0

    with Lens.without_recording():
        while rows := await _connection().select(PENDING, [after, CHUNK]):
            durations = [(row["id"], duration) for row in rows if (duration := _duration(row["content"])) is not None]

            if apply and durations:
                await _fill(durations)

            filled += len(durations)
            after = rows[-1]["id"]

    return filled


def _duration(content: str | None) -> float | None:
    try:
        return duration_ms(json.loads(content or "{}"))
    except ValueError:
        return None


async def _fill(durations: list[tuple[int, float]]) -> None:
    values = ", ".join(["(cast(? as integer), cast(? as double precision))"] * len(durations))
    bindings = [value for pair in durations for value in pair]

    await _connection().statement(FILL.format(values=values), bindings)


def _connection():
    return Model.db_manager.connection(None)
