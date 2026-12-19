import json
from dataclasses import dataclass, field

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.storage.json_safe import json_safe_dumps
from fastapi_startkit_lens.lens import Lens

CHUNK_SIZE = 500

UNSTORABLE_ESCAPE = r"\\u(0000|[dD][89a-fA-F][0-9a-fA-F]{2})"

SUSPECTS = """
    select id, cast(content as text) as content, cast(tags as text) as tags
    from lens_entries
    where id > ? and (cast(content as text) ~ ? or coalesce(cast(tags as text), '') ~ ?)
    order by id
    limit ?
"""

REPAIR = "update lens_entries set content = cast(? as json), tags = cast(? as json) where id = ?"


@dataclass
class JsonRepair:
    ids: list[int] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.ids)


async def repair(apply: bool = False, chunk_size: int = CHUNK_SIZE, connection=None) -> JsonRepair:
    result = JsonRepair()

    with Lens.without_recording():
        connection = connection or Model.db_manager.connection(None)
        after_id = 0

        while True:
            rows = await connection.select(SUSPECTS, [after_id, UNSTORABLE_ESCAPE, UNSTORABLE_ESCAPE, chunk_size])

            for row in rows:
                repaired = _repaired(row)

                if repaired is None:
                    continue

                result.ids.append(row["id"])

                if apply:
                    await connection.update(REPAIR, [*repaired, row["id"]])

            if len(rows) < chunk_size:
                break

            after_id = rows[-1]["id"]

    return result


def _repaired(row) -> tuple[str, str | None] | None:
    content = _cleaned(row["content"])
    tags = _cleaned(row["tags"])

    if content == row["content"] and tags == row["tags"]:
        return None

    return content, tags


def _cleaned(stored: str | None) -> str | None:
    if stored is None:
        return None

    decoded = json.loads(stored)
    cleaned = json_safe_dumps(decoded)

    return stored if cleaned == json.dumps(decoded) else cleaned
