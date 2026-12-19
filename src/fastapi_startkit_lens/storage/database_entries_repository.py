import logging
from datetime import UTC, datetime

from fastapi_startkit.masoniteorm import Model

from fastapi_startkit_lens.contracts import (
    ClearableRepository,
    EntriesRepository,
    PrunableRepository,
)
from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.storage.entry_model import EntryModel
from fastapi_startkit_lens.storage.entry_query_options import EntryQueryOptions
from fastapi_startkit_lens.storage.json_safe import json_safe_dumps
from fastapi_startkit_lens.lens import Lens

logger = logging.getLogger(__name__)

STORE_CHUNK_SIZE = 500

PRUNE_CHUNK_SIZE = 5000

PRUNE = """
    with removed as (
        delete from lens_entries
        where id in (
            select entries.id from lens_entries as entries
            where entries.created_at < ? {kept}
            limit ?
        )
        returning 1
    )
    select count(*) as removed from removed
"""

KEEP_UNRESOLVED_EXCEPTIONS = """
    and not (
        entries.type = 'exception'
        and entries.family_hash is not null
        and not exists (
            select 1 from lens_exception_groups as groups
            where groups.family_hash = entries.family_hash
              and groups.resolved_at is not null
              and not exists (
                  select 1 from lens_entries as later
                  where later.family_hash = groups.family_hash
                    and later.type = 'exception'
                    and later.created_at > groups.resolved_at
              )
        )
    )
"""

CLEAR = "truncate lens_entries, lens_exception_groups"


class DatabaseEntriesRepository(EntriesRepository, ClearableRepository, PrunableRepository):

    async def find(self, uuid: str) -> EntryModel | None:
        import uuid as uuid_module

        try:
            uuid_module.UUID(str(uuid))
        except ValueError:
            return None

        with Lens.without_recording():
            return await EntryModel.where("uuid", uuid).first()

    async def get(self, options: EntryQueryOptions) -> list[EntryModel]:
        query = EntryModel.order_by("id", "desc").limit(options.limit)

        if options.type in EntryType.all():
            query = query.where("type", options.type)

        if options.batch_id:
            query = query.where("batch_id", options.batch_id)

        if options.before_id:
            query = query.where("id", "<", options.before_id)

        with Lens.without_recording():
            return list(await query.get())

    async def store(self, entries: list) -> None:
        if not entries:
            return

        now = datetime.now(UTC)

        for start in range(0, len(entries), STORE_CHUNK_SIZE):
            chunk = entries[start : start + STORE_CHUNK_SIZE]

            try:
                await EntryModel.insert([self._row(entry, now) for entry in chunk])
            except Exception:
                logger.warning("Lens could not store %d entries", len(chunk), exc_info=True)

    @staticmethod
    def _row(entry, now: datetime) -> dict:
        row = entry.to_row()

        return {
            **row,
            "content": json_safe_dumps(row["content"]),
            "tags": json_safe_dumps(row["tags"]),
            "duration_ms": duration_ms(row["content"]),
            "created_at": entry.recorded_at if entry.type == EntryType.LOG else now,
            "updated_at": now,
        }

    async def clear(self) -> int:
        with Lens.without_recording():
            removed = await EntryModel.count()
            await Model.db_manager.connection(None).statement(CLEAR)

        return removed

    async def prune(self, before: datetime, keep_unresolved_exceptions: bool = False) -> int:
        query = PRUNE.format(kept=KEEP_UNRESOLVED_EXCEPTIONS if keep_unresolved_exceptions else "")
        total = 0

        with Lens.without_recording():
            while True:
                row = await Model.db_manager.connection(None).select_one(query, [before, PRUNE_CHUNK_SIZE])
                removed = int(row["removed"])
                total += removed
                if removed < PRUNE_CHUNK_SIZE:
                    return total


def duration_ms(content: dict) -> float | None:
    value = content.get("duration_ms") if isinstance(content, dict) else None

    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
